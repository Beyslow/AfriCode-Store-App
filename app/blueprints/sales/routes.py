import uuid
from datetime import datetime, timedelta, timezone
from itertools import groupby

from flask import flash, jsonify, redirect, render_template, request, session, url_for
from sqlalchemy.exc import IntegrityError

from app.blueprints.auth.routes import login_required
from app.blueprints.sales import sales_bp
from app.constants import LOW_STOCK_LIMIT
from app.extensions import db
from app.models import Item, Sale, SaleLine

@sales_bp.route("/sales/new", methods=["GET", "POST"])
@login_required
def new_sale():
    business_id = session["business_id"]

    if request.method == "POST":
        item_ids = request.form.getlist("item_id")
        quantities = request.form.getlist("quantity")

        lines_by_currency = {}   # {"USD": [(item, quantity, subtotal), ...], "LRD": [...]}

        for item_id, quantity_str in zip(item_ids, quantities):
            if not quantity_str.isdigit() or int(quantity_str) <= 0:
                continue                                  # rows left at 0 are just products that weren't sold

            item = Item.query.filter_by(id=item_id, business_id=business_id).first()
            quantity = int(quantity_str)

            if not item:
                flash("One of the items was not found, please try again.")
                return redirect(url_for("sales.new_sale"))

            if item.track_stock and quantity > item.current_quantity:
                flash(f"Can't process, not enough stock for {item.name}. You only have {item.current_quantity} left.")
                return redirect(url_for("sales.new_sale"))

            subtotal = item.selling_price * quantity
            # setdefault: "give me this currency's list, and create an empty one the first time"
            lines_by_currency.setdefault(item.currency, []).append((item, quantity, subtotal))

        if not lines_by_currency:
            flash("Please add at least one item.")
            return redirect(url_for("sales.new_sale"))

        totals = {}
        for currency, lines in lines_by_currency.items():     # one Sale per currency
            total = sum(subtotal for _, _, subtotal in lines)

            sale = Sale(
                business_id=business_id,
                currency=currency,
                recorded_by=session["user_id"],
                synced=True,
                total_amount=total,
                local_id=str(uuid.uuid4())                      # every Sale needs its own unique id
            )
            db.session.add(sale)
            db.session.flush()                                  # gives the sale its id so the lines can point at it

            for item, quantity, subtotal in lines:
                db.session.add(SaleLine(
                    sale_id=sale.id,
                    item_id=item.id,
                    quantity=quantity,
                    subtotal=subtotal,
                    cost_price_at_sale=item.cost_price,
                    unit_price_at_sale=item.selling_price
                ))
                if item.track_stock:
                    item.current_quantity -= quantity

            totals[currency] = total

        db.session.commit()                                     # one commit: all the sales save, or none do

        summary = " + ".join(f"{amount:,.2f} {currency}" for currency, amount in totals.items())
        flash(f"Sale recorded: {summary}", "ok")
        return redirect(url_for("sales.new_sale"))

    items = Item.query.filter_by(business_id=business_id).order_by(Item.name).all()
    return render_template("sales/new_sale.html", items=items, low_limit=LOW_STOCK_LIMIT)

@sales_bp.route("/sales")
@login_required
def list_sales():
    business_id = session["business_id"]
    sales = (Sale.query.filter_by(business_id=business_id)
             .order_by(Sale.date.desc()).limit(50).all())

    today = datetime.utcnow().date()          # Liberia is on GMT, so UTC is local time
    days = []

    # groupby only joins NEIGHBOURS with the same key, which works because the list is sorted by date
    for day, group in groupby(sales, key=lambda s: s.date.date()):
        group = list(group)                   # a groupby group can only be read once, so make it a list

        totals = {}                           # one total per currency, never mixed
        for s in group:
            totals[s.currency] = totals.get(s.currency, 0) + s.total_amount

        if day == today:
            label = "Today"
        elif day == today - timedelta(days=1):
            label = "Yesterday"
        else:
            label = day.strftime("%A, %b %d")     # "Sunday, Oct 05"

        days.append({"label": label, "sales": group, "totals": totals})

    return render_template("sales/list_sales.html", days=days)

# ---------------- The phone sends a sale here (live, or later from its outbox)
def _sale_time(text):
    """When the sale really happened, as the phone reported it. Never in the future, never absurdly old."""
    now = datetime.utcnow()
    try:
        when = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
        when = when.astimezone(timezone.utc).replace(tzinfo=None)
    except ValueError:
        return now
    if when > now or when < now - timedelta(days=60):       # a phone's clock can be wrong
        return now
    return when


