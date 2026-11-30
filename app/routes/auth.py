import os
import re
import secrets
import smtplib
from datetime import datetime, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from urllib.parse import urlencode, urlparse

import bcrypt
import requests
from dotenv import load_dotenv
from flask import Blueprint, current_app, jsonify, redirect, render_template, request, session, url_for
from flask_jwt_extended import create_access_token, get_jwt_identity, jwt_required
from sqlalchemy.exc import SQLAlchemyError

from app import db
from app.models import User

load_dotenv()

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")
EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ==========================================
# HELPER KREDENSIAL OAUTH & SMTP EMAIL
# ==========================================
def get_fb_credentials():
    client_id = (
        os.getenv("FACEBOOK_CLIENT_ID")
        or os.getenv("FACEBOOK_APP_ID")
        or os.getenv("FB_APP_ID")
        or os.getenv("FB_CLIENT_ID")
        or current_app.config.get("FACEBOOK_CLIENT_ID")
        or current_app.config.get("FB_APP_ID")
    )
    client_secret = (
        os.getenv("FACEBOOK_CLIENT_SECRET")
        or os.getenv("FACEBOOK_APP_SECRET")
        or os.getenv("FB_APP_SECRET")
        or os.getenv("FB_CLIENT_SECRET")
        or current_app.config.get("FACEBOOK_CLIENT_SECRET")
        or current_app.config.get("FB_APP_SECRET")
    )
    return (
        client_id.strip() if isinstance(client_id, str) else client_id,
        client_secret.strip() if isinstance(client_secret, str) else client_secret,
    )


def get_fb_redirect_uri():
    env_uri = os.getenv("FACEBOOK_REDIRECT_URI") or os.getenv("FB_REDIRECT_URI")
    return env_uri.strip() if env_uri else url_for("auth.facebook_callback", _external=True)


def get_google_credentials():
    client_id = (
        os.getenv("GOOGLE_CLIENT_ID")
        or os.getenv("GOOGLE_OAUTH_CLIENT_ID")
        or current_app.config.get("GOOGLE_CLIENT_ID")
    )
    client_secret = (
        os.getenv("GOOGLE_CLIENT_SECRET")
        or os.getenv("GOOGLE_OAUTH_CLIENT_SECRET")
        or current_app.config.get("GOOGLE_CLIENT_SECRET")
    )
    return client_id, client_secret


def get_google_redirect_uri():
    env_uri = os.getenv("GOOGLE_REDIRECT_URI")
    return env_uri.strip() if env_uri else url_for("auth.google_callback", _external=True)


def send_otp_email(recipient_email, recipient_name, otp_code):
    """Mengirim kode verifikasi 6 digit ke email pendaftar via SMTP."""
    mail_server = os.getenv("MAIL_SERVER", "smtp.gmail.com")
    mail_port = int(os.getenv("MAIL_PORT", 587))
    mail_user = os.getenv("MAIL_USERNAME") or os.getenv("SMTP_EMAIL")
    mail_pass = os.getenv("MAIL_PASSWORD") or os.getenv("SMTP_PASSWORD")

    if current_app.debug or current_app.testing:
        current_app.logger.info(f"[OTP REGISTER] Email: {recipient_email}")

    if not mail_user or not mail_pass:
        return False

    msg = MIMEMultipart("alternative")
    msg["Subject"] = f"Kode Verifikasi TokoPintar: {otp_code}"
    msg["From"] = f"TokoPintar <{mail_user}>"
    msg["To"] = recipient_email

    html_body = f"""
    <div style="font-family: Arial, sans-serif; max-width: 480px; margin: auto; border: 1px solid #e2e8f0; border-radius: 8px; padding: 24px;">
        <h2 style="color: #00B14F; margin-top: 0;">Verifikasi Akun TokoPintar</h2>
        <p>Halo <strong>{recipient_name}</strong>,</p>
        <p>Gunakan kode verifikasi berikut untuk menyelesaikan pendaftaran akun Anda (berlaku selama 5 menit):</p>
        <div style="background: #f0fdf4; border: 1px dashed #00B14F; padding: 14px; text-align: center; font-size: 28px; font-weight: bold; letter-spacing: 6px; color: #007A35; margin: 20px 0;">
            {otp_code}
        </div>
        <p style="font-size: 12px; color: #6D7588;">Jangan bagikan kode ini kepada siapa pun.</p>
    </div>
    """
    msg.attach(MIMEText(html_body, "html"))

    try:
        with smtplib.SMTP(mail_server, mail_port, timeout=15) as server:
            server.starttls()
            server.login(mail_user, mail_pass)
            server.sendmail(mail_user, recipient_email, msg.as_string())
        return True
    except Exception as exc:
        current_app.logger.warning(f"Gagal mengirim email OTP: {exc}")
        return False


