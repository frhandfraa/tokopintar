# TokoPintar 🛍️🤖
**Sistem E-Commerce Multi-Vendor dengan Rekomendasi Produk Berbasis AI (Content-Based Filtering) untuk UMKM**

![GitHub Actions](https://img.shields.io/badge/CI-Pytest-brightgreen)
![Python](https://img.shields.io/badge/Python-3.11+-blue)
![Flask](https://img.shields.io/badge/Flask-3.0-green)
![Docker](https://img.shields.io/badge/Docker-Enabled-blue)

TokoPintar adalah platform e-commerce modern yang dilengkapi microservice AI untuk memberikan rekomendasi produk relevan dan personalisasi kepada pembeli, serta portal manajemen toko bagi pedagang/UMKM.

## ✨ Fitur Utama
- **Autentikasi JWT, OTP Email & OAuth (Google/Facebook):** Registrasi verifikasi OTP, login aman dengan `bcrypt`, pertukaran sesi OAuth aman (tanpa token di URL), dan pembatasan akses berbasis role (`admin`, `pedagang`, `pembeli`).
- **Katalog Produk & Pencarian Pintar:** Paginasi, filter kategori dinamis, filter rentang harga, sorting, dan autocomplete pencarian.
- **Keranjang, Wishlist & Promo Server-Side:** Sinkronisasi keranjang & wishlist ke PostgreSQL saat login, kalkulasi ongkir & kode promo (`TOKOPINTAR10`, `GRATISONGKIR`, `HEMAT20K`) yang divalidasi di server, serta integrasi titik GPS Google Maps.
- **Tracking Interaksi & Ulasan Terverifikasi:** Mencatat interaksi `view`, `click`, dan `purchase` secara real-time, serta ulasan foto/video khusus pembeli yang telah menyelesaikan pesanan.
- **AI Recommendation Engine:** Rekomendasi produk mirip (`TF-IDF` + `Cosine Similarity`), produk populer, pencarian semantik, dan rekomendasi personal berbasis riwayat interaksi pengguna dengan **Redis Caching** (graceful fallback).
- **Portal Pedagang & Admin Multi-Vendor:** Isolasi data per penjual (`pedagang`), statistik real-time termasuk CTR aktual dari interaksi, manajemen pesanan & pembatalan otomatis mengembalikan stok, manajemen kode promo, serta tombol **Latih Ulang AI**.

## 🛠️ Tech Stack
- **Backend (App Server):** Python, Flask, Flask-SQLAlchemy, Flask-JWT-Extended
- **AI Service:** Python, Flask, Scikit-learn, Pandas, NumPy
- **Database:** PostgreSQL 16
- **Cache:** Redis 7
- **Infrastruktur:** Docker, Docker Compose, Gunicorn

---

## 🚀 Panduan Menjalankan Proyek

### 1. Setup Virtual Environment & Dependencies
```bash
python -m venv venv
# Windows: venv\Scripts\activate
# Mac/Linux: source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

### 2. Konfigurasi `.env`
Salin `.env.example` menjadi `.env`, lalu sesuaikan nilai kredensial database, secret key, OAuth, dan SMTP:
```bash
cp .env.example .env
```

### 3. Jalankan Infrastruktur dengan Docker Compose
Menjalankan PostgreSQL & Redis saja (untuk pengembangan lokal):
```bash
docker compose up -d db redis
```
Atau menjalankan seluruh stack (`db`, `redis`, `ai_service`, `web`):
```bash
docker compose up -d --build
```

### 4. Seeding Data & Melatih Model AI
```bash
python -m scripts.seed_db
python -m scripts.create_admin
python -m scripts.create_pedagang
python -m scripts.train_model
```

### 5. Jalankan Server Secara Lokal
**Terminal 1 (App Server):**
```bash
python run.py
```
*(http://localhost:5000)*

**Terminal 2 (AI Microservice):**
```bash
python -m ai_service.app
```
*(http://localhost:5001)*

### 6. Menjalankan Pengujian Otomatis
```bash
python -m unittest discover -s tests -v
# atau jika pytest terpasang:
pytest tests/ -v -rs
```

---

## 🔌 Ringkasan API Endpoints

### Authentication & Profile
- `POST /api/auth/register` & `POST /api/auth/verify-otp`
- `POST /api/auth/login`, `GET /api/auth/me`, `POST /api/auth/session-token`
- `GET/PUT /api/profile`, `POST /api/profile/avatar`, `POST /api/profile/password`
- `POST/PUT/DELETE /api/profile/addresses`

### Products, Cart, Wishlist & Interactions
- `GET /api/products` (pagination, `search`, `category`, `sort`, `min_price`, `max_price`, `in_stock`)
- `GET /api/products/<id>`, `GET /api/products/<id>/similar`
- `GET /api/products/recommendations/popular`, `GET /api/products/recommendations/for-me`
- `GET/POST/PUT/DELETE /api/cart`, `POST /api/cart/sync`
- `GET /api/wishlist`, `POST /api/wishlist/toggle`, `POST /api/wishlist/sync`
- `POST /api/interactions` (`view`, `click`, `purchase`)

### Orders, Promos & Reviews
- `GET /api/orders`, `POST /api/orders/checkout`, `POST /api/orders/<id>/complete`, `POST /api/orders/<id>/cancel`
- `GET /api/orders/promos`, `POST /api/orders/validate-promo`
- `POST /api/orders/review`, `GET /api/orders/reviews/<product_id>`

### Admin, Seller & Dashboard
- `GET /api/admin/stats`, `GET/POST/PUT/DELETE /api/admin/products`, `GET/PUT /api/admin/orders`
- `GET/POST /api/admin/promos`, `POST /api/admin/promos/<id>/toggle`, `POST /api/admin/ai/retrain`
- `GET /api/dashboard/popular`, `GET /api/dashboard/ctr`, `GET /api/dashboard/summary`
