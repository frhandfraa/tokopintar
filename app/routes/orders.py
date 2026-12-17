import json
import os
from datetime import datetime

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
)
from app.utils import push_notification
from ai_service.storage import is_allowed_file, upload_media_file

orders_bp = Blueprint("orders", __name__, url_prefix="/api/orders")

COURIER_OPTIONS = {
    "reguler": ("Reguler (2-3 Hari)", 12000.0),
    "hemat": ("Hemat / Ekonomi (4-6 Hari)", 8000.0),
    "express": ("Next Day Express (1 Hari)", 25000.0),
    "pickup": ("Ambil di Toko", 0.0),
}
ALLOWED_SHIPPING_VALUES = {0.0, 8000.0, 12000.0, 25000.0}


def _load_legacy_review_media():
    path = os.path.join(current_app.root_path, "static", "data", "review_media.json")
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def resolve_shipping_cost(courier_key: str, raw_shipping_cost=None):
    key = (courier_key or "").strip().lower()
    if key in COURIER_OPTIONS:
        return COURIER_OPTIONS[key][0], COURIER_OPTIONS[key][1]
    if raw_shipping_cost is not None:
        try:
            val = float(raw_shipping_cost)
            if val in ALLOWED_SHIPPING_VALUES:
                return f"Kurir (Rp {int(val):,})", val
        except (TypeError, ValueError):
            pass
    return COURIER_OPTIONS["reguler"][0], COURIER_OPTIONS["reguler"][1]


def calculate_promo_discount(code: str, subtotal: float, shipping_cost: float):
    clean_code = (code or "").strip().upper()
    if not clean_code:
        return None, 0.0, None

    promo = PromoCode.query.filter_by(code=clean_code, is_active=True).first()
    if not promo:
        return None, 0.0, "Kode promo tidak ditemukan atau sudah tidak aktif"

    min_purchase = float(promo.min_purchase or 0)
    if subtotal < min_purchase:
        return None, 0.0, f"Minimal belanja Rp {int(min_purchase):,} untuk kode {clean_code}"

    val = float(promo.value or 0)
    if promo.discount_type == "percent":
        discount = round(subtotal * (val / 100.0))
        if promo.max_discount is not None:
            discount = min(discount, float(promo.max_discount))
    elif promo.discount_type == "shipping":
        discount = min(shipping_cost, val)
    else:
        discount = min(subtotal, val)

    return promo, float(max(0.0, discount)), None


def serialize_order(order: Order):
    order_id = order.id
    created_at = order.created_at
    created_str = (
        created_at.strftime("%d %b %Y, %H:%M")
        if isinstance(created_at, datetime)
        else str(created_at or "-")
    )
    year = created_at.year if isinstance(created_at, datetime) else datetime.utcnow().year

    items_data = []
    for item in order.items:
        prod = item.product or Product.query.get(item.product_id)
        prod_name = prod.name if prod else f"Produk #{item.product_id}"
        prod_img = (
            prod.image_url
            if prod and prod.image_url
            else f"https://picsum.photos/seed/{item.product_id}/200/200"
        )
        qty = item.quantity or 1
        unit_price = float(item.price or (prod.price if prod else 0))
        variant_name = getattr(item, "variant_name", "") or ""

        items_data.append({
            "product_id": str(item.product_id),
            "variant_name": variant_name,
            "name": prod_name,
            "image_url": prod_img,
            "qty": qty,
            "price": unit_price,
        })

    return {
        "id": order_id,
        "invoice": f"INV/TP/{year}/{order_id:04d}" if order_id else "INV/TP/0000",
        "status": (order.status or "Pending").lower(),
        "status_label": order.status or "Pending",
        "payment_status": (getattr(order, "payment_status", None) or "unpaid").lower(),
        "shipment_proof_url": getattr(order, "shipment_proof_url", None) or "",
        "total_price": float(order.total or 0),
        "shipping_cost": float(order.shipping_cost or 0),
        "discount": float(order.discount or 0),
        "promo_code": order.promo_code or "",
        "courier": order.courier or "Reguler",
        "created_at": created_str,
        "tracking_number": order.tracking_number or f"TP-{100000 + (order_id or 0)}",
        "shipping_address": order.shipping_address or "Alamat utama pembeli",
        "payment_method": order.payment_method or "Transfer Bank / E-Wallet",
        "items": items_data,
    }


@orders_bp.route("/view")
def orders_view():
    return render_template("orders.html")


@orders_bp.route("/promos", methods=["GET"])
def get_public_promos():
    promos = PromoCode.query.filter_by(is_active=True).order_by(PromoCode.id.asc()).all()
    return jsonify({"data": [p.to_dict() for p in promos]}), 200