def create_user_session_redirect(user, fallback_name, requested_role=None):
    """Set server session securely without exposing JWT in URL query parameters."""
    display_name = user.name or fallback_name
    db_role = (user.role or "pembeli").lower()
    req_role = (requested_role or db_role).lower()

    if req_role in ("pedagang", "admin") and db_role not in ("pedagang", "admin"):
        return redirect(url_for("auth.login_view", error="not_a_seller"))

    active_role = db_role if req_role in ("pedagang", "admin") else "pembeli"

    session.clear()
    session["user_id"] = user.id
    session["user_name"] = display_name
    session["role"] = db_role
    session["active_role"] = active_role
    session["oauth_exchange_ready"] = True

    if active_role in ("admin", "pedagang"):
        return redirect("/api/admin/dashboard?oauth=success")
    return redirect("/api/products/view?oauth=success")


def _redirect_if_loopback_mismatch(redirect_uri: str):
    """Align request host with OAuth redirect_uri host before setting session cookies."""
    parsed = urlparse(redirect_uri)
    if parsed.netloc and parsed.netloc.lower() != request.host.lower():
        qs = f"?{request.query_string.decode('utf-8')}" if request.query_string else ""
        return redirect(f"{parsed.scheme}://{parsed.netloc}{request.path}{qs}")
    return None


def _consume_oauth_state(provider: str):
    state_key = f"oauth_{provider}_state"
    expected_state = session.get(state_key)
    returned_state = request.args.get("state")

    if not expected_state:
        reason = "session_state_missing"
    elif not returned_state:
        reason = "callback_state_missing"
    elif not secrets.compare_digest(expected_state, returned_state):
        reason = "state_mismatch"
    else:
        session.pop(state_key, None)
        return True

    current_app.logger.warning("%s OAuth state validation failed (%s)", provider.capitalize(), reason)
    return False


def _wants_json():
    return request.is_json or (
        request.accept_mimetypes.best == "application/json"
        and not request.form
    )


# ==========================================
# VIEW ROUTES
# ==========================================
@auth_bp.route("/view/login")
def login_view():
    return render_template("login.html")


@auth_bp.route("/view/register")
def register_view():
    return render_template("register.html")


@auth_bp.route("/view/verify-otp")
def verify_otp_view():
    pending = session.get("pending_register")
    if not pending:
        return redirect(url_for("auth.register_view"))
    return render_template(
        "verify_otp.html",
        pending_email=pending["email"],
        error=request.args.get("error"),
        resent=request.args.get("resent"),
    )


# ==========================================
# MANUAL LOGIN, PROFILE ME, & SESSION TOKEN
# ==========================================
@auth_bp.route("/login", methods=["POST"])
def login():
    data = request.get_json(silent=True) or request.form or {}
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""
    requested_role = (data.get("role") or "").strip().lower()

    if not email or not password:
        if _wants_json():
            return jsonify({"error": "Email dan password wajib diisi"}), 400
        return redirect(url_for("auth.login_view", error="missing_credentials"))

    user = User.query.filter_by(email=email).first()
    if not user or not user.check_password(password):
        if _wants_json():
            return jsonify({"error": "Email atau password salah"}), 401
        return redirect(url_for("auth.login_view", error="invalid_credentials"))

    db_role = (user.role or "pembeli").lower()
    if requested_role in ("pedagang", "admin") and db_role not in ("pedagang", "admin"):
        if _wants_json():
            return jsonify({"error": "Akun ini bukan akun Pedagang. Silakan masuk melalui tab Pembeli."}), 403
        return redirect(url_for("auth.login_view", error="not_a_seller"))

    if requested_role in ("pedagang", "admin"):
        active_role = db_role
    elif requested_role == "pembeli":
        active_role = "pembeli"
    else:
        active_role = db_role

    access_token = create_access_token(identity=str(user.id))
    session["user_id"] = user.id
    session["user_name"] = user.name
    session["role"] = db_role
    session["active_role"] = active_role

    if _wants_json():
        user_payload = user.to_dict()
        user_payload["active_role"] = active_role
        return jsonify({
            "message": "Login berhasil",
            "access_token": access_token,
            "user": user_payload,
        }), 200

    return create_user_session_redirect(user, user.email, requested_role=active_role)