@sales_bp.route("/sales/sync", methods=["POST"])
def sync_sale():
    # Not @login_required: that answers with a redirect page, and the phone's code needs a plain JSON answer
    if "user_id" not in session:
        return jsonify(ok=False, error="Please sign in again."), 401

    business_id = session["business_id"]
    data = request.get_json(silent=True) or {}
    strict = data.get("strict", True) is not False      # strict: the cashier is here, so refuse what can't be sold

    # --- 1. Check what the phone sent
    try:
        cart_id = uuid.UUID(str(data.get("local_id", "")))
    except ValueError:
        return jsonify(ok=False, error="This sale has no valid id."), 400

    wanted = {}                                          # {item_id: quantity}, repeats added together
    for line in data.get("lines") or []:
        try:
            item_id = int(line["item_id"])
            quantity = int(line["quantity"])
        except (KeyError, TypeError, ValueError):
            return jsonify(ok=False, error="The sale lines are not valid."), 400
        if quantity <= 0:
            continue
        if quantity > 100000:
            return jsonify(ok=False, error="That quantity is too large."), 400
        wanted[item_id] = wanted.get(item_id, 0) + quantity

    if not wanted:
        return jsonify(ok=False, error="The sale has no items."), 400

    items = {
        i.id: i
        for i in Item.query.filter(Item.business_id == business_id, Item.id.in_(list(wanted))).all()
    }
    if len(items) != len(wanted):
        return jsonify(ok=False, error="One of the products no longer exists."), 400

    # --- 2. One sale per currency. Each gets its own id, worked out from the cart's id,
    #        so the same cart always produces the same ids.
    lines_by_currency = {}
    for item_id, quantity in wanted.items():
        item = items[item_id]
        lines_by_currency.setdefault(item.currency, []).append((item, quantity))
    sale_ids = {currency: str(uuid.uuid5(cart_id, currency)) for currency in lines_by_currency}

    # --- 3. Seen this cart before? Then it's already recorded: say so and do nothing.
    if Sale.query.filter(Sale.business_id == business_id, Sale.local_id.in_(list(sale_ids.values()))).first():
        return jsonify(ok=True, status="duplicate")

    # --- 4. A live sale is refused if there isn't enough stock; one made offline is always recorded
    if strict:
        for item_id, quantity in wanted.items():
            item = items[item_id]
            if item.track_stock and quantity > item.current_quantity:
                return jsonify(
                    ok=False,
                    error=f"Not enough stock for {item.name}. You only have {item.current_quantity} left."
                ), 409

    # --- 5. Record it
    sold_at = _sale_time(data.get("created_at"))
    totals = {}
    short = set()                                        # products that were sold beyond what the system had

    for currency, lines in lines_by_currency.items():
        total = sum(item.selling_price * quantity for item, quantity in lines)
        sale = Sale(
            business_id=business_id,
            currency=currency,
            recorded_by=session["user_id"],
            synced=True,
            total_amount=total,
            local_id=sale_ids[currency],
            date=sold_at,                                # when it was sold, not when it reached the server
        )
        db.session.add(sale)
        db.session.flush()

        for item, quantity in lines:
            db.session.add(SaleLine(
                sale_id=sale.id,
                item_id=item.id,
                quantity=quantity,
                subtotal=item.selling_price * quantity,
                cost_price_at_sale=item.cost_price,
                unit_price_at_sale=item.selling_price,
            ))
            if item.track_stock:
                if quantity > item.current_quantity:
                    short.add(item.name)
                item.current_quantity = max(0, item.current_quantity - quantity)   # never below zero
        totals[currency] = total

    try:
        db.session.commit()                              # one commit: all the sales save, or none do
    except IntegrityError:                               # the same cart arrived twice at the same instant
        db.session.rollback()
        return jsonify(ok=True, status="duplicate")

    summary = " + ".join(f"{amount:,.2f} {currency}" for currency, amount in totals.items())
    if strict:
        flash(f"Sale recorded: {summary}", "ok")         # shown on the page after the phone reloads
    if short:
        flash("Sold more than the system had in stock: " + ", ".join(sorted(short)) + ". Please check your stock count.")

    return jsonify(ok=True, status="created", summary=summary)