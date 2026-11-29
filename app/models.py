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
    auth_provider = db.Column(db.String(20), default="local")
    has_local_password = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    addresses = db.relationship(
        "UserAddress", backref="user", lazy=True, cascade="all, delete-orphan"
    )
    wishlist_items = db.relationship(
        "WishlistItem", backref="user", lazy=True, cascade="all, delete-orphan"
    )
    cart_items = db.relationship(
        "CartItem", backref="user", lazy=True, cascade="all, delete-orphan"
    )

    def set_password(self, password: str):
        self.password_hash = bcrypt.hashpw(
            password.encode("utf-8"), bcrypt.gensalt()
        ).decode("utf-8")
        self.has_local_password = True

    def check_password(self, password: str) -> bool:
        if not self.password_hash or not password:
            return False
        if self.password_hash.startswith(("$2a$", "$2b$", "$2y$")):
            try:
                return bcrypt.checkpw(
                    password.encode("utf-8"), self.password_hash.encode("utf-8")
                )
            except ValueError:
                return False
        if "$" in self.password_hash:
            try:
                return check_password_hash(self.password_hash, password)
            except ValueError:
                return False
        return self.password_hash == password

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "email": self.email,
            "role": self.role,
            "phone": self.phone or "",
            "avatar_url": self.avatar_url or "",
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
    rating = db.Column(db.Float, default=0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    seller = db.relationship("User", foreign_keys=[seller_id], lazy="joined")

    def to_dict(self):
        return {
            "id": str(self.id),
            "seller_id": self.seller_id,
            "seller_name": self.seller.name if self.seller else "TokoPintar Official",
            "name": self.name,
            "category": self.category,
            "price": float(self.price or 0),
            "stock": int(self.stock or 0),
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

    def to_dict(self):
        return {
            "id": self.id,
            "user_id": self.user_id,
            "product_id": str(self.product_id),
            "type": self.type,
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
        }


class Order(db.Model):
    __tablename__ = "orders"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    total = db.Column(db.Numeric(12, 2), default=0)
    status = db.Column(db.String(20), default="Pending")
    shipping_address = db.Column(db.Text, nullable=True)
    payment_method = db.Column(db.String(100), nullable=True)
    courier = db.Column(db.String(50), nullable=True)
    shipping_cost = db.Column(db.Numeric(12, 2), default=0)
    discount = db.Column(db.Numeric(12, 2), default=0)
    promo_code = db.Column(db.String(50), nullable=True)
    tracking_number = db.Column(db.String(50), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    items = db.relationship(
        "OrderItem", backref="order", lazy=True, cascade="all, delete-orphan"
    )
    buyer = db.relationship("User", foreign_keys=[user_id], lazy=True)

    def to_dict(self):
        return {
            "id": self.id,
            "user_id": self.user_id,
            "total": float(self.total or 0),
            "status": self.status,
            "shipping_address": self.shipping_address,
            "payment_method": self.payment_method,
            "courier": self.courier,
            "shipping_cost": float(self.shipping_cost or 0),
            "discount": float(self.discount or 0),
            "promo_code": self.promo_code,
            "tracking_number": self.tracking_number or f"TP-{100000 + (self.id or 0)}",
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "items": [i.to_dict() for i in self.items],
        }


class OrderItem(db.Model):
    __tablename__ = "order_items"
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), nullable=False)
    product_id = db.Column(db.BigInteger, db.ForeignKey("products.id"), nullable=False)
    quantity = db.Column(db.Integer, default=1)
    price = db.Column(db.Numeric(12, 2), default=0)

    product = db.relationship("Product", foreign_keys=[product_id], lazy=True)

    def to_dict(self):
        return {
            "id": self.id,
            "product_id": str(self.product_id),
            "quantity": self.quantity,
            "price": float(self.price or 0),
        }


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

    __table_args__ = (
        db.UniqueConstraint("user_id", "product_id", name="uq_wishlist_user_product"),
    )


class CartItem(db.Model):
    __tablename__ = "cart_items"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    product_id = db.Column(db.BigInteger, db.ForeignKey("products.id"), nullable=False)
    quantity = db.Column(db.Integer, default=1, nullable=False)
    note = db.Column(db.String(255), nullable=True)
    selected = db.Column(db.Boolean, default=True)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    product = db.relationship("Product", foreign_keys=[product_id], lazy="joined")

    __table_args__ = (
        db.UniqueConstraint("user_id", "product_id", name="uq_cart_user_product"),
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
