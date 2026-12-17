import os
import secrets
import time
from functools import wraps

import requests
from flask import Blueprint, current_app, jsonify, render_template, request
from flask_jwt_extended import get_jwt_identity, jwt_required
from sqlalchemy import func

from app import db
from app.models import (
    CartItem,
    Interaction,
    Order,
    OrderItem,
    Product,
    PromoCode,
    Review,
    User,
    WishlistItem,
)
from app.utils import push_notification
from ai_service.recommender import ContentBasedRecommender
from ai_service.storage import upload_media_file

admin_bp = Blueprint("admin", __name__, url_prefix="/api/admin")
dashboard_bp = Blueprint("dashboard", __name__, url_prefix="/api/dashboard")

ALLOWED_ORDER_STATUSES = {"Pending", "Diproses", "Dikirim", "Selesai", "Dibatalkan"}


def _get_staff_user():
    user_id = int(get_jwt_identity())
    user = User.query.get(user_id)
    role = (getattr(user, "role", "") or "").lower()
    if not user or role not in ("admin", "pedagang"):
        return None, False
    return user, (role == "admin")


def admin_or_seller_required(fn):
    @wraps(fn)
    @jwt_required()
    def wrapper(*args, **kwargs):
        user, is_admin = _get_staff_user()
        if not user:
            return jsonify({"error": "Akses ditolak. Khusus Admin atau Pedagang."}), 403
        return fn(*args, current_staff=user, is_admin=is_admin, **kwargs)

    return wrapper


def admin_only_required(fn):
    @wraps(fn)
    @jwt_required()
    def wrapper(*args, **kwargs):
        user, is_admin = _get_staff_user()
        if not user or not is_admin:
            return jsonify({"error": "Akses ditolak. Khusus Admin."}), 403
        return fn(*args, current_staff=user, **kwargs)

    return wrapper


def _generate_unique_product_id() -> int:
    while True:
        candidate = int(time.time() * 1000) * 1000 + secrets.randbelow(1000)
        if not Product.query.get(candidate):
            return candidate


@admin_bp.route("/dashboard")
def dashboard_view():
    return render_template("admin_dashboard.html")


