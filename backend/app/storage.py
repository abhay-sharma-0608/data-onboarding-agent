"""The order database: a local file, or Turso online. Every import is one transaction, so it lands completely or not at all."""
import json
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from . import turso
from .checks import is_blank, phone_problem
from .config import settings
from .schema import BY_NAME, FIELDS

COLUMNS = [f.name for f in FIELDS]


class ImportConflict(RuntimeError):
    """The import or undo doesn't fit what is already in the database."""


class LimitReached(RuntimeError):
    """The online app's daily limits."""


SCHEMA = [
    """CREATE TABLE IF NOT EXISTS imports (
        id INTEGER PRIMARY KEY AUTOINCREMENT, filename TEXT NOT NULL, file_hash TEXT NOT NULL,
        mapping TEXT NOT NULL, row_count INTEGER NOT NULL, skipped_count INTEGER NOT NULL,
        created_at TEXT NOT NULL, undone_at TEXT,
        owner TEXT NOT NULL DEFAULT '', network TEXT NOT NULL DEFAULT '')""",
    f"""CREATE TABLE IF NOT EXISTS orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT, import_id INTEGER NOT NULL REFERENCES imports (id),
        source_row INTEGER NOT NULL, {", ".join(f"{f.name} {'NUMERIC' if f.kind == 'number' else 'TEXT'}" for f in FIELDS)},
        UNIQUE (import_id, source_row))""",
]
ready: set[str] = set()  # online databases whose tables are known to exist


def _set_up(db) -> None:
    for statement in SCHEMA:
        db.execute(statement)
    if "owner" not in [r["name"] for r in db.execute("SELECT name FROM pragma_table_info('imports')")]:  # made by an older version
        db.execute("ALTER TABLE imports ADD COLUMN owner TEXT NOT NULL DEFAULT ''")
        db.execute("ALTER TABLE imports ADD COLUMN network TEXT NOT NULL DEFAULT ''")
        db.execute("DROP INDEX IF EXISTS one_active_import")
    # Each person can have the same file in the database only once at a time.
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_active_import_each ON imports (owner, file_hash) WHERE undone_at IS NULL")


@contextmanager
def _db() -> Iterator[sqlite3.Connection]:
    """One transaction: everything inside is saved together, or not at all."""
    online = settings.turso_database_url
    if online and online not in ready:
        ready.add(online)
        try:
            with _db() as db:
                _set_up(db)
        except BaseException:
            ready.discard(online)
            raise
    if online:
        db = turso.Connection()
    else:
        db = sqlite3.connect(settings.database_path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
    try:
        db.begin("BEGIN IMMEDIATE") if online else db.execute("BEGIN IMMEDIATE")
        try:
            if not online:
                _set_up(db)
            yield db
        except BaseException:
            db.execute("ROLLBACK")
            raise
        db.execute("COMMIT")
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


def _day_ago() -> str:
    return (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds")


def _forget_old(db) -> None:
    """Online, imports are erased after a day. On your own computer they stay."""
    if settings.vercel:
        db.execute("DELETE FROM orders WHERE import_id IN (SELECT id FROM imports WHERE created_at < ?)", (_day_ago(),))
        db.execute("DELETE FROM imports WHERE created_at < ?", (_day_ago(),))


def _check_limits(db, owner: str, network: str, new_rows: int) -> None:
    """Undone imports count too. Old ones are already erased, so what is left is the last 24 hours."""
    if new_rows > settings.max_import_rows:
        raise LimitReached(f"The online app can import up to {settings.max_import_rows:,} rows at a time. This file has {new_rows:,}.")
    mine, near, rows = db.execute(
        "SELECT COALESCE(SUM(owner = ?), 0), COALESCE(SUM(network = ?), 0), COALESCE(SUM(row_count), 0) FROM imports",
        (owner, network)).fetchone()
    if mine >= settings.visitor_imports or near >= settings.network_imports:
        raise LimitReached("You've used all your imports for today. Please come back tomorrow.")
    if rows + new_rows > settings.daily_rows:
        raise LimitReached("The online app has reached its limit for today. Please come back tomorrow.")


def save_import(filename: str, file_hash: str, mapping: dict[str, str], rows: list[tuple[int, dict[str, str]]],
                skipped: int, owner: str = "", network: str = "") -> dict:
    values = [(n, *(clean(c, r.get(c, "")) for c in COLUMNS)) for n, r in rows]
    try:
        with _db() as db:
            if settings.vercel:
                _forget_old(db)
                _check_limits(db, owner, network, len(rows))
            import_id = db.execute(
                "INSERT INTO imports (filename, file_hash, mapping, row_count, skipped_count, created_at, owner, network) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (filename, file_hash, json.dumps(mapping, ensure_ascii=False), len(rows), skipped, _now(), owner, network)).lastrowid
            marks = f"({', '.join('?' * (len(COLUMNS) + 2))})"
            for i in range(0, len(values), 500):  # many rows per command, so a big file stays quick online
                part = values[i:i + 500]
                db.execute(f"INSERT INTO orders (import_id, source_row, {', '.join(COLUMNS)}) VALUES {', '.join([marks] * len(part))}",
                           [v for row in part for v in (import_id, *row)])
    except (sqlite3.IntegrityError, turso.DatabaseError) as e:
        if "imports.file_hash" in str(e):
            raise ImportConflict("This file is already imported. Undo that import first to import it again.") from e
        raise
    return {"id": import_id, "row_count": len(rows), "skipped_count": skipped}


def undo_import(import_id: int, owner: str = "") -> dict:
    """Remove exactly the rows this import added. The history entry stays."""
    with _db() as db:
        found = db.execute("UPDATE imports SET undone_at = ? WHERE id = ? AND owner = ? AND undone_at IS NULL", (_now(), import_id, owner))
        if not found.rowcount:
            raise ImportConflict("That import doesn't exist or was already undone.")
        removed = db.execute("DELETE FROM orders WHERE import_id = ?", (import_id,)).rowcount
    return {"id": import_id, "removed": removed}


def history(owner: str = "") -> dict:
    with _db() as db:
        _forget_old(db)
        rows = db.execute("SELECT id, filename, row_count, skipped_count, created_at, undone_at "
                          "FROM imports WHERE owner = ? ORDER BY id DESC LIMIT 50", (owner,)).fetchall()
        total = db.execute("SELECT COUNT(*) FROM orders WHERE import_id IN (SELECT id FROM imports WHERE owner = ?)", (owner,)).fetchone()[0]
    return {"total_rows": total, "imports": [dict(zip(r.keys(), r)) for r in rows]}
