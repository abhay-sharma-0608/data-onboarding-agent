"""Turn an uploaded CSV or Excel file into named columns with sample values."""
import csv
import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime

from openpyxl import load_workbook

MAX_ROWS, MAX_COLS, MAX_UNZIPPED = 20_000, 100, 100 * 1024 * 1024


class FileError(ValueError):
    """A problem with the file that the user can fix."""


@dataclass
class Column:
    id: int
    header: str
    values: list[str]

    @property
    def samples(self) -> list[str]:
        return list(dict.fromkeys(v[:80] for v in self.values))[:5]


@dataclass
class Table:
    columns: list[Column]
    row_count: int
    header_row: int
    notes: list[str] = field(default_factory=list)
    rows: list[tuple[int, list[str]]] = field(default_factory=list)  # (row number in the file, cells)


def cell_text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.date().isoformat() if v.time() == datetime.min.time() else v.isoformat(" ")
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return re.sub(r"\s+", " ", str(v)).strip()


def _read_csv(data: bytes) -> list[list[str]]:
    if b"\0" in data[:4096]:
        raise FileError("This doesn't look like a CSV file. Save it as CSV UTF-8 or .xlsx and try again.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")
    try:
        delimiter = csv.Sniffer().sniff(text[:8192], delimiters=",;\t|").delimiter
    except csv.Error:
        delimiter = ","
    rows = []
    try:
        for row in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter):
            rows.append([cell_text(c) for c in row])
            if len(rows) > MAX_ROWS:
                raise FileError(f"The file has more than {MAX_ROWS:,} rows. Split it and try again.")
    except csv.Error as e:
        raise FileError("The CSV file is damaged and could not be read.") from e
    return rows


def _read_xlsx(data: bytes, notes: list[str]) -> list[list[str]]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if sum(i.file_size for i in z.infolist()) > MAX_UNZIPPED:
                raise FileError("The Excel file is too large once opened.")
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except FileError:
        raise
    except Exception as e:
        raise FileError("The Excel file is damaged, password-protected or not a real .xlsx file.") from e
    try:
        for sheet in book.worksheets:
            rows = []
            for row in sheet.iter_rows(max_col=MAX_COLS + 1, values_only=True):
                rows.append([cell_text(c) for c in row])
                if len(rows) > MAX_ROWS:
                    raise FileError(f"The sheet has more than {MAX_ROWS:,} rows. Split it and try again.")
            if any(any(r) for r in rows):
                if len(book.worksheets) > 1:
                    notes.append(f'Read only the sheet "{sheet.title}" out of {len(book.worksheets)} sheets.')
                return rows
        return []
    finally:
        book.close()


def _find_header(rows: list[list[str]]) -> int:
    """Skip title rows: the header is the first wide row made mostly of words."""
    top = rows[:15]
    widest = max((sum(bool(c) for c in r) for r in top), default=0)
    for i, row in enumerate(top):
        filled = [c for c in row if c]
        wordy = sum(bool(re.search(r"[^\W\d_]", c)) for c in filled)
        if filled and len(filled) >= 0.6 * widest and wordy >= 0.7 * len(filled):
            return i
    raise FileError("No header row found. The first rows need column names.")


def parse(filename: str, data: bytes) -> Table:
    notes: list[str] = []
    ext = filename.lower().rsplit(".", 1)[-1]
    if ext in ("csv", "tsv", "txt"):
        rows = _read_csv(data)
    elif ext == "xlsx":
        rows = _read_xlsx(data, notes)
    else:
        raise FileError("Upload a .csv, .tsv or .xlsx file. For old .xls files, save them as .xlsx first.")
    for r in rows:  # Excel pads rows with blank cells on the right
        while r and not r[-1]:
            r.pop()
    if not any(any(r) for r in rows):
        raise FileError("The file is empty.")

    h = _find_header(rows)
    if h:
        notes.append(f"Skipped {h} row{'s' if h > 1 else ''} above the header.")
    numbered = [(n, r) for n, r in enumerate(rows[h + 1:], h + 2) if any(r)]
    body = [r for _, r in numbered]
    if not body:
        raise FileError("The file has column names but no data rows.")
    width = max(len(rows[h]), max(len(r) for r in body))
    if width > MAX_COLS:
        raise FileError(f"The file has more than {MAX_COLS} columns.")

    columns, seen = [], {}
    for c in range(width):
        header = rows[h][c] if c < len(rows[h]) else ""
        values = [r[c] for r in body if c < len(r) and r[c]]
        if not header and not values:
            continue
        header = header[:120] or f"Column {c + 1}"
        seen[header] = seen.get(header, 0) + 1
        if seen[header] > 1:
            header = f"{header} ({seen[header]})"
        columns.append(Column(c, header, values))
    return Table(columns, len(body), h + 1, notes, numbered)