def _build_stats_payload(current_staff, is_admin):
    prod_query = Product.query
    if not is_admin:
        prod_query = prod_query.filter(Product.seller_id == current_staff.id)

    total_products = prod_query.count()
    low_prods = (
        prod_query.filter(Product.stock <= 5)
        .order_by(Product.stock.asc())
        .limit(15)
        .all()
    )
    low_stock_list = [
        {"id": str(p.id), "name": p.name, "stock": p.stock or 0}
        for p in low_prods
    ]

    if is_admin:
        total_orders = Order.query.count()
        pending_orders = Order.query.filter(func.lower(Order.status) == "pending").count()
        rev_sum = (
            db.session.query(func.coalesce(func.sum(Order.total), 0))
            .filter(func.lower(Order.status) != "dibatalkan")
            .scalar()
        )
        total_revenue = float(rev_sum or 0)

        top_rows = (
            db.session.query(
                OrderItem.product_id,
                func.sum(OrderItem.quantity).label("total_sold"),
            )
            .join(Order, OrderItem.order_id == Order.id)
            .filter(func.lower(Order.status) != "dibatalkan")
            .group_by(OrderItem.product_id)
            .order_by(func.sum(OrderItem.quantity).desc())
            .limit(5)
            .all()
        )

        views_count = Interaction.query.filter_by(type="view").count()
        clicks_count = Interaction.query.filter_by(type="click").count()
        purchases_count = Interaction.query.filter_by(type="purchase").count()
    else:
        seller_order_ids_q = (
            db.session.query(OrderItem.order_id)
            .join(Product, OrderItem.product_id == Product.id)
            .filter(Product.seller_id == current_staff.id)
            .distinct()
        )
        total_orders = seller_order_ids_q.count()
        pending_orders = (
            db.session.query(Order.id)
            .filter(Order.id.in_(seller_order_ids_q), func.lower(Order.status) == "pending")
            .count()
        )

        rev_sum = (
            db.session.query(
                func.coalesce(func.sum(OrderItem.price * OrderItem.quantity), 0)
            )
            .join(Product, OrderItem.product_id == Product.id)
            .join(Order, OrderItem.order_id == Order.id)
            .filter(
                Product.seller_id == current_staff.id,
                func.lower(Order.status) != "dibatalkan",
            )
            .scalar()
        )
        total_revenue = float(rev_sum or 0)

        top_rows = (
            db.session.query(
                OrderItem.product_id,
                func.sum(OrderItem.quantity).label("total_sold"),
            )
            .join(Product, OrderItem.product_id == Product.id)
            .join(Order, OrderItem.order_id == Order.id)
            .filter(
                Product.seller_id == current_staff.id,
                func.lower(Order.status) != "dibatalkan",
            )
            .group_by(OrderItem.product_id)
            .order_by(func.sum(OrderItem.quantity).desc())
            .limit(5)
            .all()
        )

        views_count = (
            db.session.query(Interaction.id)
            .join(Product, Interaction.product_id == Product.id)
            .filter(Product.seller_id == current_staff.id, Interaction.type == "view")
            .count()
        )
        clicks_count = (
            db.session.query(Interaction.id)
            .join(Product, Interaction.product_id == Product.id)
            .filter(Product.seller_id == current_staff.id, Interaction.type == "click")
            .count()
        )
        purchases_count = (
            db.session.query(Interaction.id)
            .join(Product, Interaction.product_id == Product.id)
            .filter(Product.seller_id == current_staff.id, Interaction.type == "purchase")
            .count()
        )

    top_products_list = []
    for pid, sold in top_rows:
        prod = Product.query.get(pid)
        if prod:
            top_products_list.append({
                "id": str(prod.id),
                "name": prod.name[:25] + ("..." if len(prod.name) > 25 else ""),
                "total_sold": int(sold or 0),
            })

    ctr_percentage = round((clicks_count / views_count) * 100, 1) if views_count > 0 else 0.0

    return {
        "scope": "global" if is_admin else "seller",
        "total_revenue": total_revenue,
        "total_orders": total_orders,
        "pending_orders": pending_orders,
        "total_products": total_products,
        "ctr_percentage": ctr_percentage,
        "total_views": views_count,
        "total_clicks": clicks_count,
        "total_purchases": purchases_count,
        "low_stock": low_stock_list,
        "top_products": top_products_list,
    }


@admin_bp.route("/stats", methods=["GET"])
@admin_or_seller_required
def get_admin_stats(current_staff, is_admin):
    return jsonify({
        "status": "success",
        "data": _build_stats_payload(current_staff, is_admin),
    }), 200


@admin_bp.route("/products", methods=["GET"])
@admin_or_seller_required
def get_admin_products(current_staff, is_admin):
    page = max(1, request.args.get("page", 1, type=int))
    per_page = min(50, max(1, request.args.get("per_page", 10, type=int)))
    search = (request.args.get("search") or "").strip()

    query = Product.query
    if not is_admin:
        query = query.filter(Product.seller_id == current_staff.id)
    if search:
        query = query.filter(Product.name.ilike(f"%{search}%"))

    pagination = query.order_by(Product.id.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )

    items = [
        {
            "id": str(p.id),
            "id_str": str(p.id),
            "seller_id": p.seller_id,
            "name": p.name,
            "category": p.category or "Umum",
            "price": float(p.price or 0),
            "stock": int(p.stock or 0),
            "image_url": p.image_url or "",
            "description": p.description or "",
            "variants": getattr(p, "variants", None) or [],
        }
        for p in pagination.items
    ]

    return jsonify({
        "data": items,
        "meta": {
            "current_page": pagination.page,
            "total_pages": pagination.pages or 1,
            "total_items": pagination.total,
        },
    }), 200


