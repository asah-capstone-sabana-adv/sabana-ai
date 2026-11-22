# scripts/export_catalog.py
import hashlib
import json
import os
import ssl
from datetime import datetime, timezone
from pathlib import Path

import pymysql
from dotenv import load_dotenv

OUT = Path(__file__).resolve().parents[1] /"data/catalog/catalog_snapshot.json"


QUERY = """
    SELECT a.id_alat, a.nama_alat, k.nama_kategori, a.kapasitas_unit,
           a.harga_per_hari, a.harga_3hari, a.is_active
    FROM alat a
    JOIN kategori k ON k.id_kategori = a.id_kategori
    ORDER BY a.id_alat
"""


def connect():
    use_ssl = os.environ.get("DB_SSL", "true").lower() == "true"
    ssl_context = ssl.create_default_context() if use_ssl else None
    connection = pymysql.connect(
        host=os.environ["DB_HOST"],
        port=int(os.environ["DB_PORT"]),
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        database=os.environ["DB_NAME"],
        ssl=ssl_context,
        connect_timeout=10,
        read_timeout=30,
        cursorclass=pymysql.cursors.DictCursor,
    )
    
    return connection


def to_item(row: dict) -> dict:
    return {
        "item_id": row["id_alat"],
        "name": row["nama_alat"],
        "category": row["nama_kategori"],
        "capacity": row["kapasitas_unit"],            # varchar, boleh None
        "price_per_day": int(row["harga_per_hari"]),  # decimal -> int rupiah
        "price_3day": int(row["harga_3hari"]) if row["harga_3hari"] is not None else None,
        "is_active": bool(row["is_active"]),
    }


def catalog_version(items: list[dict]) -> str:
    payload = [
        [i["item_id"], i["name"], i["category"], i["capacity"], i["is_active"]]
        for i in sorted(items, key=lambda x: x["item_id"]) 
    ]
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:8]


def main() -> None:
    load_dotenv()
    conn = connect()
    try:
        with conn.cursor() as cur:
            cur.execute(QUERY)
            rows = cur.fetchall()
            items = [to_item(row) for row in rows]
    finally:
        conn.close()

    version = catalog_version(items)
    snapshot = {
        "catalog_version": version,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "count": len(items),
        "items": items
    }

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(snapshot, f, indent=2, ensure_ascii=False)

    print(f"Exported {len(items)} items. Catalog version: {version}")


if __name__ == "__main__":
    main()
