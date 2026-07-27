import sqlite3
import sys
from pathlib import Path
from typing import Optional

if getattr(sys, "frozen", False):
    DB_PATH = Path(sys.executable).parent / "parse_cache.db"
else:
    DB_PATH = Path(__file__).parent / "parse_cache.db"


def init_db(db_path: Optional[str] = None) -> None:
    path = Path(db_path) if db_path else DB_PATH
    conn = sqlite3.connect(path)
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS processed
        (
            spider       TEXT NOT NULL,
            article      TEXT NOT NULL,
            price        TEXT,
            url          TEXT,
            availability BOOLEAN DEFAULT 0,
            processed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (spider, article, url)
        )
        """)

    try:
        cur.execute("ALTER TABLE processed ADD COLUMN price TEXT")
        cur.execute("ALTER TABLE processed ADD COLUMN url TEXT")
        cur.execute("ALTER TABLE processed ADD COLUMN availability BOOLEAN DEFAULT 0")
        conn.commit()
    except sqlite3.OperationalError:
        pass

    conn.close()


def is_processed(spider: str, article: str, db_path: Optional[str] = None) -> bool:
    path = Path(db_path) if db_path else DB_PATH
    conn = sqlite3.connect(path)
    cur = conn.cursor()
    cur.execute(
        "SELECT 1 FROM processed WHERE spider = ? AND article = ? LIMIT 1",
        (spider, article),
    )
    res = cur.fetchone()
    conn.close()
    return res is not None


def mark_processed(
    spider: str,
    article: str,
    price: str = "",
    url: str = "",
    availability: bool = False,
    db_path: Optional[str] = None,
) -> None:
    path = Path(db_path) if db_path else DB_PATH
    conn = sqlite3.connect(path)
    cur = conn.cursor()

    cur.execute(
        """
        INSERT OR REPLACE INTO processed (
            spider, article, price, url, availability, processed_at
        )
        VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        """,
        (spider, article, price, url, 1 if availability else 0),
    )
    conn.commit()
    conn.close()


def get_cached_result(spider_name, article, db_path: Optional[str] = None):
    path = Path(db_path) if db_path else DB_PATH
    conn = sqlite3.connect(path)
    cursor = conn.cursor()

    try:
        cursor.execute(
            "SELECT * FROM processed WHERE spider=? AND article=?",
            (spider_name, article),
        )
        row = cursor.fetchone()
    except sqlite3.OperationalError as e:
        print(f"[CACHE READ ERROR] Ошибка чтения БД: {e}", flush=True)
        row = None
    finally:
        conn.close()

    if row:
        price = row[2] if row[2] is not None else ""
        url = row[3] if row[3] is not None else ""
        availability = bool(row[4]) if row[4] is not None else False
        return {"price": price, "url": url, "availability": availability}
    return None


def get_cached_results_bulk(spider_name, articles, db_path: Optional[str] = None):
    if not articles:
        return {}

    path = Path(db_path) if db_path else DB_PATH
    conn = sqlite3.connect(path)
    cursor = conn.cursor()

    result = {}
    chunk_size = 900

    try:
        for i in range(0, len(articles), chunk_size):
            chunk = articles[i : i + chunk_size]

            placeholders = ",".join(["?"] * len(chunk))
            query = f"SELECT * FROM processed WHERE spider=? AND article IN ({placeholders})"

            cursor.execute(query, [spider_name] + chunk)

            for row in cursor.fetchall():
                article = row[1] if row[1] is not None else ""
                price = row[2] if row[2] is not None else ""
                url = row[3] if row[3] is not None else ""
                availability = bool(row[4]) if row[4] is not None else False
                if article not in result:
                    result[article] = []
                result[article].append(
                    {"price": price, "url": url, "availability": availability}
                )

    except sqlite3.OperationalError as e:
        print(f"[CACHE READ ERROR] Ошибка массового чтения: {e}", flush=True)
    finally:
        conn.close()

    return result