@admin_bp.route("/products/upload-image", methods=["POST"])
@admin_or_seller_required
def upload_product_image(current_staff, is_admin):
    if "image" not in request.files:
        return jsonify({"error": "File gambar tidak ditemukan"}), 400

    try:
        uploaded = upload_media_file(request.files["image"], folder="products", allow_video=False)
        return jsonify({
            "message": "Foto produk berhasil diunggah!",
            "image_url": uploaded["url"],
        }), 201
    except ValueError as err:
        return jsonify({"error": str(err)}), 400
    except Exception as exc:
        return jsonify({"error": f"Gagal mengunggah gambar: {exc}"}), 500


@admin_bp.route("/products", methods=["POST"])
@admin_or_seller_required
def create_admin_product(current_staff, is_admin):
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "Nama produk wajib diisi"}), 400

    try:
        price = float(data.get("price") or 0)
        stock = int(data.get("stock") or 0)
    except (TypeError, ValueError):
        return jsonify({"error": "Harga dan stok harus berupa angka"}), 400

    if price < 0 or stock < 0:
        return jsonify({"error": "Harga dan stok tidak boleh bernilai negatif"}), 400

    try:
        product = Product(
            id=_generate_unique_product_id(),
            seller_id=current_staff.id,
            name=name,
            category=(data.get("category") or "Umum").strip(),
            price=price,
            stock=stock,
            image_url=(data.get("image_url") or "").strip(),
            description=(data.get("description") or "").strip(),
        )
        if hasattr(product, "variants") and "variants" in data:
            product.variants = data.get("variants") or []
        db.session.add(product)
        db.session.commit()
        return jsonify({"message": "Produk berhasil ditambahkan!", "id": str(product.id)}), 201
    except Exception as exc:
        db.session.rollback()
        return jsonify({"error": str(exc)}), 500


@admin_bp.route("/products/<product_id>", methods=["PUT"])
@admin_or_seller_required
def update_admin_product(product_id, current_staff, is_admin):
    data = request.get_json(silent=True) or {}
    try:
        pid = int(str(product_id).strip())
    except ValueError:
        return jsonify({"error": "ID produk tidak valid"}), 400

    product = Product.query.get(pid)
    if not product:
        return jsonify({"error": "Produk tidak ditemukan"}), 404

    if not is_admin and product.seller_id != current_staff.id:
        return jsonify({"error": "Anda tidak berhak mengubah produk milik toko lain"}), 403

    try:
        if "name" in data and data["name"] is not None:
            new_name = str(data["name"]).strip()
            if not new_name:
                return jsonify({"error": "Nama produk tidak boleh kosong"}), 400
            product.name = new_name
        if "category" in data and data["category"] is not None:
            product.category = str(data["category"]).strip()
        if "price" in data and data["price"] is not None:
            price = float(data["price"])
            if price < 0:
                return jsonify({"error": "Harga tidak boleh negatif"}), 400
            product.price = price
        if "stock" in data and data["stock"] is not None:
            stock = int(data["stock"])
            if stock < 0:
                return jsonify({"error": "Stok tidak boleh negatif"}), 400
            product.stock = stock
        if "image_url" in data and data["image_url"] is not None:
            product.image_url = str(data["image_url"]).strip()
        if "description" in data and data["description"] is not None:
            product.description = str(data["description"]).strip()
        if hasattr(product, "variants") and "variants" in data:
            product.variants = data.get("variants") or []

        db.session.commit()
        return jsonify({"message": "Produk berhasil diperbarui!"}), 200
    except (TypeError, ValueError):
        db.session.rollback()
        return jsonify({"error": "Format harga atau stok tidak valid"}), 400
    except Exception as exc:
        db.session.rollback()
        return jsonify({"error": str(exc)}), 500


