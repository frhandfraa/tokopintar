import math
import os
import pickle
import re
from collections import Counter


def _tokenize(text: str):
    tokens = re.findall(r"[a-z0-9]+", (text or "").lower())
    if len(tokens) < 2:
        return tokens
    bigrams = [f"{tokens[i]}_{tokens[i + 1]}" for i in range(len(tokens) - 1)]
    return tokens + bigrams


class ContentBasedRecommender:
    def __init__(self):
        self.idf = {}
        self.tfidf_vectors = []
        self.product_ids = []
        self._id_to_index = {}
        self.popularity_scores = {}

    def _rebuild_index(self):
        self._id_to_index = {int(pid): idx for idx, pid in enumerate(self.product_ids)}

    def _vectorize_tokens(self, tokens) -> dict:
        if not tokens:
            return {}
        counts = Counter(tokens)
        vec = {}
        norm_sq = 0.0
        for term, tf in counts.items():
            idf_val = self.idf.get(term)
            if idf_val is None:
                continue
            weight = (1.0 + math.log(tf)) * idf_val
            vec[term] = weight
            norm_sq += weight * weight

        if norm_sq > 0:
            inv_norm = 1.0 / math.sqrt(norm_sq)
            for term in vec:
                vec[term] *= inv_norm
        return vec

    @staticmethod
    def _cosine_sim(vec_a: dict, vec_b: dict) -> float:
        if not vec_a or not vec_b:
            return 0.0
        if len(vec_a) > len(vec_b):
            vec_a, vec_b = vec_b, vec_a
        return sum(val * vec_b.get(term, 0.0) for term, val in vec_a.items())

    def fit(self, products):
        if products is None:
            rows = []
        elif hasattr(products, "to_dict"):
            rows = products.to_dict(orient="records")
        else:
            rows = list(products)

        if not rows:
            self.idf = {}
            self.tfidf_vectors = []
            self.product_ids = []
            self._id_to_index = {}
            self.popularity_scores = {}
            return

        tokenized_docs = []
        self.product_ids = []
        self.popularity_scores = {}
        df_counts = Counter()

        for row in rows:
            pid = int(row["id"])
            name = str(row.get("name") or "").strip()
            category = str(row.get("category") or "").strip()
            desc = str(row.get("description") or "").strip()

            text = f"{name} {name} {category} {desc}".strip() or "produk umum"
            tokens = _tokenize(text)
            tokenized_docs.append(tokens)
            self.product_ids.append(pid)

            for term in set(tokens):
                df_counts[term] += 1

            score = float(row.get("popularity_score") or 0) + float(row.get("rating") or 0)
            self.popularity_scores[pid] = score

        n_docs = len(tokenized_docs)
        self.idf = {
            term: math.log((1.0 + n_docs) / (1.0 + df)) + 1.0
            for term, df in df_counts.items()
        }
        self.tfidf_vectors = [self._vectorize_tokens(tokens) for tokens in tokenized_docs]
        self._rebuild_index()

    def recommend(self, product_id: int, top_n: int = 5):
        if not self.tfidf_vectors or len(self.product_ids) <= 1:
            return []

        pid = int(product_id)
        if pid not in self._id_to_index:
            return []

        idx = self._id_to_index[pid]
        target_vec = self.tfidf_vectors[idx]

        scored = []
        for i, cand_vec in enumerate(self.tfidf_vectors):
            if i == idx:
                continue
            sim = self._cosine_sim(target_vec, cand_vec)
            scored.append((sim, int(self.product_ids[i])))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [{"product_id": p, "score": float(s)} for s, p in scored[:top_n]]

    def recommend_for_user(self, product_ids, exclude_ids=None, top_n: int = 8, weights=None):
        if not self.tfidf_vectors or not self.product_ids:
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

        user_profile = {}
        total_w = 0.0
        for pid, w in weight_map.items():
            idx = self._id_to_index[pid]
            for term, val in self.tfidf_vectors[idx].items():
                user_profile[term] = user_profile.get(term, 0.0) + (val * w)
            total_w += w

        if total_w > 0:
            for term in user_profile:
                user_profile[term] /= total_w

        max_pop = max(self.popularity_scores.values()) if self.popularity_scores else 1.0
        max_pop = max(max_pop, 1.0)

        scored = []
        for i, cand_vec in enumerate(self.tfidf_vectors):
            cand_id = int(self.product_ids[i])
            if cand_id in exclude_set:
                continue
            if cand_id in seed_set and len(self.product_ids) > len(seed_set) + top_n:
                continue

            sim = self._cosine_sim(user_profile, cand_vec)
            pop_norm = self.popularity_scores.get(cand_id, 0.0) / max_pop
            blended = (0.85 * sim) + (0.15 * pop_norm)
            scored.append((blended, cand_id))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [{"product_id": p, "score": float(s)} for s, p in scored[:top_n]]

    def search(self, query: str, top_n: int = 10):
        if not query or not query.strip() or not self.tfidf_vectors:
            return []

        q_vec = self._vectorize_tokens(_tokenize(query))
        if not q_vec:
            return []

        scored = []
        for i, cand_vec in enumerate(self.tfidf_vectors):
            sim = self._cosine_sim(q_vec, cand_vec)
            if sim > 0:
                scored.append((sim, int(self.product_ids[i])))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [{"product_id": p, "score": float(s)} for s, p in scored[:top_n]]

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
                    "idf": self.idf,
                    "tfidf_vectors": self.tfidf_vectors,
                    "product_ids": self.product_ids,
                    "popularity_scores": self.popularity_scores,
                },
                f,
            )

    def load(self, path="ai_service/models/model.pkl"):
        with open(path, "rb") as f:
            data = pickle.load(f)
        self.idf = data.get("idf") or {}
        self.tfidf_vectors = data.get("tfidf_vectors") or []
        self.product_ids = [int(pid) for pid in (data.get("product_ids") or [])]
        self.popularity_scores = {
            int(k): float(v)
            for k, v in (data.get("popularity_scores") or {}).items()
        }
        self._rebuild_index()