@auth_bp.route("/me", methods=["GET"])
@jwt_required()
def get_me():
    user_id = int(get_jwt_identity())
    user = User.query.get(user_id)
    if not user:
        return jsonify({"error": "Pengguna tidak ditemukan"}), 404
    return jsonify({"user": user.to_dict()}), 200


@auth_bp.route("/session-token", methods=["POST"])
def exchange_session_token():
    """Exchange a verified Flask session (from OAuth/OTP redirect) for a JWT."""
    user_id = session.get("user_id")
    if not user_id or not session.pop("oauth_exchange_ready", False):
        return jsonify({"error": "Tidak ada sesi login tertunda"}), 401

    user = User.query.get(int(user_id))
    if not user:
        session.clear()
        return jsonify({"error": "Pengguna tidak ditemukan"}), 404

    user_payload = user.to_dict()
    user_payload["active_role"] = session.get("active_role") or user.role or "pembeli"

    access_token = create_access_token(identity=str(user.id))
    return jsonify({
        "access_token": access_token,
        "user": user_payload,
    }), 200


@auth_bp.route("/register", methods=["POST"])
def register():
    data = request.get_json(silent=True) or request.form or {}
    username = (data.get("username") or data.get("name") or "").strip()
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""
    role = (data.get("role") or "pembeli").strip().lower()
    if role not in ("pembeli", "pedagang"):
        role = "pembeli"

    if not username or not email or not password:
        if _wants_json():
            return jsonify({"error": "Semua kolom wajib diisi"}), 400
        return redirect(url_for("auth.register_view", error="missing_fields"))

    if not EMAIL_REGEX.match(email):
        if _wants_json():
            return jsonify({"error": "Format email tidak valid"}), 400
        return redirect(url_for("auth.register_view", error="invalid_email"))

    if len(password) < 6:
        if _wants_json():
            return jsonify({"error": "Password minimal 6 karakter"}), 400
        return redirect(url_for("auth.register_view", error="weak_password"))

    if User.query.filter_by(email=email).first():
        if _wants_json():
            return jsonify({"error": "Email sudah terdaftar"}), 400
        return redirect(url_for("auth.register_view", error="email_exists"))

    otp_code = f"{secrets.randbelow(900000) + 100000}"
    expires_at = (datetime.utcnow() + timedelta(minutes=5)).isoformat()
    pw_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

    session["pending_register"] = {
        "username": username,
        "email": email,
        "password_hash": pw_hash,
        "role": role,
        "otp": otp_code,
        "attempts": 0,
        "expires_at": expires_at,
    }

    sent = send_otp_email(email, username, otp_code)

    if _wants_json():
        return jsonify({
            "message": "Kode OTP telah dikirim ke email Anda. Mengalihkan ke halaman verifikasi...",
            "requires_otp": True,
            "email_sent": sent,
            "redirect_url": "/api/auth/view/verify-otp",
        }), 200

    return redirect(url_for("auth.verify_otp_view"))


@auth_bp.route("/resend-otp", methods=["GET", "POST"])
def resend_otp():
    pending = session.get("pending_register")
    if not pending:
        if _wants_json():
            return jsonify({"error": "Sesi pendaftaran tidak ditemukan"}), 400
        return redirect(url_for("auth.register_view"))

    new_otp = f"{secrets.randbelow(900000) + 100000}"
    pending["otp"] = new_otp
    pending["attempts"] = 0
    pending["expires_at"] = (datetime.utcnow() + timedelta(minutes=5)).isoformat()
    session["pending_register"] = pending

    send_otp_email(pending["email"], pending["username"], new_otp)
    if _wants_json():
        return jsonify({"message": "Kode OTP baru telah dikirim"}), 200
    return redirect(url_for("auth.verify_otp_view", resent=1))


