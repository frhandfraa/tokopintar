import json
from datetime import datetime
import bcrypt
from werkzeug.security import check_password_hash
from app import db


class User(db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), default="pembeli")
    phone = db.Column(db.String(30), nullable=True)
    gender = db.Column(db.String(20), nullable=True)
    birth_date = db.Column(db.String(20), nullable=True)
    avatar_url = db.Column(db.String(500), nullable=True)
    address = db.Column(db.Text, nullable=True)
    store_name = db.Column(db.String(120), nullable=True)
    store_city = db.Column(db.String(100), nullable=True)
    store_banner_url = db.Column(db.String(500), nullable=True)
    store_description = db.Column(db.Text, nullable=True)
    auth_provider = db.Column(db.String(20), default="local")
    has_local_password = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    addresses = db.relationship("UserAddress", backref="user", lazy=True, cascade="all, delete-orphan")
    wishlist_items = db.relationship("WishlistItem", backref="user", lazy=True, cascade="all, delete-orphan")
    cart_items = db.relationship("CartItem", backref="user", lazy=True, cascade="all, delete-orphan")

    def set_password(self, password: str):
        self.password_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
        self.has_local_password = True

    def check_password(self, password: str) -> bool:
        if not self.password_hash or not password:
            return False
        if self.password_hash.startswith(("$2a$", "$2b$", "$2y$")):
            try:
                return bcrypt.checkpw(password.encode("utf-8"), self.password_hash.encode("utf-8"))
            except ValueError:
                return False
        if "$" in self.password_hash:
            try:
                return check_password_hash(self.password_hash, password)
            except ValueError:
                return False
        return self.password_hash == password

    def get_public_store_name(self) -> str:
        return (self.store_name or "").strip() or self.name or "TokoPintar Official"

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "email": self.email,
            "role": self.role,
            "phone": self.phone or "",
            "avatar_url": self.avatar_url or "",
            "store_name": self.get_public_store_name(),
            "store_city": self.store_city or "Padang",
            "store_banner_url": self.store_banner_url or "",
            "store_description": self.store_description or "",
            "auth_provider": self.auth_provider or "local",
        }


class UserAddress(db.Model):
    __tablename__ = "user_addresses"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    label = db.Column(db.String(50), default="Rumah")
    recipient = db.Column(db.String(100), nullable=False)
    phone = db.Column(db.String(30), nullable=False)
    full_address = db.Column(db.Text, nullable=False)
    latitude = db.Column(db.Float, nullable=True)
    longitude = db.Column(db.Float, nullable=True)
    is_primary = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {
            "id": str(self.id),
            "label": self.label or "Rumah",
            "recipient": self.recipient,
            "phone": self.phone,
            "full_address": self.full_address,
            "lat": self.latitude,
            "lng": self.longitude,
            "is_primary": bool(self.is_primary),
        }


class Product(db.Model):
    __tablename__ = "products"
    id = db.Column(db.BigInteger, primary_key=True)
    seller_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    name = db.Column(db.String(255), nullable=False)
    category = db.Column(db.String(100))
    price = db.Column(db.Numeric(12, 2), default=0)
    stock = db.Column(db.Integer, default=0)
    description = db.Column(db.Text)
    image_url = db.Column(db.String(500))
    variants_json = db.Column(db.Text, nullable=True)
    rating = db.Column(db.Float, default=0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    seller = db.relationship("User", foreign_keys=[seller_id], lazy="joined")

    def get_variants(self) -> list:
        if not self.variants_json:
            return []
        try:
            raw = json.loads(self.variants_json)
            if not isinstance(raw, list):
                return []
            clean = []
            for item in raw:
                if not isinstance(item, dict):
                    continue
                v_name = str(item.get("name") or "").strip()
                if not v_name:
                    continue
                clean.append({
                    "name": v_name,
                    "price": float(item.get("price") if item.get("price") is not None else (self.price or 0)),
                    "stock": max(0, int(item.get("stock") if item.get("stock") is not None else 0)),
                })
            return clean
        except Exception:
            return []

    def set_variants(self, variants_list):
        clean = []
        for item in (variants_list or []):
            if not isinstance(item, dict):
                continue
            v_name = str(item.get("name") or "").strip()
            if not v_name:
                continue
            v_price = max(0.0, float(item.get("price") if item.get("price") not in (None, "") else (self.price or 0)))
            v_stock = max(0, int(item.get("stock") if item.get("stock") not in (None, "") else 0))
            clean.append({"name": v_name, "price": v_price, "stock": v_stock})

        if clean:
            self.variants_json = json.dumps(clean, ensure_ascii=False)
            self.stock = sum(v["stock"] for v in clean)
            self.price = min(v["price"] for v in clean)
        else:
            self.variants_json = None

    def to_dict(self):
        variants = self.get_variants()
        total_stock = sum(v["stock"] for v in variants) if variants else int(self.stock or 0)
        display_price = min(v["price"] for v in variants) if variants else float(self.price or 0)
        return {
            "id": str(self.id),
            "seller_id": self.seller_id,
            "seller_name": self.seller.get_public_store_name() if self.seller else "TokoPintar Official",
            "seller_city": (self.seller.store_city if self.seller and self.seller.store_city else "Padang"),
            "name": self.name,
            "category": self.category,
            "price": display_price,
            "stock": total_stock,
            "variants": variants,
            "description": self.description,
            "image_url": self.image_url,
            "rating": float(self.rating or 0),
        }


class Interaction(db.Model):
    __tablename__ = "interactions"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    product_id = db.Column(db.BigInteger, db.ForeignKey("products.id"), nullable=False)
    type = db.Column(db.String(20), nullable=False)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)


