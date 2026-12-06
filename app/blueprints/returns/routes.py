import uuid
from flask import render_template, request, redirect, url_for, session, flash
from app.extensions import db
from app.models import Sale, SaleLine, Return
from app.blueprints.returns import returns_bp
from app.blueprints.auth.routes import login_required
from sqlalchemy import func

@returns_bp.route("/returns/new/<int:sale_id>", methods=["GET", "POST"])
@login_required
def new_return(sale_id):
    business_id = session["business_id"]
    sale = Sale.query.filter_by(id=sale_id, business_id=business_id).first()

    if not sale:
        flash("Sale not found.")
        return redirect(url_for("sales.list_sales"))

    if request.method == "POST":
        line_id = request.form.get("line_id")
        quantity = request.form.get("quantity", "")
        reason = request.form.get("reason", "").strip()

        line = SaleLine.query.filter_by(id=int(line_id), sale_id=sale.id).first() if line_id and line_id.isdigit() else None

        if not line or not quantity.isdigit() or int(quantity) <= 0:
            flash("Select a valid item and quantity.")
            return redirect(url_for("returns.new_return", sale_id=sale.id))

        quantity = int(quantity)

        already_returned = db.session.query(func.sum(Return.quantity)).filter(
            Return.sale_id == sale.id,
            Return.item_id == line.item_id
        ).scalar() or 0

        remaining = line.quantity - already_returned

        if quantity > remaining:
            flash(f"Can't return more than {remaining} remaining on this line.")
            return redirect(url_for("returns.new_return", sale_id=sale.id))

        item = line.item

        return_record = Return(
            sale_id=sale.id,
            item_id=item.id,
            quantity=quantity,
            reason=reason or None,
            recorded_by=session["user_id"],
            local_id=str(uuid.uuid4()),
            synced=True
        )
        db.session.add(return_record)

        if item.track_stock:
            item.current_quantity += quantity

        db.session.commit()
        flash(f"Returned {quantity} of {item.name}.")
        return redirect(url_for("sales.list_sales"))

    lines_with_remaining = []
    for line in sale.lines:
        already_returned = db.session.query(func.sum(Return.quantity)).filter(
            Return.sale_id == sale.id,
            Return.item_id == line.item_id
        ).scalar() or 0
        remaining = line.quantity - already_returned
        lines_with_remaining.append((line, remaining))

    return render_template("returns/new_return.html", sale=sale, lines_with_remaining=lines_with_remaining)