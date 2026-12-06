from flask import Blueprint

sales_bp = Blueprint("sales", __name__)

from app.blueprints.sales import routes