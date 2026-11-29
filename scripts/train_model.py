import os
from dotenv import load_dotenv
from ai_service.app import _load_products_dataframe, DEFAULT_MODEL_PATH
from ai_service.recommender import ContentBasedRecommender

load_dotenv()


def train():
    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        print("❌ DATABASE_URL belum dikonfigurasi di .env")
        return

    df = _load_products_dataframe(db_url)
    print(f"📊 Total produk di database: {len(df)}")

    if df.empty:
        print("❌ Tabel products kosong. Jalankan 'python -m scripts.seed_db' atau 'python -m scripts.preprocess_data'.")
        return

    print(f"Contoh data: {df.iloc[0]['name']} | {df.iloc[0]['category']}")
    rec = ContentBasedRecommender()
    rec.fit(df)
    target = os.getenv("AI_MODEL_PATH", DEFAULT_MODEL_PATH)
    rec.save(target)
    print(f"✅ Model disimpan ke {target}")

    first_id = int(df.iloc[0]["id"])
    print("\n🔍 Contoh rekomendasi untuk produk ID pertama:")
    for r in rec.recommend(first_id, top_n=5):
        print(f"  → Produk {r['product_id']} (skor kemiripan: {r['score']:.3f})")


if __name__ == "__main__":
    train()