@orders_bp.route("/validate-promo", methods=["POST"])
@jwt_required()
def validate_promo():
    data = request.get_json(silent=True) or {}
    code = (data.get("code") or "").strip().upper()
    subtotal = float(data.get("subtotal") or 0)
    _, shipping_cost = resolve_shipping_cost(data.get("courier"), data.get("shipping_cost"))

    promo, discount, err = calculate_promo_discount(code, subtotal, shipping_cost)
    if err:
        return jsonify({"valid": False, "error": err}), 400
    if not promo:
        return jsonify({"valid": False, "discount": 0}), 200

    return jsonify({
        "valid": True,
        "promo": promo.to_dict(),
        "discount": discount,
    }), 200


@orders_bp.route("", methods=["GET"])
@jwt_required()
def get_my_orders():
    user_id = int(get_jwt_identity())
    status_filter = (request.args.get("status") or "").strip().lower()

    query = Order.query.filter_by(user_id=user_id)
    if status_filter and status_filter != "all":
        query = query.filter(func.lower(Order.status) == status_filter)

    orders = query.order_by(Order.id.desc()).all()
    return jsonify({"data": [serialize_order(o) for o in orders]}), 200


@orders_bp.route("/<int:order_id>", methods=["GET"])
@jwt_required()
def get_order_detail(order_id):
    user_id = int(get_jwt_identity())
    order = Order.query.get(order_id)
    if not order:
        return jsonify({"error": "Pesanan tidak ditemukan"}), 404
    user = User.query.get(user_id)
    is_staff = user and (user.role or "").lower() in ("admin", "pedagang")
    if order.user_id != user_id and not is_staff:
        return jsonify({"error": "Anda tidak memiliki akses ke pesanan ini"}), 403
    return jsonify({"data": serialize_order(order)}), 200


