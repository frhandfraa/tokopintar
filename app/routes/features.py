import csv
import io
from datetime import datetime
from flask import Blueprint, Response, jsonify, render_template, request
from flask_jwt_extended import get_jwt_identity, jwt_required
from sqlalchemy import func
from app import db
from app.models import (
    Notification,
    Order,
    OrderComplaint,
    OrderItem,
    Product,
    ProductDiscussion,
    Review,
    User,
)
from app.utils import push_notification, rate_limit

features_bp = Blueprint("features", __name__, url_prefix="/api/features")


@features_bp.route("/notifications", methods=["GET"])
@jwt_required()
def get_notifications():
    user_id = int(get_jwt_identity())
    items = (
        Notification.query.filter_by(user_id=user_id)
        .order_by(Notification.created_at.desc())
        .limit(30)
        .all()
    )
    unread_count = Notification.query.filter_by(user_id=user_id, is_read=False).count()
    return jsonify({
        "unread_count": unread_count,
        "notifications": [n.to_dict() for n in items],
    }), 200


@features_bp.route("/notifications/read-all", methods=["POST"])
@jwt_required()
def mark_all_notifications_read():
    user_id = int(get_jwt_identity())
    Notification.query.filter_by(user_id=user_id, is_read=False).update({"is_read": True})
    db.session.commit()
    return jsonify({"message": "Semua notifikasi ditandai sudah dibaca."}), 200


@features_bp.route("/notifications/<int:notif_id>/read", methods=["POST"])
@jwt_required()
def mark_notification_read(notif_id):
    user_id = int(get_jwt_identity())
    notif = Notification.query.filter_by(id=notif_id, user_id=user_id).first()
    if not notif:
        return jsonify({"error": "Notifikasi tidak ditemukan."}), 404
    notif.is_read = True
    db.session.commit()
    return jsonify({"message": "Notifikasi dibaca."}), 200


@features_bp.route("/products/<int:product_id>/discussions", methods=["GET"])
def list_discussions(product_id):
    top_level = (
        ProductDiscussion.query.filter_by(product_id=product_id, parent_id=None)
        .order_by(ProductDiscussion.created_at.desc())
        .all()
    )

    def serialize(d):
        author = d.author
        return {
            "id": d.id,
            "user_id": d.user_id,
            "user_name": author.name if author else "Pengguna",
            "user_role": author.role if author else "pembeli",
            "message": d.message,
            "created_at": d.created_at.strftime("%d %b %Y, %H:%M") if d.created_at else "",
            "replies": [
                {
                    "id": r.id,
                    "user_id": r.user_id,
                    "user_name": r.author.name if r.author else "Pengguna",
                    "user_role": r.author.role if r.author else "pembeli",
                    "message": r.message,
                    "created_at": r.created_at.strftime("%d %b %Y, %H:%M") if r.created_at else "",
                }
                for r in sorted(d.replies, key=lambda x: x.created_at or datetime.utcnow())
            ],
        }

    return jsonify({"discussions": [serialize(d) for d in top_level]}), 200


@features_bp.route("/products/<int:product_id>/discussions", methods=["POST"])
@jwt_required()
@rate_limit(max_calls=15, window_seconds=60, key_prefix="disc")
def post_discussion(product_id):
    user_id = int(get_jwt_identity())
    data = request.get_json(silent=True) or {}
    message = str(data.get("message") or "").strip()
    parent_id = data.get("parent_id")

    if not message:
        return jsonify({"error": "Pesan diskusi tidak boleh kosong."}), 400

    product = Product.query.get(product_id)
    if not product:
        return jsonify({"error": "Produk tidak ditemukan."}), 404

    disc = ProductDiscussion(
        product_id=product_id,
        user_id=user_id,
        parent_id=int(parent_id) if parent_id else None,
        message=message,
    )
    db.session.add(disc)

    if product.seller_id and product.seller_id != user_id and not parent_id:
        push_notification(
            product.seller_id,
            "Pertanyaan Produk Baru",
            f"Ada pertanyaan baru pada produk {product.name}.",
            f"/api/products/{product.id}/view",
        )
    elif parent_id:
        parent = ProductDiscussion.query.get(int(parent_id))
        if parent and parent.user_id != user_id:
            push_notification(
                parent.user_id,
                "Balasan Diskusi Produk",
                f"Pertanyaan Anda pada {product.name} telah dibalas.",
                f"/api/products/{product.id}/view",
            )

    db.session.commit()
    return jsonify({"message": "Diskusi berhasil dikirim.", "id": disc.id}), 201


