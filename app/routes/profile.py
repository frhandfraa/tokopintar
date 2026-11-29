import os
import uuid
from flask import Blueprint, current_app, jsonify, render_template, request
from flask_jwt_extended import get_jwt_identity, jwt_required
from werkzeug.utils import secure_filename

from app import db
from app.models import User, UserAddress

profile_bp = Blueprint("profile", __name__, url_prefix="/api/profile")

ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}


def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def mask_email(email):
    if not email or "@" not in email:
        return email or "-"
    local, domain = email.split("@", 1)
    if len(local) <= 2:
        return f"{local[0]}***@{domain}"
    return f"{local[:2]}***@{domain}"


def mask_phone(phone):
    if not phone:
        return ""
    digits = str(phone).strip()
    if len(digits) <= 2:
        return digits
    return "*" * (len(digits) - 2) + digits[-2:]


def _sync_primary_address_text(user):
    primary = UserAddress.query.filter_by(user_id=user.id, is_primary=True).first()
    if not primary:
        primary = UserAddress.query.filter_by(user_id=user.id).first()
        if primary:
            primary.is_primary = True
    user.address = primary.full_address if primary else None


# --- VIEW HALAMAN PROFIL PELANGGAN ---
@profile_bp.route("/view")
def profile_view():
    return render_template("profile.html")


# --- API AMBIL DATA PROFIL LENGKAP ---
@profile_bp.route("", methods=["GET"])
@jwt_required()
def get_profile():
    user_id = int(get_jwt_identity())
    user = User.query.get(user_id)
    if not user:
        return jsonify({"error": "Pengguna tidak ditemukan"}), 404

    addresses = (
        UserAddress.query.filter_by(user_id=user.id)
        .order_by(UserAddress.is_primary.desc(), UserAddress.id.desc())
        .all()
    )
    addr_list = [a.to_dict() for a in addresses]

    if user.address and not addr_list:
        addr_list = [{
            "id": "addr-default",
            "label": "Rumah",
            "recipient": user.name,
            "phone": user.phone or "-",
            "full_address": user.address,
            "lat": None,
            "lng": None,
            "is_primary": True,
        }]

    return jsonify({
        "data": {
            "id": user.id,
            "name": user.name,
            "email": user.email,
            "masked_email": mask_email(user.email),
            "role": user.role,
            "phone": user.phone or "",
            "masked_phone": mask_phone(user.phone),
            "gender": user.gender or "Laki-laki",
            "birth_date": user.birth_date or "",
            "avatar_url": user.avatar_url or "",
            "auth_provider": user.auth_provider or "local",
            "has_local_password": bool(
                user.has_local_password if user.has_local_password is not None else True
            ),
            "addresses": addr_list,
        }
    }), 200


# --- API UPDATE BIODATA PROFIL ---
@profile_bp.route("", methods=["PUT", "POST"])
@jwt_required()
def update_profile():
    user_id = int(get_jwt_identity())
    user = User.query.get(user_id)
    if not user:
        return jsonify({"error": "Pengguna tidak ditemukan"}), 404

    data = request.get_json(silent=True) or {}
    new_name = (data.get("name") or "").strip()
    phone = (data.get("phone") or "").strip()
    gender = (data.get("gender") or user.gender or "Laki-laki").strip()
    birth_date = (data.get("birth_date") or "").strip()

    if new_name:
        user.name = new_name
    user.phone = phone
    user.gender = gender
    user.birth_date = birth_date

    db.session.commit()

    return jsonify({
        "message": "Profil berhasil diperbarui!",
        "user_name": user.name,
        "data": user.to_dict(),
    }), 200