@admin_bp.route("/products/<product_id>", methods=["DELETE"])
@admin_or_seller_required
def delete_admin_product(product_id, current_staff, is_admin):
    try:
        pid = int(str(product_id).strip())
    except ValueError:
        return jsonify({"error": "ID produk tidak valid"}), 400

    product = Product.query.get(pid)
    if not product:
        return jsonify({"error": "Produk tidak ditemukan"}), 404

    if not is_admin and product.seller_id != current_staff.id:
        return jsonify({"error": "Anda tidak berhak menghapus produk milik toko lain"}), 403

    if OrderItem.query.filter_by(product_id=pid).first():
        return jsonify({
            "error": "Produk memiliki riwayat transaksi dan tidak dapat dihapus. Ubah stok menjadi 0 untuk menonaktifkannya."
        }), 400

    try:
        Interaction.query.filter_by(product_id=pid).delete(synchronize_session=False)
        Review.query.filter_by(product_id=pid).delete(synchronize_session=False)
        CartItem.query.filter_by(product_id=pid).delete(synchronize_session=False)
        WishlistItem.query.filter_by(product_id=pid).delete(synchronize_session=False)
        db.session.delete(product)
        db.session.commit()
        return jsonify({"message": "Produk berhasil dihapus!"}), 200
    except Exception as exc:
        db.session.rollback()
        return jsonify({"error": str(exc)}), 500


@admin_bp.route("/orders", methods=["GET"])
@admin_or_seller_required
def get_admin_orders(current_staff, is_admin):
    page = max(1, request.args.get("page", 1, type=int))
    per_page = min(50, max(1, request.args.get("per_page", 10, type=int)))
    status_filter = (request.args.get("status") or "").strip().lower()

    query = Order.query
    if not is_admin:
        seller_order_ids = (
            db.session.query(OrderItem.order_id)
            .join(Product, OrderItem.product_id == Product.id)
            .filter(Product.seller_id == current_staff.id)
            .distinct()
        )
        query = query.filter(Order.id.in_(seller_order_ids))

    if status_filter and status_filter != "all":
        query = query.filter(func.lower(Order.status) == status_filter)

    pagination = query.order_by(Order.id.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )

    orders_data = []
    for o in pagination.items:
        buyer = o.buyer or User.query.get(o.user_id)
        buyer_name = buyer.name if buyer else f"User #{o.user_id}"
        buyer_email = buyer.email if buyer else "-"

        items_list = []
        seller_subtotal = 0.0
        for item in o.items:
            prod = item.product or Product.query.get(item.product_id)
            if not is_admin and (not prod or prod.seller_id != current_staff.id):
                continue
            qty = item.quantity or 1
            unit_price = float(item.price or (prod.price if prod else 0))
            line_sub = unit_price * qty
            seller_subtotal += line_sub
            items_list.append({
                "product_id": str(item.product_id),
                "name": prod.name if prod else f"Produk #{item.product_id}",
                "image_url": prod.image_url if prod else "",
                "variant_label": getattr(item, "variant_label", "") or "",
                "qty": qty,
                "price": unit_price,
                "subtotal": line_sub,
            })

        year = o.created_at.year if o.created_at else 2026
        created_str = o.created_at.strftime("%Y-%m-%d %H:%M") if o.created_at else "-"

        orders_data.append({
            "id": o.id,
            "invoice": f"INV/TP/{year}/{o.id:04d}",
            "user_id": o.user_id,
            "customer_name": buyer_name,
            "customer_email": buyer_email,
            "total": float(o.total or 0) if is_admin else seller_subtotal,
            "date": created_str,
            "status": o.status or "Pending",
            "payment_status": getattr(o, "payment_status", None) or "unpaid",
            "shipping_address": o.shipping_address or "Alamat belum dicantumkan",
            "payment_method": o.payment_method or "Transfer Bank / E-Wallet",
            "tracking_number": o.tracking_number or f"TP-{100000 + o.id}",
            "shipment_proof_url": getattr(o, "shipment_proof_url", None) or "",
            "items": items_list,
        })

    return jsonify({
        "data": orders_data,
        "meta": {
            "current_page": pagination.page,
            "total_pages": pagination.pages or 1,
            "total_items": pagination.total,
        },
    }), 200


