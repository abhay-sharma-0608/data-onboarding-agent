"""The local order database. Every import is one transaction, so it lands completely or not at all."""
import json
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone

from .checks import is_blank, phone_problem
from .config import settings
from .schema import BY_NAME, FIELDS

COLUMNS = [f.name for f in FIELDS]


class ImportConflict(RuntimeError):
    """The import or undo doesn't fit what is already in the database."""


@contextmanager
def _db() -> Iterator[sqlite3.Connection]:
    db = sqlite3.connect(settings.database_path, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("""CREATE TABLE IF NOT EXISTS imports (
            id INTEGER PRIMARY KEY AUTOINCREMENT, filename TEXT NOT NULL, file_hash TEXT NOT NULL,
            mapping TEXT NOT NULL, row_count INTEGER NOT NULL, skipped_count INTEGER NOT NULL,
            created_at TEXT NOT NULL, undone_at TEXT)""")
        # The same file can only be in the database once at a time.
        db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS one_active_import
            ON imports (file_hash) WHERE undone_at IS NULL""")
        fields = ", ".join(f"{f.name} {'NUMERIC' if f.kind == 'number' else 'TEXT'}" for f in FIELDS)
        db.execute(f"""CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT, import_id INTEGER NOT NULL REFERENCES imports (id),
            source_row INTEGER NOT NULL, {fields}, UNIQUE (import_id, source_row))""")
        with db:  # commits on success, rolls back on any error
            yield db
    finally:
        db.close()


def clean(field: str, value: str):
    """Tidy only what is certain. Anything unclear, including dates, is stored as written."""
    if is_blank(value):
        return None
    kind = BY_NAME[field].kind
    if kind == "phone" and phone_problem(value) is None:
        return re.sub(r"\D", "", value)[-10:]
    if kind == "number":
        bare = re.sub(r"^(?:rs\.?|inr|₹)\s*|\s*/-$", "", value.strip(), flags=re.I)
        if re.fullmatch(r"-?\d{1,3}(?:,\d{2,3})*,\d{3}(?:\.\d+)?", bare):
            bare = bare.replace(",", "")
        if re.fullmatch(r"-?\d{1,15}(?:\.\d+)?", bare):
            return float(bare) if "." in bare else int(bare)
    return value.strip()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def save_import(filename: str, file_hash: str, mapping: dict[str, str],
                rows: list[tuple[int, dict[str, str]]], skipped: int) -> dict:
    marks = ", ".join("?" * (len(COLUMNS) + 2))
    try:
        with _db() as db:
            import_id = db.execute(
                "INSERT INTO imports (filename, file_hash, mapping, row_count, skipped_count, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (filename, file_hash, json.dumps(mapping, ensure_ascii=False), len(rows), skipped, _now())).lastrowid
            db.executemany(
                f"INSERT INTO orders (import_id, source_row, {', '.join(COLUMNS)}) VALUES ({marks})",
                [(import_id, n, *(clean(c, r.get(c, "")) for c in COLUMNS)) for n, r in rows])
    except sqlite3.IntegrityError as e:
        if "imports.file_hash" in str(e):
            raise ImportConflict("This file is already imported. Undo that import first to import it again.") from e
        raise
    return {"id": import_id, "row_count": len(rows), "skipped_count": skipped}


def undo_import(import_id: int) -> dict:
    """Remove exactly the rows this import added. The history entry stays."""
    with _db() as db:
        found = db.execute("UPDATE imports SET undone_at = ? WHERE id = ? AND undone_at IS NULL", (_now(), import_id))
        if not found.rowcount:
            raise ImportConflict("That import doesn't exist or was already undone.")
        removed = db.execute("DELETE FROM orders WHERE import_id = ?", (import_id,)).rowcount
    return {"id": import_id, "removed": removed}


def history() -> dict:
    with _db() as db:
        rows = db.execute("SELECT id, filename, row_count, skipped_count, created_at, undone_at "
                          "FROM imports ORDER BY id DESC LIMIT 50").fetchall()
        total = db.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
    return {"total_rows": total, "imports": [dict(r) for r in rows]}
