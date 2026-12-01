import hashlib
import os
import time
import uuid
import requests
from flask import current_app
from werkzeug.utils import secure_filename

ALLOWED_IMAGE_EXT = {"png", "jpg", "jpeg", "webp", "gif"}
ALLOWED_MEDIA_EXT = {"png", "jpg", "jpeg", "webp", "gif", "mp4", "webm", "mov", "ogg"}
VIDEO_EXT = {"mp4", "webm", "mov", "ogg"}


def is_allowed_file(filename: str, allow_video: bool = False) -> bool:
    if not filename or "." not in filename:
        return False
    ext = filename.rsplit(".", 1)[1].lower()
    return ext in (ALLOWED_MEDIA_EXT if allow_video else ALLOWED_IMAGE_EXT)


def upload_media_file(file_storage, folder: str = "tokopintar", allow_video: bool = False) -> dict:
    """
    Mengunggah file ke Cloudinary jika kredensial tersedia (wajib untuk Vercel serverless).
    Jika tidak ada kredensial Cloudinary, otomatis menyimpan ke static/uploads secara lokal.
    Mengembalikan dict: {"url": str, "type": "image" | "video"}.
    """
    if not file_storage or not file_storage.filename:
        raise ValueError("File tidak ditemukan.")

    if not is_allowed_file(file_storage.filename, allow_video=allow_video):
        raise ValueError("Format file tidak didukung.")

    ext = secure_filename(file_storage.filename).rsplit(".", 1)[1].lower()
    media_type = "video" if ext in VIDEO_EXT else "image"

    cloud_name = os.getenv("CLOUDINARY_CLOUD_NAME", "").strip()
    api_key = os.getenv("CLOUDINARY_API_KEY", "").strip()
    api_secret = os.getenv("CLOUDINARY_API_SECRET", "").strip()

    if cloud_name and api_key and api_secret:
        timestamp = int(time.time())
        params_to_sign = f"folder={folder}&timestamp={timestamp}{api_secret}"
        signature = hashlib.sha1(params_to_sign.encode("utf-8")).hexdigest()
        upload_url = f"https://api.cloudinary.com/v1_1/{cloud_name}/{media_type}/upload"

        file_storage.stream.seek(0)
        res = requests.post(
            upload_url,
            data={
                "api_key": api_key,
                "timestamp": timestamp,
                "folder": folder,
                "signature": signature,
            },
            files={
                "file": (
                    secure_filename(file_storage.filename),
                    file_storage.stream,
                    file_storage.mimetype,
                )
            },
            timeout=30,
        )
        data = res.json()
        if res.status_code != 200 or "secure_url" not in data:
            err_msg = data.get("error", {}).get("message", "Gagal mengunggah ke Cloudinary")
            raise RuntimeError(err_msg)
        return {"url": data["secure_url"], "type": media_type}

    fname = f"{folder}_{uuid.uuid4().hex[:12]}.{ext}"
    upload_dir = os.path.join(current_app.root_path, "static", "uploads", folder)
    os.makedirs(upload_dir, exist_ok=True)
    file_storage.stream.seek(0)
    file_storage.save(os.path.join(upload_dir, fname))
    return {"url": f"/static/uploads/{folder}/{fname}", "type": media_type}