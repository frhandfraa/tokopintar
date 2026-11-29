from flask import Blueprint, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from app import db
from app.models import CartItem, Product, WishlistItem

cart_bp = Blueprint("cart", __name__)


def _serialize_cart_item(ci: CartItem):
    p = ci.product
    if not p:
        return None
    return {
        "id": str(p.id),
        "product_id": str(p.id),
        "name": f"{p.name} (Catatan: {ci.note})" if ci.note else p.name,
        "raw_name": p.name,
        "note": ci.note or "",
        "price": float(p.price or 0),
        "stock": int(p.stock or 0),
        "image": p.image_url or "",
        "image_url": p.image_url or "",
        "qty": int(ci.quantity or 1),
        "selected": bool(ci.selected),
    }


@cart_bp.route("/api/cart", methods=["GET"])
@jwt_required()
def get_cart():
    user_id = int(get_jwt_identity())
    items = (
        CartItem.query.filter_by(user_id=user_id)
        .order_by(CartItem.updated_at.desc())
        .all()
    )
    data = [s for s in (_serialize_cart_item(ci) for ci in items) if s]
    return jsonify({"data": data}), 200


@cart_bp.route("/api/cart", methods=["POST"])
@jwt_required()
def add_to_cart():
    user_id = int(get_jwt_identity())
    data = request.get_json(silent=True) or {}
    raw_pid = data.get("product_id") or data.get("id")
    try:
        pid = int(str(raw_pid).strip())
        qty = int(data.get("qty") or data.get("quantity") or 1)
    except (TypeError, ValueError):
        return jsonify({"error": "ID produk atau jumlah tidak valid"}), 400

    if qty <= 0:
        return jsonify({"error": "Jumlah minimal 1"}), 400

    product = Product.query.get(pid)
    if not product:
        return jsonify({"error": "Produk tidak ditemukan"}), 404

    note = (data.get("note") or "").strip()[:255] or None
    existing = CartItem.query.filter_by(user_id=user_id, product_id=pid).first()
    new_qty = (existing.quantity if existing else 0) + qty

    if (product.stock or 0) < new_qty:
        return jsonify({"error": f"Stok '{product.name}' tersisa {product.stock or 0}"}), 400

    if existing:
        existing.quantity = new_qty
        existing.selected = True
        if note:
            existing.note = note
    else:
        db.session.add(
            CartItem(
                user_id=user_id,
                product_id=pid,
                quantity=new_qty,
                note=note,
                selected=True,
            )
        )

    db.session.commit()
    return get_cart()


@cart_bp.route("/api/cart/<int:product_id>", methods=["PUT"])
@jwt_required()
def update_cart_item(product_id):
    user_id = int(get_jwt_identity())
    ci = CartItem.query.filter_by(user_id=user_id, product_id=product_id).first()
    if not ci:
        return jsonify({"error": "Item tidak ada di keranjang"}), 404

    data = request.get_json(silent=True) or {}
    if "qty" in data or "quantity" in data:
        try:
            qty = int(data.get("qty") if "qty" in data else data.get("quantity"))
        except (TypeError, ValueError):
            return jsonify({"error": "Jumlah tidak valid"}), 400
        if qty <= 0:
            db.session.delete(ci)
            db.session.commit()
            return get_cart()
        if ci.product and (ci.product.stock or 0) < qty:
            return jsonify({"error": f"Stok maksimal {ci.product.stock or 0}"}), 400
        ci.quantity = qty

    if "selected" in data:
        ci.selected = bool(data["selected"])

    db.session.commit()
    return get_cart()


@cart_bp.route("/api/cart/<int:product_id>", methods=["DELETE"])
@jwt_required()
def delete_cart_item(product_id):
    user_id = int(get_jwt_identity())
    ci = CartItem.query.filter_by(user_id=user_id, product_id=product_id).first()
    if ci:
        db.session.delete(ci)
        db.session.commit()
    return get_cart()


@cart_bp.route("/api/cart/sync", methods=["POST"])
@jwt_required()
def sync_cart():
    """Merge guest localStorage cart items into the user's DB cart."""
    user_id = int(get_jwt_identity())
    data = request.get_json(silent=True) or {}
    incoming = data.get("items") or []

    for item in incoming:
        raw_pid = item.get("product_id") or item.get("id")
        try:
            pid = int(str(raw_pid).strip())
            qty = max(1, int(item.get("qty") or item.get("quantity") or 1))
        except (TypeError, ValueError):
            continue

        product = Product.query.get(pid)
        if not product or (product.stock or 0) <= 0:
            continue

        ci = CartItem.query.filter_by(user_id=user_id, product_id=pid).first()
        capped_qty = min(qty, int(product.stock or 0))
        if ci:
            ci.quantity = min(max(ci.quantity, capped_qty), int(product.stock or 0))
        else:
            db.session.add(
                CartItem(
                    user_id=user_id,
                    product_id=pid,
                    quantity=capped_qty,
                    selected=bool(item.get("selected", True)),
                )
            )

    db.session.commit()
    return get_cart()


# ==========================================
# WISHLIST API
# ==========================================
@cart_bp.route("/api/wishlist", methods=["GET"])
@jwt_required()
def get_wishlist():
    user_id = int(get_jwt_identity())
    rows = (
        WishlistItem.query.filter_by(user_id=user_id)
        .order_by(WishlistItem.created_at.desc())
        .all()
    )
    items = []
    for row in rows:
        p = row.product
        if p:
            items.append({
                "id": str(p.id),
                "name": p.name,
                "price": float(p.price or 0),
                "image": p.image_url or "",
                "image_url": p.image_url or "",
                "stock": int(p.stock or 0),
                "rating": float(p.rating or 0),
            })
    return jsonify({"data": items}), 200


@cart_bp.route("/api/wishlist/toggle", methods=["POST"])
@jwt_required()
def toggle_wishlist():
    user_id = int(get_jwt_identity())
    data = request.get_json(silent=True) or {}
    raw_pid = data.get("product_id") or data.get("id")
    try:
        pid = int(str(raw_pid).strip())
    except (TypeError, ValueError):
        return jsonify({"error": "ID produk tidak valid"}), 400

    product = Product.query.get(pid)
    if not product:
        return jsonify({"error": "Produk tidak ditemukan"}), 404

    existing = WishlistItem.query.filter_by(user_id=user_id, product_id=pid).first()
    if existing:
        db.session.delete(existing)
        in_wishlist = False
    else:
        db.session.add(WishlistItem(user_id=user_id, product_id=pid))
        in_wishlist = True

    db.session.commit()
    resp = get_wishlist()[0].get_json()
    return jsonify({"in_wishlist": in_wishlist, "data": resp["data"]}), 200


@cart_bp.route("/api/wishlist/sync", methods=["POST"])
@jwt_required()
def sync_wishlist():
    user_id = int(get_jwt_identity())
    data = request.get_json(silent=True) or {}
    incoming = data.get("items") or []

    for item in incoming:
        raw_pid = item.get("product_id") or item.get("id") if isinstance(item, dict) else item
        try:
            pid = int(str(raw_pid).strip())
        except (TypeError, ValueError):
            continue
        if not Product.query.get(pid):
            continue
        if not WishlistItem.query.filter_by(user_id=user_id, product_id=pid).first():
            db.session.add(WishlistItem(user_id=user_id, product_id=pid))

    db.session.commit()
    return get_wishlist()