@orders_bp.route("/checkout", methods=["POST"])
@jwt_required()
def checkout_order():
    user_id = int(get_jwt_identity())
    data = request.get_json(silent=True) or {}
    items = data.get("items") or data.get("cart") or []

    if not items:
        return jsonify({"error": "Keranjang belanja kosong"}), 400

    try:
        subtotal = 0.0
        validated_items = []
        grouped_items = {}

        for item in items:
            raw_pid = item.get("product_id") or item.get("id")
            v_name = str(item.get("variant_name") or item.get("variant") or "").strip()
            try:
                qty = int(item.get("quantity") or item.get("qty") or 1)
                pid = int(str(raw_pid).strip())
            except (TypeError, ValueError):
                continue

            if qty <= 0:
                continue
            key = (pid, v_name)
            grouped_items[key] = grouped_items.get(key, 0) + qty

        # Urutkan product_id dan kunci baris khusus tabel products di PostgreSQL Neon (anti-outer-join error & anti-deadlock)
        locked_products = {}
        for pid in sorted({k[0] for k in grouped_items.keys()}):
            product = (
                Product.query
                .filter_by(id=pid)
                .with_for_update(of=Product)
                .first()
            )
            if not product:
                db.session.rollback()
                return jsonify({"error": f"Produk #{pid} tidak ditemukan"}), 404
            locked_products[pid] = product

        for (pid, v_name), qty in grouped_items.items():
            product = locked_products[pid]
            variants = product.get_variants() if hasattr(product, "get_variants") else []

            if variants:
                matched_variant = None
                if v_name:
                    for v in variants:
                        if v["name"].lower() == v_name.lower():
                            matched_variant = v
                            break
                if not matched_variant:
                    db.session.rollback()
                    return jsonify({"error": f"Pilih jenis/varian yang valid untuk '{product.name}'"}), 400

                if int(matched_variant["stock"]) < qty:
                    db.session.rollback()
                    return jsonify({
                        "error": f"Stok '{product.name} ({matched_variant['name']})' tidak mencukupi (sisa {matched_variant['stock']})"
                    }), 400

                unit_price = float(matched_variant["price"])
                subtotal += unit_price * qty
                validated_items.append((product, qty, unit_price, matched_variant["name"]))
            else:
                if (product.stock or 0) < qty:
                    db.session.rollback()
                    return jsonify({
                        "error": f"Stok '{product.name}' tidak mencukupi (sisa {product.stock or 0})"
                    }), 400

                unit_price = float(product.price or 0)
                subtotal += unit_price * qty
                validated_items.append((product, qty, unit_price, ""))

        if not validated_items:
            db.session.rollback()
            return jsonify({"error": "Tidak ada item valid untuk diproses"}), 400

        courier_label, shipping_cost = resolve_shipping_cost(
            data.get("courier"), data.get("shipping_cost")
        )

        promo_code_raw = (data.get("promo_code") or "").strip().upper()
        promo, discount, promo_err = calculate_promo_discount(
            promo_code_raw, subtotal, shipping_cost
        )
        if promo_err:
            db.session.rollback()
            return jsonify({"error": promo_err}), 400

        grand_total = max(0.0, subtotal + shipping_cost - discount)
        shipping_address = (data.get("shipping_address") or "").strip() or "Alamat utama pembeli"
        payment_method = (data.get("payment_method") or "").strip() or "Transfer Bank / E-Wallet"

        order = Order(
            user_id=user_id,
            total=grand_total,
            status="Pending",
            payment_status="unpaid",
            shipping_address=shipping_address,
            payment_method=payment_method,
            courier=courier_label,
            shipping_cost=shipping_cost,
            discount=discount,
            promo_code=promo.code if promo else None,
        )
        db.session.add(order)
        db.session.flush()
        order.tracking_number = f"TP-{100000 + order.id}"

        purchased_pids = set()
        seller_ids = set()
        for product, qty, unit_price, v_name in validated_items:
            variants = product.get_variants() if hasattr(product, "get_variants") else []
            if variants and v_name:
                for v in variants:
                    if v["name"].lower() == v_name.lower():
                        v["stock"] = max(0, int(v["stock"]) - qty)
                        break
                product.set_variants(variants)
            else:
                product.stock = max(0, (product.stock or 0) - qty)

            purchased_pids.add(product.id)
            if product.seller_id:
                seller_ids.add(product.seller_id)

            db.session.add(
                OrderItem(
                    order_id=order.id,
                    product_id=product.id,
                    variant_name=v_name or None,
                    quantity=qty,
                    price=unit_price,
                )
            )
            db.session.add(
                Interaction(
                    user_id=user_id,
                    product_id=product.id,
                    type="purchase",
                    timestamp=datetime.utcnow(),
                )
            )

        if purchased_pids:
            CartItem.query.filter(
                CartItem.user_id == user_id, CartItem.product_id.in_(list(purchased_pids))
            ).delete(synchronize_session=False)

        for sid in seller_ids:
            push_notification(
                sid,
                "Pesanan Baru Masuk",
                f"Pesanan #{order.id} baru dibuat pembeli (Rp {int(grand_total):,}).",
                "/api/admin/dashboard",
            )

        db.session.commit()

        return jsonify({
            "message": "Checkout berhasil! Pesanan Anda sedang diproses.",
            "order_id": order.id,
            "invoice": f"INV/TP/{order.created_at.year}/{order.id:04d}",
            "total": grand_total,
            "discount": discount,
            "shipping_cost": shipping_cost,
        }), 201

    except Exception as exc:
        db.session.rollback()
        return jsonify({"error": f"Gagal memproses pesanan: {exc}"}), 500


@orders_bp.route("/<int:order_id>/complete", methods=["POST"])
@jwt_required()
def complete_order(order_id):
    user_id = int(get_jwt_identity())
    order = Order.query.get(order_id)
    if not order:
        return jsonify({"error": "Pesanan tidak ditemukan"}), 404

    if order.user_id != user_id:
        return jsonify({"error": "Anda tidak memiliki akses ke pesanan ini"}), 403

    if (order.status or "").lower() == "dibatalkan":
        return jsonify({"error": "Pesanan yang sudah dibatalkan tidak bisa diselesaikan"}), 400

    order.status = "Selesai"
    seller_ids = {item.product.seller_id for item in order.items if item.product and item.product.seller_id}
    for sid in seller_ids:
        push_notification(
            sid,
            "Pesanan Selesai",
            f"Pembeli telah mengonfirmasi penerimaan pesanan #{order.id}.",
            "/api/admin/dashboard",
        )
    db.session.commit()
    return jsonify({
        "message": "Pesanan dikonfirmasi selesai! Silakan beri ulasan & bukti foto/video."
    }), 200