class Order(db.Model):
    __tablename__ = "orders"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    total = db.Column(db.Numeric(12, 2), default=0)
    status = db.Column(db.String(20), default="Pending")
    payment_status = db.Column(db.String(30), default="unpaid")
    payment_url = db.Column(db.String(500), nullable=True)
    shipment_proof_url = db.Column(db.String(500), nullable=True)
    shipping_address = db.Column(db.Text, nullable=True)
    payment_method = db.Column(db.String(100), nullable=True)
    courier = db.Column(db.String(50), nullable=True)
    shipping_cost = db.Column(db.Numeric(12, 2), default=0)
    discount = db.Column(db.Numeric(12, 2), default=0)
    promo_code = db.Column(db.String(50), nullable=True)
    tracking_number = db.Column(db.String(50), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    items = db.relationship("OrderItem", backref="order", lazy=True, cascade="all, delete-orphan")
    buyer = db.relationship("User", foreign_keys=[user_id], lazy=True)


class OrderItem(db.Model):
    __tablename__ = "order_items"
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), nullable=False)
    product_id = db.Column(db.BigInteger, db.ForeignKey("products.id"), nullable=False)
    variant_name = db.Column(db.String(120), nullable=True)
    quantity = db.Column(db.Integer, default=1)
    price = db.Column(db.Numeric(12, 2), default=0)

    product = db.relationship("Product", foreign_keys=[product_id], lazy=True)


class Review(db.Model):
    __tablename__ = "reviews"
    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(db.BigInteger, db.ForeignKey("products.id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    user_name = db.Column(db.String(100), nullable=False)
    rating = db.Column(db.Integer, nullable=False)
    comment = db.Column(db.Text, nullable=False)
    media_json = db.Column(db.Text, nullable=True)
    is_verified_purchase = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def get_media(self):
        if not self.media_json:
            return []
        try:
            data = json.loads(self.media_json)
            return data if isinstance(data, list) else []
        except Exception:
            return []


class WishlistItem(db.Model):
    __tablename__ = "wishlist_items"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    product_id = db.Column(db.BigInteger, db.ForeignKey("products.id"), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    product = db.relationship("Product", foreign_keys=[product_id], lazy="joined")
    __table_args__ = (db.UniqueConstraint("user_id", "product_id", name="uq_wishlist_user_product"),)


class CartItem(db.Model):
    __tablename__ = "cart_items"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    product_id = db.Column(db.BigInteger, db.ForeignKey("products.id"), nullable=False)
    variant_name = db.Column(db.String(120), default="", nullable=False)
    quantity = db.Column(db.Integer, default=1, nullable=False)
    note = db.Column(db.String(255), nullable=True)
    selected = db.Column(db.Boolean, default=True)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    product = db.relationship("Product", foreign_keys=[product_id], lazy="joined")
    __table_args__ = (
        db.UniqueConstraint("user_id", "product_id", "variant_name", name="uq_cart_user_product_variant"),
    )


class PromoCode(db.Model):
    __tablename__ = "promo_codes"
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(50), unique=True, nullable=False)
    description = db.Column(db.String(200), nullable=True)
    discount_type = db.Column(db.String(20), nullable=False, default="percent")
    value = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    min_purchase = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    max_discount = db.Column(db.Numeric(12, 2), nullable=True)
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {
            "id": self.id,
            "code": self.code,
            "description": self.description or "",
            "discount_type": self.discount_type,
            "value": float(self.value or 0),
            "min_purchase": float(self.min_purchase or 0),
            "max_discount": float(self.max_discount) if self.max_discount is not None else None,
            "is_active": bool(self.is_active),
        }


class Notification(db.Model):
    __tablename__ = "notifications"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    title = db.Column(db.String(150), nullable=False)
    message = db.Column(db.Text, nullable=False)
    link = db.Column(db.String(255), nullable=True)
    is_read = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {
            "id": self.id,
            "title": self.title,
            "message": self.message,
            "link": self.link or "/api/orders/view",
            "is_read": bool(self.is_read),
            "created_at": self.created_at.strftime("%d %b %Y, %H:%M") if self.created_at else "",
        }


class ProductDiscussion(db.Model):
    __tablename__ = "product_discussions"
    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(db.BigInteger, db.ForeignKey("products.id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    parent_id = db.Column(db.Integer, db.ForeignKey("product_discussions.id"), nullable=True)
    message = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    author = db.relationship("User", foreign_keys=[user_id], lazy="joined")
    replies = db.relationship(
        "ProductDiscussion",
        backref=db.backref("parent", remote_side=[id]),
        lazy=True,
        cascade="all, delete-orphan",
    )


class OrderComplaint(db.Model):
    __tablename__ = "order_complaints"
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    reason = db.Column(db.String(120), nullable=False)
    description = db.Column(db.Text, nullable=False)
    proof_url = db.Column(db.String(500), nullable=True)
    status = db.Column(db.String(30), default="Menunggu Tanggapan")
    seller_response = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    buyer = db.relationship("User", foreign_keys=[user_id], lazy="joined")
    order = db.relationship("Order", foreign_keys=[order_id], lazy="joined")

    def to_dict(self):
        return {
            "id": self.id,
            "order_id": self.order_id,
            "invoice": f"INV/TP/{self.order.created_at.year if self.order and self.order.created_at else 2026}/{self.order_id:04d}",
            "buyer_name": self.buyer.name if self.buyer else f"User #{self.user_id}",
            "reason": self.reason,
            "description": self.description,
            "proof_url": self.proof_url or "",
            "status": self.status,
            "seller_response": self.seller_response or "",
            "created_at": self.created_at.strftime("%d %b %Y, %H:%M") if self.created_at else "",
        }