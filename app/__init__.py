from flask import Flask, redirect, url_for
from app.config import Config
from app.extensions import db
from flask import send_from_directory
from flask_migrate import Migrate


migrate = Migrate()

def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)

    db.init_app(app)
    migrate.init_app(app, db)

    from app import models

    from app.blueprints.auth import auth_bp
    app.register_blueprint(auth_bp)
    from app.blueprints.dashboard import dashboard_bp
    app.register_blueprint(dashboard_bp)
    from app.blueprints.stock import stock_bp
    app.register_blueprint(stock_bp)
    from app.blueprints.sales import sales_bp
    app.register_blueprint(sales_bp)
    from app.blueprints.returns import returns_bp
    app.register_blueprint(returns_bp)

    @app.route("/")
    def base():
        return redirect(url_for("auth.welcome"))

    @app.route("/sw.js")
    def service_worker():
        return send_from_directory("static/js", "sw.js")

    return app