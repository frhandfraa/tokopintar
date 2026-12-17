from flask import Flask, jsonify, render_template, request
from flask_sqlalchemy import SQLAlchemy
from flask_jwt_extended import JWTManager
from flask_cors import CORS
from app.config import Config
from app.schema_sync import ensure_schema_and_seed_defaults

db = SQLAlchemy()
jwt = JWTManager()


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)

    db.init_app(app)
    jwt.init_app(app)
    CORS(app)

    # Register blueprints
    from app.routes.auth import auth_bp
    from app.routes.products import products_bp
    from app.routes.interactions import interactions_bp
    from app.routes.admin import admin_bp, dashboard_bp
    from app.routes.views import views_bp
    from app.routes.orders import orders_bp
    from app.routes.profile import profile_bp
    from app.routes.cart import cart_bp
    from app.routes.features import features_bp
    app.register_blueprint(features_bp)
    app.register_blueprint(profile_bp)
    app.register_blueprint(orders_bp)
    app.register_blueprint(cart_bp)
    app.register_blueprint(auth_bp, url_prefix="/api/auth")
    app.register_blueprint(products_bp, url_prefix="/api/products")
    app.register_blueprint(interactions_bp, url_prefix="/api/interactions")
    app.register_blueprint(admin_bp, url_prefix="/api/admin")
    app.register_blueprint(dashboard_bp, url_prefix="/api/dashboard")
    app.register_blueprint(views_bp)

    @app.before_request
    def block_legacy_static_data():
        if request.path.startswith("/static/data/"):
            return jsonify({"error": "Akses ditolak"}), 403

    @app.errorhandler(404)
    def page_not_found(e):
        if request.path.startswith("/api/") and request.accept_mimetypes.best == "application/json":
            return jsonify({"error": "Endpoint tidak ditemukan"}), 404
        if request.path.startswith("/api/") and not request.path.startswith(
            ("/api/products/view", "/api/products/cart", "/api/products/wishlist",
             "/api/products/about", "/api/products/success", "/api/auth/view/",
             "/api/orders/view", "/api/profile/view", "/api/admin/dashboard")
        ):
            return jsonify({"error": "Resource tidak ditemukan"}), 404
        return render_template("404.html"), 404

    @app.errorhandler(413)
    def payload_too_large(e):
        return jsonify({"error": "Ukuran file terlalu besar (maksimal 50MB)."}), 413

    with app.app_context():
        ensure_schema_and_seed_defaults(app, db)

    return app
