from flask import Blueprint, jsonify, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from app import db
from app.models import Interaction, Product

interactions_bp = Blueprint("interactions", __name__)


@interactions_bp.route("", methods=["POST"])
@jwt_required(optional=True)
def track():
    data = request.get_json(silent=True) or {}
    interaction_type = (data.get("type") or "").strip().lower()
    raw_product_id = data.get("product_id")

    if interaction_type not in ("view", "click", "purchase"):
        return jsonify({"error": "Tipe interaksi tidak valid"}), 400

    try:
        product_id = int(str(raw_product_id).strip())
    except (TypeError, ValueError):
        return jsonify({"error": "ID produk tidak valid"}), 400

    if not Product.query.get(product_id):
        return jsonify({"error": "Produk tidak ditemukan"}), 404

    identity = get_jwt_identity()
    user_id = int(identity) if identity is not None else None

    interaction = Interaction(
        user_id=user_id,
        product_id=product_id,
        type=interaction_type,
    )
    db.session.add(interaction)
    db.session.commit()
    return jsonify(interaction.to_dict()), 201
