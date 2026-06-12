import sqlite3
import sys
from pathlib import Path
from typing import Optional

# Кросс-платформенное определение пути к БД: если скомпилировано — кладем строго рядом с EXE/APP
if getattr(sys, 'frozen', False):
    DB_PATH = Path(sys.executable).parent / "parse_cache.db"
else:
    DB_PATH = Path(__file__).parent / "parse_cache.db"


def init_db(db_path: Optional[str] = None) -> None:
    path = Path(db_path) if db_path else DB_PATH
    conn = sqlite3.connect(path)
    cur = conn.cursor()

    # Создаем базовую таблицу, если её нет
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS processed
        (
            spider       TEXT NOT NULL,
            article      TEXT NOT NULL,
            price        TEXT,
            url          TEXT,
            processed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (spider, article)
        )
        """
    )

    # МИГРАЦИЯ: Если таблица уже существовала старого образца (без колонок price/url),
    # аккуратно добавляем их, чтобы не сломать существующую базу пользователя.
    try:
        cur.execute("ALTER TABLE processed ADD COLUMN price TEXT")
        cur.execute("ALTER TABLE processed ADD COLUMN url TEXT")
        conn.commit()
    except sqlite3.OperationalError:
        # Колонки уже существуют, игнорируем ошибку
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


def mark_processed(spider: str, article: str, price: str = "", url: str = "", db_path: Optional[str] = None) -> None:
    """Параметры price и url имеют дефолтные значения, чтобы не вызвать падений при вызове старого кода"""
    path = Path(db_path) if db_path else DB_PATH
    conn = sqlite3.connect(path)
    cur = conn.cursor()

    # INSERT OR REPLACE позволяет обновлять ценники в кэше при повторных проходах
    cur.execute(
        """
        INSERT OR REPLACE INTO processed (spider, article, price, url, processed_at) 
        VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
        """,
        (spider, article, price, url),
    )
    conn.commit()
    conn.close()


def get_cached_result(spider_name, article, db_path: Optional[str] = None):
    """Возвращает словарь с ценой и URL из базы данных, если они есть"""
    path = Path(db_path) if db_path else DB_PATH  # Используем правильный кросс-платформенный путь
    conn = sqlite3.connect(path)
    cursor = conn.cursor()

    try:
        # Ваша таблица цен (убедитесь, что она называется именно так)
        cursor.execute(
            "SELECT price, url FROM product_prices WHERE spider_name=? AND article=?",
            (spider_name, article)
        )
        row = cursor.fetchone()
    except sqlite3.OperationalError:
        row = None  # Если таблицы еще нет, просто возвращаем None
    finally:
        conn.close()

    if row:
        return {"price": row[0], "url": row[1]}
    return None