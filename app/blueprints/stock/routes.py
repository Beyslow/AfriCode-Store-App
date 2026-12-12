from flask import render_template, flash, session, redirect, request, url_for
from app.models import Item, StockEntry
from app.extensions import db
from app.blueprints.stock import stock_bp
from app.blueprints.auth.routes import login_required
import uuid
from decimal import Decimal, InvalidOperation
from app.constants import LOW_STOCK_LIMIT
import requests
from flask import jsonify
from app.images import ImageError, delete_item_photo, save_item_photo, save_item_photo_from_bytes
from app.off_search import search_pictures, download_picture, download_best


@stock_bp.route("/stock/new", methods=["GET", "POST"])
@login_required
def new_item():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        currency = request.form.get("currency", "USD")
        track_stock = request.form.get("track_stock") == "on"
        starting_quantity = request.form.get("starting_quantity", "0")

        if not name or len(name) > 80:
            flash("Please enter a product name of up to 80 characters.")
            return redirect(url_for("stock.new_item"))

        try:
            cost_price = Decimal(request.form.get("cost_price", "").strip())
            selling_price = Decimal(request.form.get("selling_price", "").strip())
            quantity = int(starting_quantity) if track_stock else 0
        except (InvalidOperation, ValueError):         # "abc", empty, or a decimal point in the quantity
            flash("Please enter valid prices and quantity.")
            return redirect(url_for("stock.new_item"))

        if (not cost_price.is_finite() or not selling_price.is_finite()
                or cost_price < 0 or selling_price < 0 or quantity < 0
                or currency not in ("USD", "LRD")):
            flash("Please enter valid prices and quantity.")
            return redirect(url_for("stock.new_item"))

        existing = Item.query.filter_by(business_id=session["business_id"], name=name).first()
        if existing:
            flash(f"An item named '{name}' already exists.")
            return redirect(url_for("stock.new_item"))

        # The photo is handled last, so a refused form never leaves a picture behind
        image_url = None
        photo = request.files.get("photo")
        if photo and photo.filename:                    # a file was chosen
            try:
                image_url = save_item_photo(photo)
            except ImageError as error:
                flash(str(error))
                return redirect(url_for("stock.new_item"))

        item = Item(
            business_id=session["business_id"],
            name=name,
            currency=currency,
            cost_price=cost_price,
            selling_price=selling_price,
            track_stock=track_stock,
            current_quantity=quantity,
            image_url=image_url,
        )
        db.session.add(item)
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
            delete_item_photo(image_url)                # don't leave an orphan picture behind
            raise

        flash(f"{name} added.", "ok")
        return redirect(url_for("stock.list_items"))

    return render_template("stock/new_item.html")

@stock_bp.route("/stock")
@login_required
def list_items():
    items = Item.query.filter_by(business_id=session["business_id"]).order_by(Item.name).all()

    # Items that don't track stock have no meaningful quantity, so the counts skip them
    tracked = [i for i in items if i.track_stock]

    out_count = sum(1 for i in tracked if i.current_quantity == 0)
    low_count = sum(1 for i in tracked if 0 < i.current_quantity <= LOW_STOCK_LIMIT)

    # Stock value = what the stock cost you (cost price x quantity), kept per currency
    value_by_currency = {}
    for i in tracked:
        value_by_currency[i.currency] = value_by_currency.get(i.currency, 0) + i.cost_price * i.current_quantity

    return render_template(
        "stock/list_items.html",
        items=items,
        low_limit=LOW_STOCK_LIMIT,
        total_count=len(items),
        low_count=low_count,
        out_count=out_count,
        value_by_currency=value_by_currency,
    )