@auth_bp.route("/verify-otp", methods=["POST"])
def verify_otp():
    data = request.get_json(silent=True) or request.form or {}
    input_otp = (data.get("otp") or "").strip()
    pending = session.get("pending_register")

    if not pending:
        if _wants_json():
            return jsonify({"error": "Sesi pendaftaran tidak ditemukan"}), 400
        return redirect(url_for("auth.register_view"))

    if datetime.utcnow() > datetime.fromisoformat(pending["expires_at"]):
        if _wants_json():
            return jsonify({"error": "Kode OTP kedaluwarsa"}), 400
        return redirect(url_for("auth.verify_otp_view", error="expired"))

    if pending.get("attempts", 0) >= 5:
        if _wants_json():
            return jsonify({"error": "Terlalu banyak percobaan salah. Silakan kirim ulang OTP."}), 429
        return redirect(url_for("auth.verify_otp_view", error="too_many_attempts"))

    if not secrets.compare_digest(input_otp, pending["otp"]):
        pending["attempts"] = pending.get("attempts", 0) + 1
        session["pending_register"] = pending
        if _wants_json():
            return jsonify({"error": "Kode OTP salah"}), 400
        return redirect(url_for("auth.verify_otp_view", error="invalid_otp"))

    if User.query.filter_by(email=pending["email"]).first():
        session.pop("pending_register", None)
        if _wants_json():
            return jsonify({"error": "Email sudah terdaftar"}), 400
        return redirect(url_for("auth.login_view"))

    new_user = User(
        name=pending["username"],
        email=pending["email"],
        password_hash=pending["password_hash"],
        role=pending.get("role", "pembeli"),
        auth_provider="local",
        has_local_password=True,
    )

    db.session.add(new_user)
    db.session.commit()
    session.pop("pending_register", None)

    if _wants_json():
        access_token = create_access_token(identity=str(new_user.id))
        return jsonify({
            "message": "Akun berhasil diverifikasi dan dibuat!",
            "access_token": access_token,
            "user": new_user.to_dict(),
        }), 201

    return create_user_session_redirect(new_user, pending["username"], requested_role=new_user.role)


@auth_bp.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    if _wants_json():
        return jsonify({"message": "Logout berhasil"}), 200
    return redirect(url_for("auth.login_view"))


# ==========================================
# GOOGLE OAUTH ROUTES
# ==========================================
@auth_bp.route("/google/login")
def google_login():
    client_id, client_secret = get_google_credentials()
    redirect_uri = get_google_redirect_uri()

    if not client_id or not client_secret:
        return redirect(url_for("auth.login_view", error="google_config_missing"))

    host_fix = _redirect_if_loopback_mismatch(redirect_uri)
    if host_fix:
        return host_fix

    requested_role = request.args.get("role", "pembeli")
    session["oauth_google_role"] = requested_role if requested_role in ("pembeli", "pedagang") else "pembeli"
    state = secrets.token_urlsafe(24)
    session["oauth_google_state"] = state
    session.modified = True

    params = urlencode({
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "access_type": "offline",
        "prompt": "select_account",
        "state": state,
    })
    return redirect(f"https://accounts.google.com/o/oauth2/v2/auth?{params}")


