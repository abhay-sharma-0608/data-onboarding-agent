import hashlib
import json
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware

from . import storage
from .checks import MappingError, check_table, read_records
from .config import settings
from .mapper import map_table
from .parsing import FileError, Table, parse
from .providers import PROVIDERS
from .schema import FIELDS

ORIGINS = [o.strip() for o in settings.allowed_origins.split(",") if o.strip()]

app = FastAPI(title="Data Onboarding Agent")
app.add_middleware(
    CORSMiddleware,
    allow_origins=ORIGINS,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


@app.get("/api/config")
def config() -> dict:
    return {
        "fields": [{"name": f.name, "description": f.description, "required": f.required} for f in FIELDS],
        "providers": {n: {"available": p.available(), "model": p.model} for n, p in PROVIDERS.items()},
        "max_upload_mb": settings.max_upload_mb,
        "demo": settings.demo,
    }


def own_page_only(origin: Annotated[str | None, Header()] = None) -> None:
    """Stop other websites open in the same browser from changing the local database."""
    if not settings.demo and origin and origin not in ORIGINS:  # the demo has no database to protect
        raise HTTPException(403, "This page isn't allowed to change the database.")


def _read_mapping(mapping: str) -> dict[int, str]:
    try:
        return {int(k): v for k, v in json.loads(mapping).items()}
    except (ValueError, AttributeError) as e:
        raise HTTPException(422, "The column mapping could not be read.") from e


def _read(file: UploadFile) -> Table:
    limit = settings.max_upload_mb * 1024 * 1024
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"The file is larger than {settings.max_upload_mb} MB.")
    try:
        return parse(file.filename or "", data)
    except FileError as e:
        raise HTTPException(422, str(e)) from e


@app.post("/api/mappings")
def create_mapping(
    file: Annotated[UploadFile, File()],
    provider: Annotated[Literal["rules", "gemini", "ollama"], Form()] = "rules",
) -> dict:
    return {"filename": file.filename, **map_table(_read(file), provider)}


@app.post("/api/checks")
def create_checks(file: Annotated[UploadFile, File()], mapping: Annotated[str, Form(max_length=20_000)]) -> dict:
    """mapping is JSON: {"column id": "field name"}. Runs on this server only; no AI is used."""
    try:
        return check_table(_read(file), _read_mapping(mapping))
    except MappingError as e:
        raise HTTPException(422, str(e)) from e


@app.get("/api/imports")
def list_imports() -> dict:
    return {"total_rows": 0, "imports": []} if settings.demo else storage.history()


@app.post("/api/imports", status_code=201, dependencies=[Depends(own_page_only)])
def create_import(
    file: Annotated[UploadFile, File()],
    mapping: Annotated[str, Form(max_length=20_000)],
    include_rows: Annotated[str, Form(max_length=200_000)] = "[]",
) -> dict:
    """Import every clean row, plus the held rows a person chose to include."""
    chosen = _read_mapping(mapping)
    try:
        wanted = json.loads(include_rows)
        if not isinstance(wanted, list) or any(type(r) is not int for r in wanted):
            raise ValueError
    except ValueError as e:
        raise HTTPException(422, "The list of rows to include could not be read.") from e
    table = _read(file)
    try:
        held = {h["row"]: h["blocked"] for h in check_table(table, chosen)["held"]}  # never trust the browser's list
    except MappingError as e:
        raise HTTPException(422, str(e)) from e
    if any(held.get(r, True) for r in wanted):
        raise HTTPException(422, "Some chosen rows can't be imported. Check the data again.")

    skip = set(held) - set(wanted)
    rows = [(n, r) for n, r in read_records(table, chosen) if n not in skip]
    if not rows:
        raise HTTPException(422, "There are no rows to import.")
    file.file.seek(0)
    digest = hashlib.sha256(file.file.read()).hexdigest()
    if settings.demo:
        return {"id": digest, "row_count": len(rows), "skipped_count": len(table.rows) - len(rows)}
    headers = {c.id: c.header for c in table.columns}
    try:
        return storage.save_import(file.filename or "file", digest, {headers[c]: f for c, f in chosen.items()},
                                   rows, len(table.rows) - len(rows))
    except storage.ImportConflict as e:
        raise HTTPException(409, str(e)) from e


@app.post("/api/imports/{import_id}/undo", dependencies=[Depends(own_page_only)])
def undo(import_id: int) -> dict:
    if settings.demo:
        raise HTTPException(404, "The online demo stores nothing.")
    try:
        return storage.undo_import(import_id)
    except storage.ImportConflict as e:
        raise HTTPException(409, str(e)) from e
