"""Remembers AI answers so the same columns never cost a second request.
Only a hash of the prompt and the answer are stored, never the sample values."""
import hashlib
import json
import sqlite3
from contextlib import closing

from .config import settings


def _db() -> sqlite3.Connection:
    db = sqlite3.connect(settings.cache_path, timeout=5)
    db.execute("CREATE TABLE IF NOT EXISTS answers (key TEXT PRIMARY KEY, answer TEXT NOT NULL)")
    return db


def key_for(provider: str, model: str, prompt: str) -> str:
    return hashlib.sha256(f"{provider}\n{model}\n{prompt}".encode()).hexdigest()


def get(key: str) -> list | None:
    with closing(_db()) as db:
        row = db.execute("SELECT answer FROM answers WHERE key = ?", (key,)).fetchone()
    return json.loads(row[0]) if row else None


def put(key: str, answer: list) -> None:
    with closing(_db()) as db, db:
        db.execute("INSERT OR REPLACE INTO answers VALUES (?, ?)", (key, json.dumps(answer)))
