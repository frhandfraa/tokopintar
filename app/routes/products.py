from datetime import datetime
import json
import os
import random

import requests
from flask import Blueprint, current_app, jsonify, render_template, request
from flask_jwt_extended import get_jwt_identity, jwt_required
from sqlalchemy import func

from app import db
from app.models import Interaction, Product, Review, User
from app.routes.orders import checkout_order

products_bp = Blueprint("products", __name__)


def _ai_url(path: str) -> str:
    base = current_app.config.get("AI_SERVICE_URL") or os.getenv("AI_SERVICE_URL", "http://localhost:5001")
    return f"{base.rstrip('/')}{path}"


# ==========================================
# 1. RUTE HALAMAN WEB (HTML)
# ==========================================
@products_bp.route("/view", methods=["GET"])
def view_catalog():
    return render_template("index.html")


@products_bp.route("/view/<int:product_id>", methods=["GET"])
def view_product_detail(product_id):
    return render_template("product.html", product_id=product_id)


@products_bp.route("/cart", methods=["GET"])
def view_cart():
    return render_template("cart.html")


@products_bp.route("/success", methods=["GET"])
def view_success():
    return render_template("success.html")


@products_bp.route("/wishlist", methods=["GET"])
def view_wishlist():
    return render_template("wishlist.html")


@products_bp.route("/about", methods=["GET"])
def about_view():
    return render_template("about.html")


# ==========================================
# 2. RUTE API PRODUK & KATEGORI
# ==========================================
@products_bp.route("", methods=["GET"])
def get_all_products():
    page = max(1, request.args.get("page", default=1, type=int))
    per_page = min(60, max(1, request.args.get("per_page", default=12, type=int)))
    search_query = (request.args.get("search", default="", type=str) or "").strip()
    category_query = (request.args.get("category", default="", type=str) or "").strip()
    sort_query = (request.args.get("sort", default="", type=str) or "").strip()
    seller_id = request.args.get("seller_id", default=None, type=int)
    min_price = request.args.get("min_price", default=None, type=float)
    max_price = request.args.get("max_price", default=None, type=float)
    min_rating = request.args.get("min_rating", default=None, type=float)
    in_stock = (request.args.get("in_stock", default="", type=str) or "").lower() in ("1", "true", "yes")

    query = Product.query
    if seller_id:
        query = query.filter(Product.seller_id == seller_id)
    if search_query:
        query = query.filter(Product.name.ilike(f"%{search_query}%"))
    if category_query:
        query = query.filter(Product.category.ilike(f"%{category_query}%"))
    if min_price is not None:
        query = query.filter(Product.price >= min_price)
    if max_price is not None:
        query = query.filter(Product.price <= max_price)
    if min_rating is not None:
        query = query.filter(Product.rating >= min_rating)
    if in_stock:
        query = Product.query.filter(Product.stock > 0)

    if sort_query == "price_asc":
        query = query.order_by(Product.price.asc())
    elif sort_query == "price_desc":
        query = query.order_by(Product.price.desc())
    elif sort_query == "rating_desc":
        query = query.order_by(Product.rating.desc(), Product.id.desc())
    else:
        query = query.order_by(Product.id.desc())

    paginated = query.paginate(page=page, per_page=per_page, error_out=False)
    return jsonify({
        "data": [p.to_dict() for p in paginated.items],
        "meta": {
            "current_page": paginated.page,
            "total_pages": paginated.pages or 1,
            "total_items": paginated.total,
            "has_next": paginated.has_next,
            "has_prev": paginated.has_prev,
        },
    })


@products_bp.route("/categories", methods=["GET"])
def get_categories():
    try:
        categories = db.session.query(Product.category).distinct().all()
        cat_list = set()
        for cat in categories:
            if cat[0]:
                main_cat = cat[0].split("|")[0].replace("_", " ").strip()
                if main_cat:
                    cat_list.add(main_cat)
        return jsonify({"data": sorted(list(cat_list))})
    except Exception:
        return jsonify({"data": []})


@products_bp.route("/suggestions", methods=["GET"])
def get_search_suggestions():
    query = (request.args.get("q", default="", type=str) or "").strip()
    if len(query) < 2:
        return jsonify({"data": []})
    suggestions = (
        db.session.query(Product.name)
        .filter(Product.name.ilike(f"%{query}%"))
        .distinct()
        .limit(7)
        .all()
    )
    return jsonify({"data": [s[0] for s in suggestions]})


@products_bp.route("/seller/<int:seller_id>", methods=["GET"])
def get_seller_info(seller_id):
    seller = User.query.get(seller_id)
    if not seller:
        return jsonify({"error": "Toko tidak ditemukan"}), 404
    prod_count = Product.query.filter_by(seller_id=seller_id).count()
    avg_rating = db.session.query(func.avg(Product.rating)).filter(
        Product.seller_id == seller_id, Product.rating > 0
    ).scalar()
    return jsonify({
        "data": {
            "id": seller.id,
            "name": seller.name,
            "role": seller.role,
            "avatar_url": seller.avatar_url or "",
            "product_count": prod_count,
            "avg_rating": round(float(avg_rating or 0), 1),
        }
    })


@products_bp.route("/<int:product_id>", methods=["GET"])
def get_product_by_id(product_id):
    product = Product.query.get(product_id)
    if not product:
        return jsonify({"error": "Produk tidak ditemukan"}), 404
    return jsonify(product.to_dict())


