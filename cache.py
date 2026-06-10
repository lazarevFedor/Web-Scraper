import sqlite3
from pathlib import Path
from typing import Optional

DB_PATH = Path(__file__).parent / "parse_cache.db"


def init_db(db_path: Optional[str] = None) -> None:
    path = Path(db_path) if db_path else DB_PATH
    conn = sqlite3.connect(path)
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS processed (
            spider TEXT NOT NULL,
            article TEXT NOT NULL,
            processed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (spider, article)
        )
        """
    )
    conn.commit()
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


def mark_processed(spider: str, article: str, db_path: Optional[str] = None) -> None:
    path = Path(db_path) if db_path else DB_PATH
    conn = sqlite3.connect(path)
    cur = conn.cursor()
    cur.execute(
        "INSERT OR IGNORE INTO processed (spider, article) VALUES (?, ?)",
        (spider, article),
    )
    conn.commit()
    conn.close()
