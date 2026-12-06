from flask import Blueprint

returns_bp = Blueprint("returns", __name__)

from app.blueprints.returns import routes