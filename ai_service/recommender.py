import os
import pickle
import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity


class ContentBasedRecommender:
    def __init__(self):
        self.vectorizer = TfidfVectorizer(
            max_features=5000,
            ngram_range=(1, 2),
            sublinear_tf=True,
        )
        self.tfidf_matrix = None
        self.product_ids = []
        self._id_to_index = {}
        self.popularity_scores = {}

    def _rebuild_index(self):
        self._id_to_index = {int(pid): idx for idx, pid in enumerate(self.product_ids)}

    def fit(self, products: pd.DataFrame):
        if products is None or products.empty:
            self.tfidf_matrix = None
            self.product_ids = []
            self._id_to_index = {}
            self.popularity_scores = {}
            return

        df = products.copy()
        for col in ("name", "category", "description"):
            if col not in df.columns:
                df[col] = ""
            df[col] = df[col].fillna("").astype(str)

        df["content"] = (
            df["name"] + " " + df["name"] + " " + df["category"] + " " + df["description"]
        ).str.strip()
        df["content"] = df["content"].replace("", "produk umum")

        self.product_ids = [int(pid) for pid in df["id"].tolist()]
        self._rebuild_index()

        self.popularity_scores = {}
        has_pop = "popularity_score" in df.columns
        has_rating = "rating" in df.columns
        for _, row in df.iterrows():
            pid = int(row["id"])
            score = 0.0
            if has_pop:
                score += float(row["popularity_score"] or 0)
            if has_rating:
                score += float(row["rating"] or 0)
            self.popularity_scores[pid] = score

        self.tfidf_matrix = self.vectorizer.fit_transform(df["content"])

    def recommend(self, product_id: int, top_n: int = 5):
        if (
            self.tfidf_matrix is None
            or not self.product_ids
            or len(self.product_ids) <= 1
        ):
            return []

        pid = int(product_id)
        if pid not in self._id_to_index:
            return []

        idx = self._id_to_index[pid]
        sim_scores = cosine_similarity(
            self.tfidf_matrix[idx], self.tfidf_matrix
        ).flatten()

        ranked_indices = sim_scores.argsort()[::-1]
        results = []
        for i in ranked_indices:
            if i == idx:
                continue
            results.append({
                "product_id": int(self.product_ids[i]),
                "score": float(sim_scores[i]),
            })
            if len(results) >= top_n:
                break
        return results

    def recommend_for_user(self, product_ids, exclude_ids=None, top_n: int = 8, weights=None):
        """
        Mendukung list product_ids maupun dict {product_id: bobot_interaksi}.
        """
        if self.tfidf_matrix is None or not self.product_ids:
            return []

        weight_map = {}
        if isinstance(product_ids, dict):
            for k, v in product_ids.items():
                if int(k) in self._id_to_index:
                    weight_map[int(k)] = float(v)
        else:
            for pid in (product_ids or []):
                ipid = int(pid)
                if ipid in self._id_to_index:
                    w = float(weights.get(ipid, 1.0)) if isinstance(weights, dict) else 1.0
                    weight_map[ipid] = weight_map.get(ipid, 0.0) + w

        if not weight_map:
            return self.recommend_popular(top_n=top_n)

        exclude_set = {int(pid) for pid in (exclude_ids or [])}
        seed_set = set(weight_map.keys())

        weighted_vecs = []
        total_w = 0.0
        for pid, w in weight_map.items():
            idx = self._id_to_index[pid]
            weighted_vecs.append(self.tfidf_matrix[idx].toarray() * w)
            total_w += w

        user_profile = np.sum(weighted_vecs, axis=0) / max(total_w, 1.0)
        sim_scores = cosine_similarity(user_profile, self.tfidf_matrix).flatten()

        max_pop = max(self.popularity_scores.values()) if self.popularity_scores else 1.0
        max_pop = max(max_pop, 1.0)

        blended_scores = np.array([
            0.85 * float(sim_scores[i]) + 0.15 * (self.popularity_scores.get(int(self.product_ids[i]), 0.0) / max_pop)
            for i in range(len(self.product_ids))
        ])

        ranked_indices = blended_scores.argsort()[::-1]
        results = []
        for i in ranked_indices:
            cand_id = int(self.product_ids[i])
            if cand_id in exclude_set:
                continue
            if cand_id in seed_set and len(self.product_ids) > len(seed_set) + top_n:
                continue
            results.append({"product_id": cand_id, "score": float(blended_scores[i])})
            if len(results) >= top_n:
                break
        return results

    def search(self, query: str, top_n: int = 10):
        if (
            not query
            or not query.strip()
            or self.tfidf_matrix is None
            or not self.product_ids
        ):
            return []

        q_vec = self.vectorizer.transform([query.strip()])
        sim_scores = cosine_similarity(q_vec, self.tfidf_matrix).flatten()
        ranked_indices = sim_scores.argsort()[::-1]

        results = []
        for i in ranked_indices:
            score = float(sim_scores[i])
            if score <= 0:
                break
            results.append({"product_id": int(self.product_ids[i]), "score": score})
            if len(results) >= top_n:
                break
        return results

    def recommend_popular(self, top_n: int = 10):
        if not self.product_ids:
            return []
        ranked = sorted(
            self.product_ids,
            key=lambda pid: self.popularity_scores.get(int(pid), 0.0),
            reverse=True,
        )
        return [
            {
                "product_id": int(pid),
                "score": float(self.popularity_scores.get(int(pid), 0.0)),
            }
            for pid in ranked[:top_n]
        ]

    def save(self, path="ai_service/models/model.pkl"):
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(path, "wb") as f:
            pickle.dump(
                {
                    "vectorizer": self.vectorizer,
                    "tfidf_matrix": self.tfidf_matrix,
                    "product_ids": self.product_ids,
                    "popularity_scores": self.popularity_scores,
                },
                f,
            )

    def load(self, path="ai_service/models/model.pkl"):
        with open(path, "rb") as f:
            data = pickle.load(f)
        self.vectorizer = data["vectorizer"]
        self.tfidf_matrix = data["tfidf_matrix"]
        self.product_ids = [int(pid) for pid in (data.get("product_ids") or [])]
        self.popularity_scores = {
            int(k): float(v)
            for k, v in (data.get("popularity_scores") or {}).items()
        }
        self._rebuild_index()