# --- API UPLOAD FOTO PROFIL ---
@profile_bp.route("/avatar", methods=["POST"])
@jwt_required()
def upload_avatar():
    user_id = int(get_jwt_identity())
    user = User.query.get(user_id)
    if not user:
        return jsonify({"error": "Pengguna tidak ditemukan"}), 404

    if "avatar" not in request.files:
        return jsonify({"error": "Tidak ada file gambar yang dipilih"}), 400

    file = request.files["avatar"]
    if not file or not file.filename:
        return jsonify({"error": "Nama file tidak valid"}), 400

    if not allowed_file(file.filename):
        return jsonify({"error": "Format gambar harus JPG, JPEG, PNG, atau WEBP"}), 400

    ext = secure_filename(file.filename).rsplit(".", 1)[1].lower()
    filename = f"user_{user_id}_{uuid.uuid4().hex[:8]}.{ext}"

    upload_folder = os.path.join(current_app.root_path, "static", "uploads", "profiles")
    os.makedirs(upload_folder, exist_ok=True)
    file.save(os.path.join(upload_folder, filename))

    # Clean up old local avatar if applicable
    old_avatar = user.avatar_url or ""
    if old_avatar.startswith("/static/uploads/profiles/"):
        old_path = os.path.join(current_app.root_path, old_avatar.lstrip("/"))
        if os.path.exists(old_path):
            try:
                os.remove(old_path)
            except OSError:
                pass

    avatar_url = f"/static/uploads/profiles/{filename}"
    user.avatar_url = avatar_url
    db.session.commit()

    return jsonify({
        "message": "Foto profil berhasil diperbarui!",
        "avatar_url": avatar_url,
    }), 200


# --- API MANAJEMEN BUKU ALAMAT ---
@profile_bp.route("/addresses", methods=["POST"])
@jwt_required()
def add_address():
    user_id = int(get_jwt_identity())
    user = User.query.get(user_id)
    if not user:
        return jsonify({"error": "Pengguna tidak ditemukan"}), 404

    data = request.get_json(silent=True) or {}
    label = (data.get("label") or "Rumah").strip()
    recipient = (data.get("recipient") or "").strip()
    phone = (data.get("phone") or "").strip()
    full_address = (data.get("full_address") or "").strip()
    is_primary = bool(data.get("is_primary", False))

    if not recipient or not phone or not full_address:
        return jsonify({"error": "Nama penerima, nomor HP, dan alamat lengkap wajib diisi"}), 400

    try:
        lat = float(data["lat"]) if data.get("lat") not in (None, "") else None
        lng = float(data["lng"]) if data.get("lng") not in (None, "") else None
    except (TypeError, ValueError):
        return jsonify({"error": "Koordinat GPS tidak valid"}), 400

    existing_count = UserAddress.query.filter_by(user_id=user.id).count()
    if existing_count == 0:
        is_primary = True

    if is_primary:
        UserAddress.query.filter_by(user_id=user.id).update({"is_primary": False})

    new_addr = UserAddress(
        user_id=user.id,
        label=label,
        recipient=recipient,
        phone=phone,
        full_address=full_address,
        latitude=lat,
        longitude=lng,
        is_primary=is_primary,
    )
    db.session.add(new_addr)
    if is_primary:
        user.address = full_address
    db.session.commit()

    addresses = (
        UserAddress.query.filter_by(user_id=user.id)
        .order_by(UserAddress.is_primary.desc(), UserAddress.id.desc())
        .all()
    )
    return jsonify({
        "message": "Alamat baru berhasil ditambahkan!",
        "addresses": [a.to_dict() for a in addresses],
    }), 201


