import json
import os
from sqlalchemy import inspect, text


DEFAULT_PROMOS = [
    {
        "code": "TOKOPINTAR10",
        "description": "Diskon 10% (maks. Rp 100.000, min. belanja Rp 50.000)",
        "discount_type": "percent",
        "value": 10,
        "min_purchase": 50000,
        "max_discount": 100000,
    },
    {
        "code": "GRATISONGKIR",
        "description": "Potongan ongkos kirim hingga Rp 25.000",
        "discount_type": "shipping",
        "value": 25000,
        "min_purchase": 0,
        "max_discount": 25000,
    },
    {
        "code": "HEMAT20K",
        "description": "Potongan langsung Rp 20.000 (min. belanja Rp 150.000)",
        "discount_type": "fixed",
        "value": 20000,
        "min_purchase": 150000,
        "max_discount": 20000,
    },
]


def ensure_schema_and_seed_defaults(app, db):
    """Ensure new tables/columns exist safely without breaking existing DBs."""
    from app.models import PromoCode, User, UserAddress, Order, Review

    try:
        db.create_all()
    except Exception as exc:
        app.logger.warning(f"Schema init skipped (DB unavailable): {exc}")
        return

    engine = db.engine
    dialect = engine.dialect.name
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())

    alter_map = {
        "users": {
            "phone": "VARCHAR(30)",
            "gender": "VARCHAR(20)",
            "birth_date": "VARCHAR(20)",
            "avatar_url": "VARCHAR(500)",
            "address": "TEXT",
            "auth_provider": "VARCHAR(20) DEFAULT 'local'",
            "has_local_password": "BOOLEAN DEFAULT TRUE",
        },
        "orders": {
            "shipping_address": "TEXT",
            "payment_method": "VARCHAR(100)",
            "courier": "VARCHAR(50)",
            "shipping_cost": "NUMERIC(12, 2) DEFAULT 0",
            "discount": "NUMERIC(12, 2) DEFAULT 0",
            "promo_code": "VARCHAR(50)",
            "tracking_number": "VARCHAR(50)",
            "updated_at": "TIMESTAMP",
        },
        "reviews": {
            "user_id": "INTEGER",
            "media_json": "TEXT",
            "is_verified_purchase": "BOOLEAN DEFAULT TRUE",
        },
    }

    with engine.begin() as conn:
        for table, cols in alter_map.items():
            if table not in existing_tables:
                continue
            current_cols = {c["name"] for c in inspector.get_columns(table)}
            for col_name, col_type in cols.items():
                if col_name not in current_cols:
                    conn.execute(
                        text(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_type}")
                    )

        if dialect == "postgresql" and "interactions" in existing_tables:
            try:
                conn.execute(
                    text("ALTER TABLE interactions ALTER COLUMN user_id DROP NOT NULL")
                )
            except Exception:
                pass

    # Seed default promo codes
    if PromoCode.query.count() == 0:
        for p in DEFAULT_PROMOS:
            db.session.add(PromoCode(**p, is_active=True))
        db.session.commit()

    # One-time migration of legacy static JSON files into DB (if present)
    _migrate_legacy_json(app, db, User, UserAddress, Order, Review)


def _migrate_legacy_json(app, db, User, UserAddress, Order, Review):
    data_dir = os.path.join(app.root_path, "static", "data")
    if not os.path.isdir(data_dir):
        return

    changed = False

    # 1. User profiles
    prof_path = os.path.join(data_dir, "user_profiles.json")
    if os.path.exists(prof_path):
        try:
            with open(prof_path, "r", encoding="utf-8") as f:
                profiles = json.load(f)
            for uid_str, info in profiles.items():
                user = User.query.get(int(uid_str))
                if not user:
                    continue
                if info.get("phone") and not user.phone:
                    user.phone = info["phone"]
                    changed = True
                if info.get("gender") and not user.gender:
                    user.gender = info["gender"]
                    changed = True
                if info.get("birth_date") and not user.birth_date:
                    user.birth_date = info["birth_date"]
                    changed = True
                if info.get("avatar_url") and not user.avatar_url:
                    user.avatar_url = info["avatar_url"]
                    changed = True
                if not user.addresses and info.get("addresses"):
                    for addr in info["addresses"]:
                        db.session.add(
                            UserAddress(
                                user_id=user.id,
                                label=addr.get("label") or "Rumah",
                                recipient=addr.get("recipient") or user.name,
                                phone=addr.get("phone") or "-",
                                full_address=addr.get("full_address") or "",
                                is_primary=bool(addr.get("is_primary", False)),
                            )
                        )
                    changed = True
        except Exception:
            pass

    # 2. Order metadata
    meta_path = os.path.join(data_dir, "order_meta.json")
    if os.path.exists(meta_path):
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                metas = json.load(f)
            for oid_str, meta in metas.items():
                order = Order.query.get(int(oid_str))
                if not order:
                    continue
                if meta.get("shipping_address") and not order.shipping_address:
                    order.shipping_address = meta["shipping_address"]
                    changed = True
                if meta.get("payment_method") and not order.payment_method:
                    order.payment_method = meta["payment_method"]
                    changed = True
                if meta.get("shipping_cost") and not order.shipping_cost:
                    order.shipping_cost = meta["shipping_cost"]
                    changed = True
                if meta.get("discount") and not order.discount:
                    order.discount = meta["discount"]
                    changed = True
        except Exception:
            pass

    # 3. Review media
    rev_path = os.path.join(data_dir, "review_media.json")
    if os.path.exists(rev_path):
        try:
            with open(rev_path, "r", encoding="utf-8") as f:
                rev_map = json.load(f)
            for _, items in rev_map.items():
                for entry in items:
                    rid = entry.get("review_id")
                    media = entry.get("media")
                    if rid and media:
                        review = Review.query.get(int(rid))
                        if review and not review.media_json:
                            review.media_json = json.dumps(media)
                            changed = True
        except Exception:
            pass

    if changed:
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
