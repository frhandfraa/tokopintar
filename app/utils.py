import time
from collections import defaultdict, deque
from functools import wraps
from flask import jsonify, request
from app import db
from app.models import Notification

_RATE_BUCKETS = defaultdict(deque)


def rate_limit(max_calls: int = 10, window_seconds: int = 60, key_prefix: str = "rl"):
    """Decorator pembatas laju permintaan (rate limiter) ringan untuk Vercel."""
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            forwarded = request.headers.get("X-Forwarded-For", "")
            client_ip = forwarded.split(",")[0].strip() if forwarded else (request.remote_addr or "unknown")
            bucket_key = f"{key_prefix}:{client_ip}"

            now = time.time()
            dq = _RATE_BUCKETS[bucket_key]
            while dq and (now - dq[0]) > window_seconds:
                dq.popleft()

            if len(dq) >= max_calls:
                retry_after = int(window_seconds - (now - dq[0])) + 1
                return jsonify({
                    "error": f"Terlalu banyak permintaan. Coba lagi dalam {retry_after} detik."
                }), 429

            dq.append(now)
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def push_notification(user_id: int, title: str, message: str, link: str = "/api/orders/view"):
    """Simpan notifikasi in-app ke database untuk pembeli atau pedagang."""
    if not user_id:
        return
    try:
        notif = Notification(
            user_id=int(user_id),
            title=title[:150],
            message=message,
            link=link,
        )
        db.session.add(notif)
    except Exception:
        pass