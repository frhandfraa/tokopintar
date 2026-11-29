import os
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

from ai_service.app import create_ai_app
from ai_service.recommender import ContentBasedRecommender


class RecommenderUnitTests(unittest.TestCase):
    def setUp(self):
        self.df = pd.DataFrame([
            {
                "id": 101,
                "name": "Sepatu Lari Pria Hitam",
                "category": "Fashion|Sepatu",
                "description": "Sepatu olahraga ringan nyaman untuk jogging",
                "rating": 4.9,
                "popularity_score": 15.0,
            },
            {
                "id": 102,
                "name": "Sepatu Olahraga Jogging Biru",
                "category": "Fashion|Sepatu",
                "description": "Sepatu lari empuk anti slip",
                "rating": 4.7,
                "popularity_score": 12.0,
            },
            {
                "id": 103,
                "name": "Kemeja Batik Lengan Panjang",
                "category": "Fashion|Kemeja",
                "description": "Kemeja katun formal kerja",
                "rating": 4.5,
                "popularity_score": 8.0,
            },
            {
                "id": 104,
                "name": "Mouse Wireless Gaming RGB",
                "category": "Elektronik|Komputer",
                "description": "Mouse tanpa kabel baterai tahan lama",
                "rating": 4.8,
                "popularity_score": 20.0,
            },
        ])
        self.rec = ContentBasedRecommender()
        self.rec.fit(self.df)

    def test_similar_products_relevance(self):
        recs = self.rec.recommend(101, top_n=2)
        self.assertEqual(len(recs), 2)
        self.assertEqual(recs[0]["product_id"], 102)
        self.assertGreater(recs[0]["score"], recs[1]["score"])

    def test_recommend_for_user(self):
        recs = self.rec.recommend_for_user(product_ids=[101], exclude_ids=[101], top_n=2)
        rec_ids = [r["product_id"] for r in recs]
        self.assertNotIn(101, rec_ids)
        self.assertEqual(rec_ids[0], 102)

    def test_semantic_search(self):
        recs = self.rec.search("mouse gaming", top_n=2)
        self.assertGreaterEqual(len(recs), 1)
        self.assertEqual(recs[0]["product_id"], 104)

    def test_popular_ordering(self):
        recs = self.rec.recommend_popular(top_n=3)
        self.assertEqual(recs[0]["product_id"], 104)

    def test_save_and_load_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            model_file = os.path.join(tmpdir, "models", "model.pkl")
            self.rec.save(model_file)
            self.assertTrue(os.path.exists(model_file))

            loaded = ContentBasedRecommender()
            loaded.load(model_file)
            self.assertEqual(loaded.product_ids, [101, 102, 103, 104])
            self.assertEqual(loaded.recommend(101, top_n=1)[0]["product_id"], 102)

    def test_empty_catalog_safe(self):
        empty_rec = ContentBasedRecommender()
        empty_rec.fit(pd.DataFrame())
        self.assertEqual(empty_rec.recommend(1, top_n=5), [])
        self.assertEqual(empty_rec.recommend_popular(top_n=5), [])


class AIServiceEndpointTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        model_path = os.path.join(self.tmpdir.name, "model.pkl")
        df = pd.DataFrame([
            {"id": 1, "name": "Tas Ransel Laptop", "category": "Tas", "description": "Anti air", "rating": 4.8},
            {"id": 2, "name": "Tas Slempang Laptop", "category": "Tas", "description": "Ringan", "rating": 4.6},
            {"id": 3, "name": "Blender Jus Buah", "category": "Elektronik", "description": "Dapur", "rating": 4.9},
        ])
        rec = ContentBasedRecommender()
        rec.fit(df)
        rec.save(model_path)

        self.ai_app = create_ai_app(model_path=model_path)
        self.client = self.ai_app.test_client()

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_health_endpoint(self):
        res = self.client.get("/health")
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["products"], 3)
        self.assertTrue(data["model_loaded"])

    @patch("ai_service.cache.get_similar", return_value=None)
    @patch("ai_service.cache.set_similar")
    def test_similar_and_content_endpoints(self, _mock_set, _mock_get):
        res = self.client.get("/recommend/similar/1?top_n=2")
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertEqual(body["data"][0]["product_id"], 2)
        self.assertIn("recommendations", body)

        res_alias = self.client.get("/recommend/content/1?k=2")
        self.assertEqual(res_alias.status_code, 200)

        res_404 = self.client.get("/recommend/similar/99999")
        self.assertEqual(res_404.status_code, 404)

    @patch("ai_service.cache.get_popular", return_value=None)
    @patch("ai_service.cache.set_popular")
    def test_popular_for_user_and_search(self, _mock_set, _mock_get):
        res_pop = self.client.get("/recommend/popular?k=2")
        self.assertEqual(res_pop.status_code, 200)
        self.assertLessEqual(len(res_pop.get_json()["recommendations"]), 2)

        res_user = self.client.post("/recommend/for-user", json={"product_ids": [1], "exclude_ids": [1], "top_n": 2})
        self.assertEqual(res_user.status_code, 200)
        self.assertEqual(res_user.get_json()["data"][0]["product_id"], 2)

        res_search = self.client.get("/recommend/search?q=blender")
        self.assertEqual(res_search.status_code, 200)
        self.assertEqual(res_search.get_json()["data"][0]["product_id"], 3)


if __name__ == "__main__":
    unittest.main()
