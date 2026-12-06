from datetime import datetime
from app.extensions import db

class Business(db.Model):
    __tablename__ = "businesses"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    exchange_rate = db.Column(db.Numeric(10, 4), nullable=False, default=1.0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    business_id = db.Column(db.Integer, db.ForeignKey("businesses.id"), nullable=False)
    name = db.Column(db.String(80), nullable=False)
    role = db.Column(db.String(80), nullable=False, default="staff")
    pin_hash = db.Column(db.String(225), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    business = db.relationship("Business", backref="users")


class Item(db.Model):
    __tablename__ = "items"
    __table_args__ = (db.UniqueConstraint("business_id", "name", name="uq_item_business_name"),)

    id = db.Column(db.Integer, primary_key=True)
    business_id = db.Column(db.Integer, db.ForeignKey("businesses.id"), nullable=False)
    name = db.Column(db.String(80), nullable=False)
    currency = db.Column(db.String(3), nullable=False, default="LRD")
    cost_price = db.Column(db.Numeric(10, 2), nullable=False)
    selling_price = db.Column(db.Numeric(10, 2), nullable=False)
    track_stock = db.Column(db.Boolean, nullable=False, default=True)
    current_quantity = db.Column(db.Integer, nullable= False, default=0)
    image_url = db.Column(db.String(500), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    business = db.relationship("Business", backref="items")

class StockEntry(db.Model):
    __tablename__ = "stock_entries"

    id = db.Column(db.Integer, primary_key=True)
    item_id = db.Column(db.Integer, db.ForeignKey("items.id"),nullable=False)
    quantity_added = db.Column(db.Integer, nullable=False)
    cost_price_at_time = db.Column(db.Numeric(10, 2), nullable=False)
    recorded_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    date = db.Column(db.DateTime, default=datetime.utcnow)

    local_id = db.Column(db.String(36), unique=True, nullable=False)
    synced = db.Column(db.Boolean, nullable=False, default=False)

    item = db.relationship("Item", backref="stock_entries")
    user = db.relationship("User", backref="stock_entries")


class Sale(db.Model):
    __tablename__ = "sales"

    id = db.Column(db.Integer, primary_key=True)
    business_id = db.Column(db.Integer, db.ForeignKey("businesses.id"), nullable=False)
    recorded_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    currency = db.Column(db.String(3), nullable=False, default="USD")
    total_amount = db.Column(db.Numeric(10, 2), nullable=False)
    date = db.Column(db.DateTime, default=datetime.utcnow)

    local_id = db.Column(db.String(36), unique=True, nullable=False)
    synced = db.Column(db.Boolean, nullable=False, default=False)

    user = db.relationship("User", backref="sales")
    business = db.relationship("Business", backref="sales")

class SaleLine(db.Model):
    __tablename__ = "sale_lines"

    id = db.Column(db.Integer, primary_key=True)
    sale_id = db.Column(db.Integer, db.ForeignKey("sales.id"), nullable=False)
    item_id = db.Column(db.Integer, db.ForeignKey("items.id"), nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    unit_price_at_sale = db.Column(db.Numeric(10, 2), nullable=False)
    cost_price_at_sale = db.Column(db.Numeric(10, 2), nullable=False)
    subtotal = db.Column(db.Numeric(10, 2), nullable=False)

    sale = db.relationship("Sale", backref="lines")
    item = db.relationship("Item", backref="sale_lines")

class Return(db.Model):
    __tablename__ = "returns"

    id = db.Column(db.Integer, primary_key=True)
    sale_id = db.Column(db.Integer, db.ForeignKey("sales.id"), nullable=False)
    item_id = db.Column(db.Integer, db.ForeignKey("items.id"), nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    reason = db.Column(db.String(255), nullable=True)
    date = db.Column(db.DateTime, default=datetime.utcnow)
    recorded_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)

    local_id = db.Column(db.String(36), unique=True, nullable=False)
    synced = db.Column(db.Boolean, nullable=False, default=False)

    sale = db.relationship("Sale", backref="returns")
    item = db.relationship("Item", backref="returns")
    user = db.relationship("User", backref="returns")