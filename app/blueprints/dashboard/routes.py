from flask import render_template, session, request
from datetime import datetime, timedelta
from app.blueprints.dashboard import dashboard_bp
from app.blueprints.auth.routes import login_required
from app.models import User, Sale, SaleLine, Item, Return
from sqlalchemy import func
from app.extensions import db
from app.constants import LOW_STOCK_LIMIT

@dashboard_bp.route("/dashboard")
@login_required
def home():
    user = User.query.get(session["user_id"])
    business_id = session["business_id"]

    period = request.args.get("period", "today")
    now = datetime.utcnow()

    if period == "week":
        start = now - timedelta(days=7)
    elif period == "month":
        start = now - timedelta(days=30)
    else:
        period = "today"
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)      

    sales_in_range = Sale.query.filter(
        Sale.business_id == business_id,
        Sale.date >= start
    )

        # --- Money is kept per currency: USD and LRD are never added together ---
    sold = dict(
        db.session.query(Sale.currency, func.sum(Sale.total_amount))
        .filter(Sale.business_id == business_id, Sale.date >= start)
        .group_by(Sale.currency)
        .all()
    )

    cost = dict(
        db.session.query(Sale.currency, func.sum(SaleLine.quantity * SaleLine.cost_price_at_sale))
        .join(Sale, Sale.id == SaleLine.sale_id)
        .filter(Sale.business_id == business_id, Sale.date >= start)
        .group_by(Sale.currency)
        .all()
    )

    refunds = (
        db.session.query(
            Sale.currency,
            func.sum(Return.quantity * SaleLine.unit_price_at_sale),
            func.sum(Return.quantity * SaleLine.cost_price_at_sale),
        )
        .join(Sale, Sale.id == Return.sale_id)
        .join(SaleLine, (SaleLine.sale_id == Return.sale_id) & (SaleLine.item_id == Return.item_id))
        .filter(Sale.business_id == business_id, Return.date >= start)
        .group_by(Sale.currency)
        .all()
    )
    refunded_revenue = {currency: amount for currency, amount, _ in refunds}
    refunded_cost = {currency: amount for currency, _, amount in refunds}

    revenue = {}    # now dictionaries like {"USD": 65.00, "LRD": 2500.00}
    profit = {}
    for currency in set(sold) | set(refunded_revenue):
        net_revenue = sold.get(currency, 0) - refunded_revenue.get(currency, 0)
        net_cost = cost.get(currency, 0) - refunded_cost.get(currency, 0)
        revenue[currency] = net_revenue
        profit[currency] = net_revenue - net_cost

    top_items = (
        db.session.query(Item.name, func.sum(SaleLine.quantity).label("total_sold"))
        .join(SaleLine, SaleLine.item_id == Item.id)
        .join(Sale, Sale.id == SaleLine.sale_id)
        .filter(Sale.business_id == business_id, Sale.date >= start)
        .group_by(Item.name)
        .order_by(func.sum(SaleLine.quantity).desc())
        .limit(3)
        .all()
    )

    low_stock_items = Item.query.filter(
        Item.business_id == business_id,
        Item.track_stock == True,
        Item.current_quantity <= LOW_STOCK_LIMIT
    ).order_by(Item.current_quantity).all()

    recent_sales = (
        Sale.query.filter_by(business_id=business_id)
        .order_by(Sale.date.desc())
        .limit(5)
        .all()
    )

    return render_template(
        "dashboard/home.html",
        user=user,
        period=period,
        now=now,
        revenue=revenue,
        top_items=top_items,
        profit=profit,
        low_stock_items=low_stock_items,
        recent_sales=recent_sales,
        sale_count=sales_in_range.count()
    )