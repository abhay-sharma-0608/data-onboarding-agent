"""Find problems in the rows once a person has approved the columns. Nothing is changed or removed."""
import re
from collections import Counter

from .parsing import Table
from .schema import BY_NAME, FIELDS

MAX_ISSUES = 1000
BLANKS = {"", "-", "--", "n/a", "na", "nil", "null", "none", "#n/a"}


class MappingError(ValueError):
    pass


def is_blank(value: str) -> bool:
    return value.strip().lower() in BLANKS


def phone_problem(value: str) -> tuple[str, str] | None:
    """(severity, message) for an Indian mobile number, or None if it is fine."""
    if re.fullmatch(r"\d(?:\.\d+)?e\+?\d+", value, re.I):
        return "error", "Excel shortened this number, so digits are lost. Get the original."
    if re.search(r"[a-z]", value, re.I):
        return "error", "Contains letters."
    parts = [p for p in re.split(r"[/,;|]", value) if len(re.sub(r"\D", "", p)) >= 10]
    if len(parts) > 1:
        return "error", "Contains more than one number."
    digits = re.sub(r"\D", "", value)
    if value.strip().startswith("+") and not digits.startswith("91"):
        return "warning", "Not an Indian number."
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
        if digits[0] in "12345":
            return "warning", "Looks like a landline, not a mobile number."
    if len(digits) != 10:
        return "error", f"Has {len(digits)} digits; a mobile number has 10."
    if digits[0] not in "6789":
        return "error", "Indian mobile numbers start with 6, 7, 8 or 9."
    if len(set(digits)) == 1:
        return "error", "Looks like a placeholder, not a real number."
    return None


def _same(field: str, value: str) -> str:
    """Compare values ignoring case, spacing and phone formatting."""
    if is_blank(value):
        return ""
    if field == "phone":
        return re.sub(r"\D", "", value)[-10:]
    return " ".join(value.casefold().split())


def read_records(table: Table, mapping: dict[int, str]) -> list[tuple[int, dict[str, str]]]:
    return [(n, {f: cells[c] if c < len(cells) else "" for c, f in mapping.items()}) for n, cells in table.rows]


def check_table(table: Table, mapping: dict[int, str]) -> dict:
    columns = {c.id: c.header for c in table.columns}
    if not mapping or any(c not in columns or not isinstance(f, str) or f not in BY_NAME for c, f in mapping.items()):
        raise MappingError("The mapping has a column or field that doesn't exist.")
    if len(set(mapping.values())) != len(mapping):
        raise MappingError("Two columns use the same field.")
    absent = [f.name for f in FIELDS if f.required and f.name not in mapping.values()]
    if absent:
        raise MappingError("Match these required fields first: " + ", ".join(absent) + ".")

    where = {f: c for c, f in mapping.items()}
    issues: list[dict] = []

    def add(row: int, kind: str, severity: str, field: str | None, value: str, message: str) -> None:
        issues.append({"row": row, "kind": kind, "severity": severity, "field": field,
                       "column": columns[where[field]] if field else None, "value": value[:80], "message": message})

    seen_rows: dict[tuple, int] = {}
    seen_orders: dict[tuple, int] = {}
    for number, record in read_records(table, mapping):
        for f, value in record.items():
            if is_blank(value):
                required = BY_NAME[f].required
                add(number, "missing", "error" if required else "warning", f, value,
                    "This field is required." if required else "No value.")
            elif f == "phone" and (problem := phone_problem(value)):
                add(number, "phone", problem[0], f, value, problem[1])

        same = {f: _same(f, v) for f, v in record.items()}
        whole = tuple(sorted(same.items()))
        if not any(same.values()):
            continue
        if whole in seen_rows:
            add(number, "duplicate", "warning", None, "", f"Same as row {seen_rows[whole]}.")
            continue
        seen_rows[whole] = number
        # An order can have many lines, so the same order ID is only suspicious for the same product.
        if same.get("order_id"):
            key = (same["order_id"], same["product_name"])
            first = seen_orders.setdefault(key, number)
            if first != number:
                add(number, "duplicate", "warning", "order_id", record["order_id"],
                    f"Same order and product as row {first}, but other details differ.")

    # Rows with an error or a possible duplicate wait for a person. Without a required value they can't go in at all.
    held = {i["row"]: False for i in issues if i["severity"] == "error" or i["kind"] == "duplicate"}
    held |= {i["row"]: True for i in issues if i["kind"] == "missing" and i["severity"] == "error"}

    return {
        "held": [{"row": r, "blocked": b} for r, b in sorted(held.items())],
        "row_count": len(table.rows),
        "rows_with_errors": len({i["row"] for i in issues if i["severity"] == "error"}),
        "rows_with_warnings_only": len({i["row"] for i in issues} - {i["row"] for i in issues if i["severity"] == "error"}),
        "counts": {k: Counter(i["kind"] for i in issues)[k] for k in ("phone", "duplicate", "missing")},
        "total_issues": len(issues),
        "issues": issues[:MAX_ISSUES],
    }
