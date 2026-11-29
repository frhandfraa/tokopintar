import json
import os
import redis
from dotenv import load_dotenv

load_dotenv()

_redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
r = redis.from_url(_redis_url, socket_connect_timeout=1, socket_timeout=1)


def set_similar(product_id, recommendations, top_n=5, ttl=7200):
    try:
        r.setex(f"rec:product:{product_id}:n:{top_n}", ttl, json.dumps(recommendations))
    except Exception:
        pass


def get_similar(product_id, top_n=5):
    try:
        data = r.get(f"rec:product:{product_id}:n:{top_n}")
        return json.loads(data) if data else None
    except Exception:
        return None


def set_popular(k, recommendations, ttl=1800):
    try:
        r.setex(f"rec:popular:k:{k}", ttl, json.dumps(recommendations))
    except Exception:
        pass


def get_popular(k):
    try:
        data = r.get(f"rec:popular:k:{k}")
        return json.loads(data) if data else None
    except Exception:
        return None


def invalidate_all():
    try:
        keys = list(r.scan_iter("rec:*"))
        if keys:
            r.delete(*keys)
    except Exception:
        pass