@stock_bp.route("/stock/<int:item_id>/restock", methods=["GET", "POST"])
@login_required
def restock(item_id):
    item = Item.query.filter_by(id=item_id, business_id=session["business_id"]).first()

    if not item:
        flash("Item not found.")
        return redirect(url_for("stock.list_items"))

    if request.method == "POST":
        quantity_added = request.form.get("quantity_added", "")
        cost_text = request.form.get("cost_price", "").strip()

        if not quantity_added.isdigit() or int(quantity_added) <= 0:
            flash("Please input a valid quantity.")
            return redirect(url_for("stock.restock", item_id=item_id))

        # Cost: use what was typed, or keep the item's current cost if the box was left empty
        try:
            cost_price = Decimal(cost_text) if cost_text else item.cost_price
        except InvalidOperation:                 # the text wasn't a number at all
            cost_price = None

        if cost_price is None or not cost_price.is_finite() or cost_price < 0:
            flash("Please enter a valid cost price.")
            return redirect(url_for("stock.restock", item_id=item_id))

        entry = StockEntry(
            item_id=item.id,
            quantity_added=int(quantity_added),
            cost_price_at_time=cost_price,
            recorded_by=session["user_id"],
            local_id=str(uuid.uuid4()),
            synced=True
        )
        db.session.add(entry)

        item.current_quantity += int(quantity_added)
        item.cost_price = cost_price             # <-- the fix: future sales use the new cost

        db.session.commit()
        flash(f"Added {quantity_added} to {item.name}.")
        return redirect(url_for("stock.list_items"))
    
    return render_template("stock/restock.html", item=item)

# ---------------- Change the photo of an existing product
@stock_bp.route("/stock/<int:item_id>/photo", methods=["GET", "POST"])
@login_required
def item_photo(item_id):
    item = Item.query.filter_by(id=item_id, business_id=session["business_id"]).first()

    if not item:
        flash("Item not found.")
        return redirect(url_for("stock.list_items"))

    if request.method == "POST":
        photo = request.files.get("photo")
        if not photo or not photo.filename:
            flash("Please choose a photo first.")
            return redirect(url_for("stock.item_photo", item_id=item.id))

        try:
            new_url = save_item_photo(photo)
        except ImageError as error:
            flash(str(error))
            return redirect(url_for("stock.item_photo", item_id=item.id))

        old_url = item.image_url
        item.image_url = new_url
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
            delete_item_photo(new_url)            # the save failed: don't leave the new file behind
            raise

        delete_item_photo(old_url)                # only now, with the new photo safe, remove the old file
        flash(f"Photo updated for {item.name}.", "ok")
        return redirect(url_for("stock.list_items"))

    return render_template("stock/item_photo.html", item=item)

@stock_bp.route("/stock/<int:item_id>/photo/search")
@login_required
def item_photo_search(item_id):
    item = Item.query.filter_by(id=item_id, business_id=session["business_id"]).first()
    if not item:
        return jsonify(error="Item not found."), 404

    results = search_pictures(item.name)
    if results is None:
        return jsonify(error="Couldn't reach the picture search. Check your connection."), 503
    return jsonify(results=results)


@stock_bp.route("/stock/<int:item_id>/photo/pick", methods=["POST"])
@login_required
def item_photo_pick(item_id):
    item = Item.query.filter_by(id=item_id, business_id=session["business_id"]).first()
    if not item:
        flash("Item not found.")
        return redirect(url_for("stock.list_items"))

    try:
        new_url = save_item_photo_from_bytes(download_picture(request.form.get("url", "")))
    except (ValueError, requests.RequestException, ImageError) as error:
        print("PICK FAILED:", repr(error))          # temporary: shows the real reason in the terminal
        flash("Couldn't use that picture. Try another one.")
        return redirect(url_for("stock.item_photo", item_id=item.id))

    old_url = item.image_url
    new_url = save_item_photo_from_bytes(download_best(request.form.get("url", "")))
    item.image_url = new_url
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        delete_item_photo(new_url)
        raise

    delete_item_photo(old_url)
    flash(f"Photo updated for {item.name}.", "ok")
    return redirect(url_for("stock.list_items"))


# ---------------- Remove a product's photo
@stock_bp.route("/stock/<int:item_id>/photo/remove", methods=["POST"])
@login_required
def remove_item_photo(item_id):
    item = Item.query.filter_by(id=item_id, business_id=session["business_id"]).first()

    if item and item.image_url:
        old_url = item.image_url
        item.image_url = None
        db.session.commit()
        delete_item_photo(old_url)
        flash(f"Photo removed from {item.name}.", "ok")

    return redirect(url_for("stock.list_items"))