@features_bp.route("/orders/<int:order_id>/complaints", methods=["POST"])
@jwt_required()
def submit_complaint(order_id):
    user_id = int(get_jwt_identity())
    order = Order.query.filter_by(id=order_id, user_id=user_id).first()
    if not order:
        return jsonify({"error": "Pesanan tidak ditemukan."}), 404

    data = request.get_json(silent=True) or {}
    reason = str(data.get("reason") or "").strip()
    description = str(data.get("description") or "").strip()
    proof_url = str(data.get("proof_url") or "").strip()

    if not reason or not description:
        return jsonify({"error": "Alasan dan deskripsi komplain wajib diisi."}), 400

    complaint = OrderComplaint(
        order_id=order.id,
        user_id=user_id,
        reason=reason[:120],
        description=description,
        proof_url=proof_url or None,
        status="Menunggu Tanggapan",
    )
    db.session.add(complaint)

    seller_ids = {item.product.seller_id for item in order.items if item.product and item.product.seller_id}
    for sid in seller_ids:
        push_notification(
            sid,
            "Komplain Pesanan Baru",
            f"Pesanan #{order.id} memiliki komplain: {reason}.",
            "/api/admin/view",
        )

    db.session.commit()
    return jsonify({"message": "Komplain berhasil diajukan.", "complaint": complaint.to_dict()}), 201


@features_bp.route("/complaints", methods=["GET"])
@jwt_required()
def list_complaints():
    user_id = int(get_jwt_identity())
    user = User.query.get(user_id)
    if not user:
        return jsonify({"error": "Pengguna tidak ditemukan."}), 404

    if user.role == "admin":
        complaints = OrderComplaint.query.order_by(OrderComplaint.created_at.desc()).all()
    elif user.role == "pedagang":
        seller_product_ids = [p.id for p in Product.query.filter_by(seller_id=user.id).all()]
        order_ids = [
            oi.order_id
            for oi in OrderItem.query.filter(OrderItem.product_id.in_(seller_product_ids)).all()
        ] if seller_product_ids else []
        complaints = (
            OrderComplaint.query.filter(OrderComplaint.order_id.in_(order_ids))
            .order_by(OrderComplaint.created_at.desc())
            .all()
        ) if order_ids else []
    else:
        complaints = (
            OrderComplaint.query.filter_by(user_id=user.id)
            .order_by(OrderComplaint.created_at.desc())
            .all()
        )

    return jsonify({"complaints": [c.to_dict() for c in complaints]}), 200


@features_bp.route("/complaints/<int:complaint_id>/respond", methods=["POST"])
@jwt_required()
def respond_complaint(complaint_id):
    user_id = int(get_jwt_identity())
    user = User.query.get(user_id)
    if not user or user.role not in ("admin", "pedagang"):
        return jsonify({"error": "Akses ditolak."}), 403

    complaint = OrderComplaint.query.get(complaint_id)
    if not complaint:
        return jsonify({"error": "Komplain tidak ditemukan."}), 404

    data = request.get_json(silent=True) or {}
    response_text = str(data.get("seller_response") or "").strip()
    new_status = str(data.get("status") or "Diproses").strip()

    complaint.seller_response = response_text
    complaint.status = new_status
    push_notification(
        complaint.user_id,
        "Tanggapan Komplain Pesanan",
        f"Komplain pesanan #{complaint.order_id} diperbarui ke status: {new_status}.",
        "/api/orders/view",
    )
    db.session.commit()
    return jsonify({"message": "Tanggapan komplain disimpan.", "complaint": complaint.to_dict()}), 200


