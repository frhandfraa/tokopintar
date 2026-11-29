import os
import tempfile
import unittest

from app import create_app, db
from app.models import Interaction, Product, PromoCode, User


class TokoPintarApiTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test_tokopintar.db")
        self.app = create_app({
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{self.db_path}",
            "SECRET_KEY": "test-secret-key-at-least-32-bytes-long",
            "JWT_SECRET_KEY": "test-jwt-secret-key-at-least-32-bytes-long",
        })
        self.client = self.app.test_client()

        with self.app.app_context():
            self.admin = User(name="Admin", email="admin@test.com", role="admin")
            self.admin.set_password("admin123")

            self.seller1 = User(name="Toko Satu", email="seller1@test.com", role="pedagang")
            self.seller1.set_password("seller123")

            self.seller2 = User(name="Toko Dua", email="seller2@test.com", role="pedagang")
            self.seller2.set_password("seller123")

            self.buyer = User(name="Pembeli Budi", email="buyer@test.com", role="pembeli")
            self.buyer.set_password("buyer123")

            db.session.add_all([self.admin, self.seller1, self.seller2, self.buyer])
            db.session.flush()

            self.p1 = Product(
                id=1001,
                seller_id=self.seller1.id,
                name="Sepatu Running Pro",
                category="Fashion",
                price=200000,
                stock=10,
                description="Sepatu lari ringan",
                rating=4.5,
            )
            self.p2 = Product(
                id=1002,
                seller_id=self.seller2.id,
                name="Headset Gaming",
                category="Elektronik",
                price=150000,
                stock=5,
                description="Audio jernih",
                rating=4.8,
            )
            db.session.add_all([self.p1, self.p2])
            db.session.commit()

            self.seller1_id = self.seller1.id
            self.buyer_id = self.buyer.id

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.engine.dispose()
        self.tmpdir.cleanup()

    def _login(self, email, password):
        res = self.client.post("/api/auth/login", json={"email": email, "password": password})
        self.assertEqual(res.status_code, 200, res.get_json())
        return res.get_json()["access_token"]

    def _auth_headers(self, token):
        return {"Authorization": f"Bearer {token}"}

    # 1. AUTH & OTP TESTS
    def test_register_otp_login_and_me(self):
        res = self.client.post("/api/auth/register", json={
            "name": "Siti",
            "email": "siti@test.com",
            "password": "password123",
            "role": "pembeli",
        })
        self.assertEqual(res.status_code, 200)

        with self.client.session_transaction() as sess:
            otp = sess["pending_register"]["otp"]

        bad_res = self.client.post("/api/auth/verify-otp", json={"otp": "000000"})
        self.assertEqual(bad_res.status_code, 400)

        ok_res = self.client.post("/api/auth/verify-otp", json={"otp": otp})
        self.assertEqual(ok_res.status_code, 201)
        token = ok_res.get_json()["access_token"]

        me_res = self.client.get("/api/auth/me", headers=self._auth_headers(token))
        self.assertEqual(me_res.status_code, 200)
        self.assertEqual(me_res.get_json()["user"]["email"], "siti@test.com")

        # Verify bcrypt login works seamlessly
        token2 = self._login("siti@test.com", "password123")
        self.assertTrue(bool(token2))

    # 2. PROFILE, ADDRESS & PASSWORD SECURITY TESTS
    def test_profile_and_password_security(self):
        token = self._login("buyer@test.com", "buyer123")
        headers = self._auth_headers(token)

        # Empty old_password MUST be rejected for local password users
        res_bypass = self.client.post("/api/profile/password", headers=headers, json={
            "old_password": "",
            "new_password": "newpass123",
            "confirm_password": "newpass123",
        })
        self.assertEqual(res_bypass.status_code, 400)

        # Valid password change succeeds
        res_ok = self.client.post("/api/profile/password", headers=headers, json={
            "old_password": "buyer123",
            "new_password": "newpass123",
            "confirm_password": "newpass123",
        })
        self.assertEqual(res_ok.status_code, 200)
        self._login("buyer@test.com", "newpass123")

        # Address CRUD
        add_res = self.client.post("/api/profile/addresses", headers=headers, json={
            "label": "Rumah",
            "recipient": "Budi",
            "phone": "08123456789",
            "full_address": "Jl. Merdeka No. 1, Padang",
            "lat": -0.94,
            "lng": 100.35,
        })
        self.assertEqual(add_res.status_code, 201)
        addr_id = add_res.get_json()["addresses"][0]["id"]

        prof_res = self.client.get("/api/profile", headers=headers)
        self.assertEqual(len(prof_res.get_json()["data"]["addresses"]), 1)

        del_res = self.client.delete(f"/api/profile/addresses/{addr_id}", headers=headers)
        self.assertEqual(del_res.status_code, 200)
        self.assertEqual(len(del_res.get_json()["addresses"]), 0)

    # 3. PRODUCTS, CART, PROMO, CHECKOUT, CANCEL & VERIFIED REVIEW
    def test_cart_checkout_promo_cancel_and_review_flow(self):
        token = self._login("buyer@test.com", "buyer123")
        headers = self._auth_headers(token)

        # Product filtering & seller_name
        prod_res = self.client.get("/api/products?min_price=160000&sort=price_desc")
        self.assertEqual(prod_res.status_code, 200)
        items = prod_res.get_json()["data"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["seller_name"], "Toko Satu")

        # Guest view tracking should not crash without user_id=1
        view_res = self.client.post("/api/products/1001/view")
        self.assertEqual(view_res.status_code, 200)

        # Review before purchase must be blocked (403)
        unbought_rev = self.client.post("/api/orders/review", headers=headers, json={
            "product_id": "1001",
            "rating": 5,
            "comment": "Belum beli",
        })
        self.assertEqual(unbought_rev.status_code, 403)

        # Sync cart & checkout with tampered discount -> server calculates real promo
        self.client.post("/api/cart", headers=headers, json={"product_id": "1001", "qty": 2})
        checkout_res = self.client.post("/api/orders/checkout", headers=headers, json={
            "items": [{"product_id": "1001", "qty": 2}],
            "courier": "reguler",
            "promo_code": "TOKOPINTAR10",
            "discount": 999999999,  # Tampered client discount ignored
            "shipping_address": "Jl. Sudirman",
            "payment_method": "QRIS",
        })
        self.assertEqual(checkout_res.status_code, 201)
        co_data = checkout_res.get_json()
        # 2 * 200,000 = 400,000; 10% = 40,000; + 12,000 shipping = 372,000
        self.assertEqual(co_data["discount"], 40000.0)
        self.assertEqual(co_data["total"], 372000.0)

        # Verify stock deducted to 8
        p1_data = self.client.get("/api/products/1001").get_json()
        self.assertEqual(p1_data["stock"], 8)

        # Cancel order restores stock to 10
        order_id = co_data["order_id"]
        cancel_res = self.client.post(f"/api/orders/{order_id}/cancel", headers=headers)
        self.assertEqual(cancel_res.status_code, 200)
        p1_after_cancel = self.client.get("/api/products/1001").get_json()
        self.assertEqual(p1_after_cancel["stock"], 10)

        # Buy again, complete order, and submit review
        co2 = self.client.post("/api/orders/checkout", headers=headers, json={
            "items": [{"product_id": "1001", "qty": 1}],
            "courier": "pickup",
        }).get_json()
        self.client.post(f"/api/orders/{co2['order_id']}/complete", headers=headers)

        rev_res = self.client.post("/api/orders/review", headers=headers, json={
            "product_id": "1001",
            "rating": 5,
            "comment": "Sangat bagus!",
        })
        self.assertEqual(rev_res.status_code, 201)

        revs = self.client.get("/api/orders/reviews/1001").get_json()["data"]
        self.assertEqual(len(revs), 1)
        self.assertTrue(revs[0]["is_verified_purchase"])

    # 4. MULTI-VENDOR ISOLATION & DASHBOARD CTR TESTS
    def test_multivendor_isolation_and_real_ctr(self):
        buyer_tok = self._login("buyer@test.com", "buyer123")
        seller1_tok = self._login("seller1@test.com", "seller123")
        admin_tok = self._login("admin@test.com", "admin123")

        # Buyer cannot access admin stats
        self.assertEqual(
            self.client.get("/api/admin/stats", headers=self._auth_headers(buyer_tok)).status_code,
            403,
        )

        # Seller 1 only sees their own product (1001), not Seller 2's (1002)
        s1_prods = self.client.get("/api/admin/products", headers=self._auth_headers(seller1_tok)).get_json()["data"]
        self.assertEqual(len(s1_prods), 1)
        self.assertEqual(s1_prods[0]["id"], "1001")

        # Seller 1 CANNOT edit or delete Seller 2's product (1002) -> 403
        self.assertEqual(
            self.client.put(
                "/api/admin/products/1002",
                headers=self._auth_headers(seller1_tok),
                json={"price": 1},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.delete("/api/admin/products/1002", headers=self._auth_headers(seller1_tok)).status_code,
            403,
        )

        # Record 2 views and 1 click on product 1001 -> CTR = 50.0%
        self.client.post("/api/interactions", json={"product_id": "1001", "type": "view"})
        self.client.post("/api/interactions", json={"product_id": "1001", "type": "view"})
        self.client.post("/api/interactions", json={"product_id": "1001", "type": "click"})

        ctr_res = self.client.get("/api/dashboard/ctr", headers=self._auth_headers(seller1_tok))
        self.assertEqual(ctr_res.status_code, 200)
        self.assertEqual(ctr_res.get_json()["data"]["ctr_percentage"], 50.0)

        # Admin can create promo
        promo_res = self.client.post("/api/admin/promos", headers=self._auth_headers(admin_tok), json={
            "code": "BARU15",
            "discount_type": "percent",
            "value": 15,
            "min_purchase": 10000,
        })
        self.assertEqual(promo_res.status_code, 201)

    def test_static_data_blocked(self):
        res = self.client.get("/static/data/user_profiles.json")
        self.assertEqual(res.status_code, 403)

    def test_html_views_render(self):
        routes = [
            "/",
            "/api/auth/view/login",
            "/api/auth/view/register",
            "/api/products/view",
            "/api/products/view/1001",
            "/api/products/cart",
            "/api/products/wishlist",
            "/api/products/about",
            "/api/orders/view",
            "/api/profile/view",
            "/api/admin/dashboard",
        ]
        for route in routes:
            res = self.client.get(route)
            self.assertEqual(res.status_code, 200, f"Route {route} returned {res.status_code}")

        res_404 = self.client.get("/halaman-tidak-ada")
        self.assertEqual(res_404.status_code, 404)


if __name__ == "__main__":
    unittest.main()
