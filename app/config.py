import os
from datetime import timedelta
from dotenv import load_dotenv

load_dotenv()


def _parse_int(value, default):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "tokopintar-dev-secret-change-in-prod")
    JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "tokopintar-dev-jwt-secret-change-in-prod")
    JWT_ACCESS_TOKEN_EXPIRES = timedelta(
        seconds=_parse_int(os.getenv("JWT_ACCESS_TOKEN_EXPIRES"), 86400)
    )

    SQLALCHEMY_DATABASE_URI = os.getenv(
        "DATABASE_URL",
        "postgresql+psycopg://user123:password123@localhost:5433/db_tokoonline",
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    AI_SERVICE_URL = os.getenv("AI_SERVICE_URL", "http://localhost:5001").rstrip("/")
    MAX_CONTENT_LENGTH = 50 * 1024 * 1024

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    JSON_SORT_KEYS = False