# ==========================================
# 3. RUTE INTERAKSI & ULASAN
# ==========================================
@products_bp.route("/<int:product_id>/view", methods=["POST"])
@jwt_required(optional=True)
def track_view(product_id):
    product = Product.query.get(product_id)
    if not product:
        return jsonify({"status": "not_found"}), 404

    identity = get_jwt_identity()
    user_id = int(identity) if identity is not None else None
    try:
        new_interaction = Interaction(
            user_id=user_id,
            product_id=product_id,
            type="view",
            timestamp=datetime.utcnow(),
        )
        db.session.add(new_interaction)
        db.session.commit()
        return jsonify({"status": "success"}), 200
    except Exception:
        db.session.rollback()
        return jsonify({"status": "error"}), 500


@products_bp.route("/<int:product_id>/reviews", methods=["GET"])
def get_product_reviews(product_id):
    reviews = (
        Review.query.filter_by(product_id=product_id)
        .order_by(Review.created_at.desc())
        .all()
    )
    return jsonify({
        "data": [
            {
                "id": r.id,
                "user": r.user_name,
                "rating": r.rating,
                "comment": r.comment,
                "is_verified_purchase": bool(r.is_verified_purchase),
                "created_at": r.created_at.strftime("%d %b %Y") if r.created_at else "",
                "media": r.get_media(),
            }
            for r in reviews
        ]
    }), 200


# ==========================================
# 4. RUTE AI SERVICE REKOMENDASI
# ==========================================
@products_bp.route("/<int:product_id>/similar", methods=["GET"])
def get_similar_products(product_id):
    top_n = min(12, max(1, request.args.get("top_n", default=6, type=int)))
    recommendations = []

    try:
        response = requests.get(
            _ai_url(f"/recommend/similar/{product_id}?top_n={top_n}"),
            timeout=3,
        )
        if response.status_code == 200:
            rec_list = response.json().get("data", [])
            ids = [int(item.get("product_id", 0)) for item in rec_list if item.get("product_id")]
            if ids:
                prods_by_id = {
                    p.id: p for p in Product.query.filter(Product.id.in_(ids)).all()
                }
                for pid in ids:
                    if pid in prods_by_id:
                        recommendations.append(prods_by_id[pid].to_dict())
    except Exception:
        recommendations = []

    # Fallback: produk sekategori dari DB jika AI offline / produk baru belum dilatih
    if not recommendations:
        target = Product.query.get(product_id)
        q = Product.query.filter(Product.id != product_id)
        if target and target.category:
            main_cat = target.category.split("|")[0]
            same_cat = q.filter(Product.category.ilike(f"%{main_cat}%")).order_by(Product.rating.desc()).limit(top_n).all()
            recommendations = [p.to_dict() for p in same_cat]
        if not recommendations:
            fallback = q.order_by(Product.rating.desc(), Product.id.desc()).limit(top_n).all()
            recommendations = [p.to_dict() for p in fallback]

    return jsonify({"data": recommendations}), 200


@products_bp.route("/recommendations/popular", methods=["GET"])
def get_popular_recommendations():
    k = min(24, max(1, request.args.get("k", default=10, type=int)))
    recommendations = []

    try:
        response = requests.get(_ai_url(f"/recommend/popular?k={k * 2}"), timeout=2)
        if response.status_code == 200:
            rec_list = response.json().get("data") or response.json().get("recommendations") or []
            if rec_list:
                random.shuffle(rec_list)
                ids = [int(item.get("product_id", 0)) for item in rec_list[:k] if item.get("product_id")]
                prods_by_id = {p.id: p for p in Product.query.filter(Product.id.in_(ids)).all()}
                for pid in ids:
                    if pid in prods_by_id:
                        recommendations.append(prods_by_id[pid].to_dict())
    except Exception:
        recommendations = []

    if not recommendations:
        fallback_products = (
            Product.query.order_by(Product.rating.desc(), func.random()).limit(k).all()
        )
        recommendations = [p.to_dict() for p in fallback_products]

    return jsonify({"data": recommendations}), 200


@products_bp.route("/recommendations/for-me", methods=["GET"])
@jwt_required(optional=True)
def get_personalized_recommendations():
    k = min(24, max(1, request.args.get("k", default=8, type=int)))
    identity = get_jwt_identity()

    if identity is not None:
        user_id = int(identity)
        recent = (
            Interaction.query.filter_by(user_id=user_id)
            .order_by(Interaction.timestamp.desc())
            .limit(15)
            .all()
        )
        seed_ids = list(dict.fromkeys([i.product_id for i in recent]))
        purchased_ids = [i.product_id for i in recent if i.type == "purchase"]

        if seed_ids:
            try:
                res = requests.post(
                    _ai_url("/recommend/for-user"),
                    json={"product_ids": seed_ids, "exclude_ids": purchased_ids, "top_n": k},
                    timeout=3,
                )
                if res.status_code == 200:
                    rec_list = res.json().get("data", [])
                    ids = [int(item["product_id"]) for item in rec_list if item.get("product_id")]
                    prods_by_id = {p.id: p for p in Product.query.filter(Product.id.in_(ids)).all()}
                    recs = [prods_by_id[pid].to_dict() for pid in ids if pid in prods_by_id]
                    if recs:
                        return jsonify({"source": "personalized", "data": recs}), 200
            except Exception:
                pass

    # Fallback to popular
    popular_resp = get_popular_recommendations()[0].get_json()
    return jsonify({"source": "popular", "data": popular_resp.get("data", [])}), 200


# ==========================================
# 5. ALIAS CHECKOUT (MENGARAH KE LOGIKA TERPADU)
# ==========================================
@products_bp.route("/checkout", methods=["POST"])
@jwt_required()
def process_checkout():
    """Delegate legacy /api/products/checkout to unified validated checkout."""
    return checkout_order()