@auth_bp.route("/google/callback")
def google_callback():
    if request.args.get("error"):
        return redirect(url_for("auth.login_view", error="google_auth_denied"))

    if not _consume_oauth_state("google"):
        return redirect(url_for("auth.login_view", error="oauth_state_invalid"))

    code = request.args.get("code")
    if not code:
        return redirect(url_for("auth.login_view", error="google_auth_denied"))

    client_id, client_secret = get_google_credentials()
    redirect_uri = get_google_redirect_uri()

    try:
        token_res = requests.post(
            "https://oauth2.googleapis.com/token",
            data={
                "code": code,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
            timeout=10,
        )
        token_data = token_res.json()
    except (requests.RequestException, ValueError):
        current_app.logger.exception("Google token request failed")
        return redirect(url_for("auth.login_view", error="google_token_failed"))

    if not isinstance(token_data, dict) or not token_data.get("access_token"):
        error_code = token_data.get("error", "invalid_response") if isinstance(token_data, dict) else "invalid_response"
        current_app.logger.warning(
            "Google token exchange rejected (status=%s, error=%s)",
            token_res.status_code,
            error_code,
        )
        return redirect(url_for("auth.login_view", error="google_token_failed"))

    try:
        profile_res = requests.get(
            "https://www.googleapis.com/oauth2/v3/userinfo",
            headers={"Authorization": f"Bearer {token_data['access_token']}"},
            timeout=10,
        )
        profile_res.raise_for_status()
        google_user = profile_res.json()
    except (requests.RequestException, ValueError):
        current_app.logger.exception("Google profile request failed")
        return redirect(url_for("auth.login_view", error="google_profile_failed"))

    if not isinstance(google_user, dict):
        current_app.logger.warning("Google profile response was not a JSON object")
        return redirect(url_for("auth.login_view", error="google_profile_failed"))

    email_value = google_user.get("email")
    google_email = email_value.strip().lower() if isinstance(email_value, str) else ""
    if not google_email:
        return redirect(url_for("auth.login_view", error="google_email_missing"))

    name_value = google_user.get("name")
    google_name = name_value if isinstance(name_value, str) and name_value else google_email.split("@")[0]
    default_role = session.pop("oauth_google_role", "pembeli")

    try:
        user = User.query.filter_by(email=google_email).first()
    except SQLAlchemyError:
        current_app.logger.exception("Google user lookup failed")
        return redirect(url_for("auth.login_view", error="google_user_lookup_failed"))

    if not user:
        user = User(
            name=google_name,
            email=google_email,
            role=default_role,
            avatar_url=google_user.get("picture"),
            auth_provider="google",
            has_local_password=False,
        )
        user.password_hash = bcrypt.hashpw(
            secrets.token_bytes(32), bcrypt.gensalt()
        ).decode("utf-8")

        try:
            db.session.add(user)
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            current_app.logger.exception("Google user save failed")
            return redirect(url_for("auth.login_view", error="db_save_failed"))

    return create_user_session_redirect(user, google_name, requested_role=default_role)


# ==========================================
# FACEBOOK OAUTH ROUTES
# ==========================================
@auth_bp.route("/facebook/login")
def facebook_login():
    client_id, client_secret = get_fb_credentials()
    redirect_uri = get_fb_redirect_uri()

    if not client_id or not client_secret:
        return redirect(url_for("auth.login_view", error="facebook_config_missing"))

    host_fix = _redirect_if_loopback_mismatch(redirect_uri)
    if host_fix:
        return host_fix

    requested_role = request.args.get("role", "pembeli")
    session["oauth_facebook_role"] = requested_role if requested_role in ("pembeli", "pedagang") else "pembeli"
    state = secrets.token_urlsafe(24)
    session["oauth_facebook_state"] = state
    session.modified = True

    params = urlencode({
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": "email,public_profile",
        "state": state,
    })
    return redirect(f"https://www.facebook.com/v19.0/dialog/oauth?{params}")


@auth_bp.route("/facebook/callback")
def facebook_callback():
    if request.args.get("error"):
        return redirect(url_for("auth.login_view", error="facebook_auth_denied"))

    if not _consume_oauth_state("facebook"):
        return redirect(url_for("auth.login_view", error="oauth_state_invalid"))

    code = request.args.get("code")
    if not code:
        return redirect(url_for("auth.login_view", error="facebook_auth_denied"))

    client_id, client_secret = get_fb_credentials()
    redirect_uri = get_fb_redirect_uri()

    try:
        token_res = requests.get(
            "https://graph.facebook.com/v19.0/oauth/access_token",
            params={
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
                "code": code,
            },
            timeout=10,
        )
        token_data = token_res.json()
    except Exception as exc:
        print(f"❌ FACEBOOK TOKEN REQUEST EXCEPTION: {exc}")
        return redirect(url_for("auth.login_view", error="facebook_token_failed"))

    if "access_token" not in token_data:
        fb_err = token_data.get("error") if isinstance(token_data, dict) else token_data
        fb_msg = str(fb_err.get("message", "") if isinstance(fb_err, dict) else fb_err)
        print(f"❌ FACEBOOK TOKEN FAILED (redirect_uri={redirect_uri}): {fb_err}")
        err_code = "facebook_token_failed"
        if "client secret" in fb_msg.lower():
            err_code = "facebook_invalid_secret"
        elif "redirect_uri" in fb_msg.lower():
            err_code = "facebook_redirect_mismatch"
        return redirect(url_for("auth.login_view", error=err_code))

    try:
        profile_res = requests.get(
            "https://graph.facebook.com/v19.0/me",
            params={
                "fields": "id,name,email",
                "access_token": token_data["access_token"],
            },
            timeout=10,
        )
        fb_user = profile_res.json()
    except Exception:
        return redirect(url_for("auth.login_view", error="facebook_profile_failed"))

    fb_id = fb_user.get("id")
    if not fb_id:
        return redirect(url_for("auth.login_view", error="facebook_profile_failed"))

    fb_name = fb_user.get("name") or f"User_{str(fb_id)[:6]}"
    fb_email = (fb_user.get("email") or f"fb_{fb_id}@facebook.local").strip().lower()
    default_role = session.pop("oauth_facebook_role", "pembeli")

    user = User.query.filter_by(email=fb_email).first()
    if not user:
        user = User(
            name=fb_name,
            email=fb_email,
            role=default_role,
            auth_provider="facebook",
            has_local_password=False,
        )
        user.password_hash = bcrypt.hashpw(
            secrets.token_bytes(32), bcrypt.gensalt()
        ).decode("utf-8")

        try:
            db.session.add(user)
            db.session.commit()
        except Exception:
            db.session.rollback()
            return redirect(url_for("auth.login_view", error="db_save_failed"))

    return create_user_session_redirect(user, fb_name, requested_role=default_role)