@admin_bp.route("/orders/<int:order_id>", methods=["PUT"])
@admin_or_seller_required
def update_admin_order_status(order_id, current_staff, is_admin):
    data = request.get_json(silent=True) or {}
    new_status = (data.get("status") or "").strip()
    if new_status not in ALLOWED_ORDER_STATUSES:
        return jsonify({"error": f"Status harus salah satu dari: {', '.join(sorted(ALLOWED_ORDER_STATUSES))}"}), 400

    order = Order.query.get(order_id)
    if not order:
        return jsonify({"error": "Pesanan tidak ditemukan"}), 404

    if not is_admin:
        owns_item = (
            db.session.query(OrderItem.id)
            .join(Product, OrderItem.product_id == Product.id)
            .filter(OrderItem.order_id == order.id, Product.seller_id == current_staff.id)
            .first()
        )
        if not owns_item:
            return jsonify({"error": "Anda tidak berhak mengubah pesanan milik toko lain"}), 403

    try:
        prev_status = (order.status or "").lower()
        if new_status.lower() == "dibatalkan" and prev_status != "dibatalkan":
            for item in order.items:
                prod = Product.query.get(item.product_id)
                if prod:
                    prod.stock = int(prod.stock or 0) + int(item.quantity or 0)

        order.status = new_status
        if "tracking_number" in data and data["tracking_number"] is not None:
            order.tracking_number = str(data["tracking_number"]).strip()
        if hasattr(order, "shipment_proof_url") and "shipment_proof_url" in data and data["shipment_proof_url"] is not None:
            order.shipment_proof_url = str(data["shipment_proof_url"]).strip()
        if hasattr(order, "payment_status") and "payment_status" in data and data["payment_status"] is not None:
            order.payment_status = str(data["payment_status"]).strip()

        db.session.commit()
        push_notification(
            order.user_id,
            f"Pesanan #{order_id} {new_status}",
            f"Status pesanan Anda diperbarui menjadi {new_status}.",
            link="/api/orders/view",
        )
        return jsonify({"message": f"Status pesanan #{order_id} diubah menjadi {new_status}"}), 200
    except Exception as exc:
        db.session.rollback()
        return jsonify({"error": str(exc)}), 500


@admin_bp.route("/promos", methods=["GET"])
@admin_only_required
def list_promos(current_staff):
    promos = PromoCode.query.order_by(PromoCode.id.desc()).all()
    return jsonify({"data": [p.to_dict() for p in promos]}), 200


@admin_bp.route("/promos", methods=["POST"])
@admin_only_required
def create_promo(current_staff):
    data = request.get_json(silent=True) or {}
    code = (data.get("code") or "").strip().upper()
    discount_type = (data.get("discount_type") or "percent").strip().lower()
    if not code:
        return jsonify({"error": "Kode promo wajib diisi"}), 400
    if discount_type not in ("percent", "fixed", "shipping"):
        return jsonify({"error": "Tipe diskon harus percent, fixed, atau shipping"}), 400
    if PromoCode.query.filter_by(code=code).first():
        return jsonify({"error": f"Kode promo {code} sudah ada"}), 400

    try:
        value = float(data.get("value") or 0)
        min_purchase = float(data.get("min_purchase") or 0)
        max_discount = float(data["max_discount"]) if data.get("max_discount") not in (None, "") else None
    except (TypeError, ValueError):
        return jsonify({"error": "Nilai diskon harus berupa angka"}), 400

    promo = PromoCode(
        code=code,
        description=(data.get("description") or "").strip(),
        discount_type=discount_type,
        value=value,
        min_purchase=min_purchase,
        max_discount=max_discount,
        is_active=bool(data.get("is_active", True)),
    )
    db.session.add(promo)
    db.session.commit()
    return jsonify({"message": f"Promo {code} berhasil dibuat!", "data": promo.to_dict()}), 201


