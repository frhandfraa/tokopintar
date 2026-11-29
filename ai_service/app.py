import os
import pandas as pd
from dotenv import load_dotenv
from flask import Flask, jsonify, request
from sqlalchemy import create_engine

from ai_service import cache
from ai_service.recommender import ContentBasedRecommender

load_dotenv()

DEFAULT_MODEL_PATH = "ai_service/models/model.pkl"
LEGACY_MODEL_PATH = "ai_service/model.pkl"


def _resolve_model_path(explicit_path=None):
    if explicit_path:
        return explicit_path
    env_path = os.getenv("AI_MODEL_PATH")
    if env_path:
        return env_path
    if os.path.exists(DEFAULT_MODEL_PATH):
        return DEFAULT_MODEL_PATH
    if os.path.exists(LEGACY_MODEL_PATH):
        return LEGACY_MODEL_PATH
    return DEFAULT_MODEL_PATH


def _load_products_dataframe(db_url: str) -> pd.DataFrame:
    engine = create_engine(db_url)
    try:
        df_products = pd.read_sql(
            "SELECT id, name, category, description, COALESCE(rating, 0) AS rating FROM products",
            engine,
        )
        try:
            df_pop = pd.read_sql(
                """
                SELECT product_id,
                       SUM(CASE
                           WHEN type = 'purchase' THEN 5
                           WHEN type = 'click' THEN 2
                           ELSE 1
                       END) AS interaction_score
                FROM interactions
                GROUP BY product_id
                """,
                engine,
            )
            df_products = df_products.merge(
                df_pop, left_on="id", right_on="product_id", how="left"
            )
            df_products["interaction_score"] = df_products["interaction_score"].fillna(0)
            df_products["popularity_score"] = (
                df_products["interaction_score"] + df_products["rating"] * 2.0
            )
        except Exception:
            df_products["popularity_score"] = df_products["rating"] * 2.0
        return df_products
    finally:
        engine.dispose()


def create_ai_app(model_path=None):
    ai_app = Flask(__name__)
    recommender = ContentBasedRecommender()
    resolved_path = _resolve_model_path(model_path)

    if os.path.exists(resolved_path):
        try:
            recommender.load(resolved_path)
        except Exception:
            pass

    ai_app.recommender = recommender
    ai_app.model_path = resolved_path

    @ai_app.route("/health", methods=["GET"])
    def health():
        return jsonify({
            "status": "ok",
            "products": len(recommender.product_ids or []),
            "model_loaded": recommender.tfidf_matrix is not None,
        }), 200

    @ai_app.route("/recommend/similar/<int:product_id>", methods=["GET"])
    @ai_app.route("/recommend/content/<int:product_id>", methods=["GET"])
    def similar(product_id):
        top_n = min(30, max(1, int(request.args.get("top_n") or request.args.get("k") or 5)))
        cached = cache.get_similar(product_id, top_n=top_n)
        if cached is not None:
            return jsonify({"source": "cache", "data": cached, "recommendations": cached}), 200

        if recommender.product_ids and product_id not in recommender._id_to_index:
            return jsonify({"source": "model", "data": [], "recommendations": []}), 404

        recs = recommender.recommend(product_id, top_n=top_n)
        cache.set_similar(product_id, recs, top_n=top_n)
        return jsonify({"source": "model", "data": recs, "recommendations": recs}), 200

    @ai_app.route("/recommend/popular", methods=["GET"])
    def popular():
        k = min(50, max(1, int(request.args.get("k") or request.args.get("top_n") or 10)))
        cached = cache.get_popular(k)
        if cached is not None:
            return jsonify({"source": "cache", "data": cached, "recommendations": cached}), 200

        recs = recommender.recommend_popular(top_n=k)
        cache.set_popular(k, recs)
        return jsonify({"source": "model", "data": recs, "recommendations": recs}), 200

    @ai_app.route("/recommend/for-user", methods=["POST"])
    def for_user():
        data = request.get_json(silent=True) or {}
        product_ids = data.get("product_ids") or []
        exclude_ids = data.get("exclude_ids") or []
        top_n = min(30, max(1, int(data.get("top_n") or 8)))
        recs = recommender.recommend_for_user(
            product_ids=product_ids,
            exclude_ids=exclude_ids,
            top_n=top_n,
        )
        return jsonify({"source": "model", "data": recs, "recommendations": recs}), 200

    @ai_app.route("/recommend/search", methods=["GET"])
    def semantic_search():
        query = (request.args.get("q") or "").strip()
        top_n = min(30, max(1, int(request.args.get("top_n") or 10)))
        recs = recommender.search(query, top_n=top_n)
        return jsonify({"source": "model", "data": recs}), 200

    @ai_app.route("/recommend/retrain", methods=["POST"])
    def retrain():
        db_url = os.getenv("DATABASE_URL")
        if not db_url:
            return jsonify({"error": "DATABASE_URL belum dikonfigurasi"}), 500
        try:
            df = _load_products_dataframe(db_url)
            recommender.fit(df)
            save_target = ai_app.model_path or DEFAULT_MODEL_PATH
            recommender.save(save_target)
            cache.invalidate_all()
            return jsonify({"msg": f"Model dilatih ulang dengan {len(df)} produk"}), 200
        except Exception as exc:
            return jsonify({"error": f"Gagal melatih ulang model: {exc}"}), 500

    return ai_app


app = create_ai_app()

if __name__ == "__main__":
    debug_mode = os.getenv("FLASK_DEBUG", "false").lower() in ("1", "true", "yes")
    port = int(os.getenv("AI_PORT", 5001))
    app.run(host="0.0.0.0", port=port, debug=debug_mode)