@features_bp.route("/stores/<int:seller_id>", methods=["GET"])
def get_public_store(seller_id):
    seller = User.query.get(seller_id)
    if not seller or seller.role not in ("pedagang", "admin"):
        return jsonify({"error": "Toko tidak ditemukan."}), 404

    products = Product.query.filter_by(seller_id=seller.id).order_by(Product.created_at.desc()).all()
    product_ids = [p.id for p in products]

    avg_rating = 0.0
    total_sold = 0
    if product_ids:
        rating_val = (
            db.session.query(func.avg(Review.rating))
            .filter(Review.product_id.in_(product_ids))
            .scalar()
        )
        avg_rating = round(float(rating_val or 0), 1)
        sold_val = (
            db.session.query(func.coalesce(func.sum(OrderItem.quantity), 0))
            .filter(OrderItem.product_id.in_(product_ids))
            .scalar()
        )
        total_sold = int(sold_val or 0)

    return jsonify({
        "store": {
            "id": seller.id,
            "store_name": seller.get_public_store_name(),
            "store_city": seller.store_city or "Padang",
            "store_banner_url": seller.store_banner_url or "",
            "store_description": seller.store_description or "Menyediakan produk pilihan berkualitas di TokoPintar.",
            "avatar_url": seller.avatar_url or "",
            "total_products": len(products),
            "total_sold": total_sold,
            "avg_rating": avg_rating,
        },
        "products": [p.to_dict() for p in products],
    }), 200


@features_bp.route("/stores/<int:seller_id>/view", methods=["GET"])
def store_view(seller_id):
    return render_template("store.html", seller_id=seller_id)


@features_bp.route("/stores/me", methods=["PUT"])
@jwt_required()
def update_my_store():
    user_id = int(get_jwt_identity())
    user = User.query.get(user_id)
    if not user or user.role not in ("pedagang", "admin"):
        return jsonify({"error": "Hanya pedagang/admin yang dapat mengatur profil toko."}), 403

    data = request.get_json(silent=True) or {}
    if "store_name" in data:
        user.store_name = str(data["store_name"]).strip()[:120]
    if "store_city" in data:
        user.store_city = str(data["store_city"]).strip()[:100]
    if "store_banner_url" in data:
        user.store_banner_url = str(data["store_banner_url"]).strip()[:500]
    if "store_description" in data:
        user.store_description = str(data["store_description"]).strip()

    db.session.commit()
    return jsonify({"message": "Profil toko berhasil diperbarui.", "user": user.to_dict()}), 200


@features_bp.route("/orders/<int:order_id>/pay", methods=["POST"])
@jwt_required()
@rate_limit(max_calls=10, window_seconds=60, key_prefix="pay")
def simulate_payment(order_id):
    user_id = int(get_jwt_identity())
    order = Order.query.filter_by(id=order_id, user_id=user_id).first()
    if not order:
        return jsonify({"error": "Pesanan tidak ditemukan."}), 404

    if order.payment_status == "paid":
        return jsonify({"message": "Pesanan sudah dibayar.", "order_id": order.id}), 200

    order.payment_status = "paid"
    order.status = "Diproses"

    push_notification(
        user_id,
        "Pembayaran Berhasil",
        f"Pembayaran untuk pesanan #{order.id} telah terverifikasi dan sedang diproses.",
        "/api/orders/view",
    )

    seller_ids = {item.product.seller_id for item in order.items if item.product and item.product.seller_id}
    for sid in seller_ids:
        push_notification(
            sid,
            "Pesanan Baru Dibayar",
            f"Pesanan #{order.id} sudah dibayar pembeli. Segera siapkan paket!",
            "/api/admin/view",
        )

    db.session.commit()
    return jsonify({
        "message": "Pembayaran berhasil diverifikasi secara otomatis.",
        "payment_status": order.payment_status,
        "status": order.status,
    }), 200