@admin_bp.route("/promos/<int:promo_id>/toggle", methods=["POST"])
@admin_only_required
def toggle_promo(promo_id, current_staff):
    promo = PromoCode.query.get(promo_id)
    if not promo:
        return jsonify({"error": "Promo tidak ditemukan"}), 404
    promo.is_active = not bool(promo.is_active)
    db.session.commit()
    return jsonify({"message": "Status promo diperbarui", "data": promo.to_dict()}), 200


@admin_bp.route("/ai/retrain", methods=["POST"])
@admin_or_seller_required
def trigger_ai_retrain(current_staff, is_admin):
    ai_base = (current_app.config.get("AI_SERVICE_URL") or os.getenv("AI_SERVICE_URL", "")).strip().rstrip("/")
    if ai_base:
        try:
            res = requests.post(f"{ai_base}/recommend/retrain", timeout=20)
            payload = res.json()
            if res.status_code == 200:
                return jsonify({"message": payload.get("msg", "Model AI berhasil dilatih ulang!")}), 200
        except Exception:
            pass

    # Fallback langsung melatih model TF-IDF dari database Neon (aman di Vercel)
    try:
        products = Product.query.all()
        if not products:
            return jsonify({"error": "Belum ada produk untuk melatih model AI."}), 400

        weights = {"view": 1.0, "click": 1.5, "wishlist": 2.0, "cart": 3.0, "purchase": 5.0}
        pop_map = {}
        for inter in Interaction.query.all():
            pid = int(inter.product_id)
            pop_map[pid] = pop_map.get(pid, 0.0) + weights.get((inter.type or "").lower(), 1.0)

        rows = [
            {
                "id": int(p.id),
                "name": p.name or "",
                "category": p.category or "",
                "description": p.description or "",
                "rating": float(p.rating or 0),
                "popularity_score": pop_map.get(int(p.id), 0.0),
            }
            for p in products
        ]
        rec = ContentBasedRecommender()
        rec.fit(rows)
        model_path = "/tmp/tokopintar_model.pkl" if os.getenv("VERCEL") else "ai_service/models/model.pkl"
        rec.save(model_path)
        return jsonify({"message": f"Model AI berhasil dilatih ulang dengan {len(rows)} produk dari Neon!"}), 200
    except Exception as exc:
        return jsonify({"error": f"Gagal melatih ulang AI: {exc}"}), 500


@dashboard_bp.route("/popular", methods=["GET"])
@admin_or_seller_required
def dashboard_popular(current_staff, is_admin):
    stats = _build_stats_payload(current_staff, is_admin)
    return jsonify({"data": stats["top_products"]}), 200


@dashboard_bp.route("/ctr", methods=["GET"])
@admin_or_seller_required
def dashboard_ctr(current_staff, is_admin):
    stats = _build_stats_payload(current_staff, is_admin)
    return jsonify({
        "data": {
            "views": stats["total_views"],
            "clicks": stats["total_clicks"],
            "purchases": stats["total_purchases"],
            "ctr_percentage": stats["ctr_percentage"],
        }
    }), 200


@dashboard_bp.route("/summary", methods=["GET"])
@admin_or_seller_required
def dashboard_summary(current_staff, is_admin):
    stats = _build_stats_payload(current_staff, is_admin)
    return jsonify({
        "data": {
            "total_products": stats["total_products"],
            "total_orders": stats["total_orders"],
            "total_revenue": stats["total_revenue"],
            "ctr_percentage": stats["ctr_percentage"],
        }
    }), 200