@profile_bp.route("/addresses/<int:addr_id>", methods=["PUT"])
@jwt_required()
def update_address(addr_id):
    user_id = int(get_jwt_identity())
    user = User.query.get(user_id)
    addr = UserAddress.query.filter_by(id=addr_id, user_id=user_id).first()
    if not user or not addr:
        return jsonify({"error": "Alamat tidak ditemukan"}), 404

    data = request.get_json(silent=True) or {}
    recipient = (data.get("recipient") or addr.recipient).strip()
    phone = (data.get("phone") or addr.phone).strip()
    full_address = (data.get("full_address") or addr.full_address).strip()
    label = (data.get("label") or addr.label).strip()
    is_primary = bool(data.get("is_primary", addr.is_primary))

    if not recipient or not phone or not full_address:
        return jsonify({"error": "Nama penerima, nomor HP, dan alamat lengkap wajib diisi"}), 400

    try:
        lat = float(data["lat"]) if data.get("lat") not in (None, "") else None
        lng = float(data["lng"]) if data.get("lng") not in (None, "") else None
    except (TypeError, ValueError):
        return jsonify({"error": "Koordinat GPS tidak valid"}), 400

    if is_primary:
        UserAddress.query.filter_by(user_id=user_id).update({"is_primary": False})

    addr.label = label
    addr.recipient = recipient
    addr.phone = phone
    addr.full_address = full_address
    addr.latitude = lat
    addr.longitude = lng
    addr.is_primary = is_primary

    _sync_primary_address_text(user)
    db.session.commit()

    addresses = (
        UserAddress.query.filter_by(user_id=user_id)
        .order_by(UserAddress.is_primary.desc(), UserAddress.id.desc())
        .all()
    )
    return jsonify({
        "message": "Alamat berhasil diperbarui!",
        "addresses": [a.to_dict() for a in addresses],
    }), 200


@profile_bp.route("/addresses/<int:addr_id>/primary", methods=["POST"])
@jwt_required()
def set_primary_address(addr_id):
    user_id = int(get_jwt_identity())
    user = User.query.get(user_id)
    addr = UserAddress.query.filter_by(id=addr_id, user_id=user_id).first()
    if not user or not addr:
        return jsonify({"error": "Alamat tidak ditemukan"}), 404

    UserAddress.query.filter_by(user_id=user_id).update({"is_primary": False})
    addr.is_primary = True
    user.address = addr.full_address
    db.session.commit()

    addresses = (
        UserAddress.query.filter_by(user_id=user_id)
        .order_by(UserAddress.is_primary.desc(), UserAddress.id.desc())
        .all()
    )
    return jsonify({
        "message": "Alamat utama diperbarui!",
        "addresses": [a.to_dict() for a in addresses],
    }), 200


@profile_bp.route("/addresses/<int:addr_id>", methods=["DELETE"])
@jwt_required()
def delete_address(addr_id):
    user_id = int(get_jwt_identity())
    user = User.query.get(user_id)
    addr = UserAddress.query.filter_by(id=addr_id, user_id=user_id).first()
    if not user or not addr:
        return jsonify({"error": "Alamat tidak ditemukan"}), 404

    db.session.delete(addr)
    db.session.flush()
    _sync_primary_address_text(user)
    db.session.commit()

    addresses = (
        UserAddress.query.filter_by(user_id=user_id)
        .order_by(UserAddress.is_primary.desc(), UserAddress.id.desc())
        .all()
    )
    return jsonify({
        "message": "Alamat dihapus.",
        "addresses": [a.to_dict() for a in addresses],
    }), 200


# --- API UBAH PASSWORD ---
@profile_bp.route("/password", methods=["POST"])
@jwt_required()
def change_password():
    user_id = int(get_jwt_identity())
    user = User.query.get(user_id)
    if not user:
        return jsonify({"error": "Pengguna tidak ditemukan"}), 404

    data = request.get_json(silent=True) or {}
    old_password = data.get("old_password") or ""
    new_password = data.get("new_password") or ""
    confirm_password = data.get("confirm_password") or ""

    if len(new_password) < 6:
        return jsonify({"error": "Password baru minimal 6 karakter"}), 400

    if new_password != confirm_password:
        return jsonify({"error": "Konfirmasi password baru tidak cocok"}), 400

    requires_old = bool(
        user.has_local_password if user.has_local_password is not None else True
    )
    if requires_old:
        if not old_password:
            return jsonify({"error": "Password lama wajib diisi"}), 400
        if not user.check_password(old_password):
            return jsonify({"error": "Password lama yang Anda masukkan salah"}), 400

    user.set_password(new_password)
    db.session.commit()
    return jsonify({"message": "Password berhasil diubah!"}), 200