@features_bp.route("/payments/webhook", methods=["POST"])
def payment_webhook():
    payload = request.get_json(silent=True) or {}
    order_id_raw = str(payload.get("order_id") or "")
    tx_status = str(payload.get("transaction_status") or payload.get("status") or "").lower()

    digits = "".join(ch for ch in order_id_raw if ch.isdigit())
    if not digits:
        return jsonify({"error": "order_id tidak valid"}), 400

    order = Order.query.get(int(digits))
    if not order:
        return jsonify({"error": "Order tidak ditemukan"}), 404

    if tx_status in ("settlement", "capture", "paid", "succeeded"):
        order.payment_status = "paid"
        order.status = "Diproses"
        push_notification(
            order.user_id,
            "Pembayaran Terkonfirmasi",
            f"Pesanan #{order.id} telah terbayar dan siap diproses penjual.",
            "/api/orders/view",
        )
    elif tx_status in ("expire", "cancel", "deny", "failed"):
        order.payment_status = "failed"
        order.status = "Dibatalkan"

    db.session.commit()
    return jsonify({"received": True, "order_id": order.id, "payment_status": order.payment_status}), 200


@features_bp.route("/reports/export-csv", methods=["GET"])
@jwt_required()
def export_sales_csv():
    user_id = int(get_jwt_identity())
    user = User.query.get(user_id)
    if not user or user.role not in ("admin", "pedagang"):
        return jsonify({"error": "Akses ditolak."}), 403

    if user.role == "admin":
        orders = Order.query.order_by(Order.created_at.desc()).all()
    else:
        seller_product_ids = [p.id for p in Product.query.filter_by(seller_id=user.id).all()]
        order_ids = [
            oi.order_id
            for oi in OrderItem.query.filter(OrderItem.product_id.in_(seller_product_ids)).all()
        ] if seller_product_ids else []
        orders = (
            Order.query.filter(Order.id.in_(order_ids))
            .order_by(Order.created_at.desc())
            .all()
        ) if order_ids else []

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Order ID",
        "Tanggal",
        "Pembeli",
        "Status Pesanan",
        "Status Pembayaran",
        "Metode Bayar",
        "Kurir",
        "No Resi",
        "Diskon",
        "Ongkir",
        "Total",
    ])

    for o in orders:
        writer.writerow([
            f"INV/TP/{o.created_at.year if o.created_at else 2026}/{o.id:04d}",
            o.created_at.strftime("%Y-%m-%d %H:%M") if o.created_at else "",
            o.buyer.name if o.buyer else f"User #{o.user_id}",
            o.status,
            o.payment_status or "unpaid",
            o.payment_method or "-",
            o.courier or "-",
            o.tracking_number or "-",
            float(o.discount or 0),
            float(o.shipping_cost or 0),
            float(o.total or 0),
        ])

    filename = f"laporan_penjualan_tokopintar_{datetime.utcnow().strftime('%Y%m%d')}.csv"
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@features_bp.route("/orders/<int:order_id>/shipment-proof", methods=["POST"])
@jwt_required()
def update_shipment_proof(order_id):
    user_id = int(get_jwt_identity())
    user = User.query.get(user_id)
    if not user or user.role not in ("admin", "pedagang"):
        return jsonify({"error": "Akses ditolak."}), 403

    order = Order.query.get(order_id)
    if not order:
        return jsonify({"error": "Pesanan tidak ditemukan."}), 404

    data = request.get_json(silent=True) or {}
    tracking_number = str(data.get("tracking_number") or "").strip()
    proof_url = str(data.get("shipment_proof_url") or "").strip()

    if not tracking_number and not proof_url:
        return jsonify({"error": "Nomor resi atau URL foto bukti kirim wajib diisi."}), 400

    if tracking_number:
        order.tracking_number = tracking_number[:50]
    if proof_url:
        order.shipment_proof_url = proof_url[:500]
    order.status = "Dikirim"

    push_notification(
        order.user_id,
        "Pesanan Telah Dikirim",
        f"Pesanan #{order.id} sudah dikirim dengan resi {order.tracking_number or '-'}.",
        "/api/orders/view",
    )
    db.session.commit()
    return jsonify({
        "message": "Bukti pengiriman berhasil disimpan.",
        "tracking_number": order.tracking_number,
        "shipment_proof_url": order.shipment_proof_url,
        "status": order.status,
    }), 200