@orders_bp.route("/<int:order_id>/cancel", methods=["POST"])
@jwt_required()
def cancel_order(order_id):
    user_id = int(get_jwt_identity())
    order = Order.query.get(order_id)
    if not order:
        return jsonify({"error": "Pesanan tidak ditemukan"}), 404

    if order.user_id != user_id:
        return jsonify({"error": "Anda tidak memiliki akses ke pesanan ini"}), 403

    current_status = (order.status or "").lower()
    if current_status != "pending":
        return jsonify({"error": "Hanya pesanan berstatus Pending yang dapat dibatalkan"}), 400

    for item in order.items:
        prod = Product.query.get(item.product_id)
        if prod:
            variants = prod.get_variants() if hasattr(prod, "get_variants") else []
            v_name = getattr(item, "variant_name", "") or ""
            if variants and v_name:
                for v in variants:
                    if v["name"].lower() == v_name.lower():
                        v["stock"] = int(v["stock"]) + int(item.quantity or 0)
                        break
                prod.set_variants(variants)
            else:
                prod.stock = int(prod.stock or 0) + int(item.quantity or 0)

    order.status = "Dibatalkan"
    db.session.commit()
    return jsonify({"message": "Pesanan berhasil dibatalkan dan stok produk telah dikembalikan."}), 200


@orders_bp.route("/review", methods=["POST"])
@jwt_required()
def submit_review():
    user_id = int(get_jwt_identity())

    if request.form or request.files:
        raw_product_id = request.form.get("product_id")
        raw_rating = request.form.get("rating", 5)
        comment = (request.form.get("comment") or "").strip()
        uploaded_files = request.files.getlist("media")
    else:
        data = request.get_json(silent=True) or {}
        raw_product_id = data.get("product_id")
        raw_rating = data.get("rating", 5)
        comment = (data.get("comment") or "").strip()
        uploaded_files = []

    if not raw_product_id:
        return jsonify({"error": "ID produk tidak terbaca"}), 400

    try:
        product_id = int(str(raw_product_id).strip())
        rating = int(raw_rating)
    except (ValueError, TypeError):
        return jsonify({"error": "Format ID produk atau rating tidak valid"}), 400

    if not (1 <= rating <= 5):
        return jsonify({"error": "Rating harus antara 1 sampai 5"}), 400

    user = User.query.get(user_id)
    reviewer_name = user.name if user else "Pembeli TokoPintar"

    product = Product.query.get(product_id)
    if not product:
        return jsonify({"error": "Produk tidak ditemukan"}), 404

    has_completed_order = (
        db.session.query(OrderItem.id)
        .join(Order, OrderItem.order_id == Order.id)
        .filter(
            Order.user_id == user_id,
            OrderItem.product_id == product_id,
            func.lower(Order.status) == "selesai",
        )
        .first()
    )
    if not has_completed_order:
        return jsonify({
            "error": "Ulasan hanya dapat dikirim setelah Anda membeli dan menyelesaikan pesanan produk ini."
        }), 403

    saved_media = []
    if uploaded_files:
        for file in uploaded_files[:5]:
            if file and file.filename and is_allowed_file(file.filename, allow_video=True):
                try:
                    uploaded = upload_media_file(file, folder="reviews", allow_video=True)
                    saved_media.append(uploaded)
                except Exception as exc:
                    current_app.logger.warning(f"Skip upload bukti ulasan: {exc}")

    final_comment = comment or "Produk sesuai deskripsi, pengiriman cepat!"
    review = Review(
        product_id=product_id,
        user_id=user_id,
        user_name=reviewer_name,
        rating=rating,
        comment=final_comment,
        media_json=json.dumps(saved_media) if saved_media else None,
        is_verified_purchase=True,
    )
    db.session.add(review)
    db.session.flush()

    avg_res = db.session.query(func.avg(Review.rating)).filter(
        Review.product_id == product_id
    ).scalar()
    if avg_res is not None:
        product.rating = round(float(avg_res), 1)

    db.session.commit()
    return jsonify({
        "message": "Terima kasih! Ulasan beserta bukti foto/video Anda berhasil dipublikasikan.",
        "media_count": len(saved_media),
    }), 201


@orders_bp.route("/reviews/<product_id>", methods=["GET"])
def get_product_reviews_with_media(product_id):
    try:
        int_pid = int(str(product_id).strip())
    except (ValueError, TypeError):
        return jsonify({"data": []}), 200

    reviews = (
        Review.query.filter_by(product_id=int_pid)
        .order_by(Review.created_at.desc())
        .all()
    )
    legacy_media_map = _load_legacy_review_media().get(str(int_pid), [])

    result = []
    for r in reviews:
        media = r.get_media()
        if not media and legacy_media_map:
            for m in legacy_media_map:
                if m.get("review_id") == r.id or (
                    m.get("user_name") == r.user_name and m.get("comment") == r.comment
                ):
                    media = m.get("media", [])
                    break

        result.append({
            "id": r.id,
            "user": r.user_name,
            "rating": r.rating,
            "comment": r.comment,
            "is_verified_purchase": bool(r.is_verified_purchase),
            "created_at": r.created_at.strftime("%d %b %Y") if r.created_at else "",
            "media": media,
        })

    return jsonify({"data": result}), 200