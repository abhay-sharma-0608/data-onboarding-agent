"""Free, predictable matching. Runs before any AI and handles the obvious columns."""
import re
from dataclasses import dataclass

from rapidfuzz import fuzz

from .schema import FIELDS

MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
DATE = re.compile(
    rf"^(?:\d{{4}}[-/.]\d{{1,2}}[-/.]\d{{1,2}}|\d{{1,2}}[-/.]\d{{1,2}}[-/.]\d{{2,4}}"
    rf"|\d{{1,2}}(?:st|nd|rd|th)?[-\s]{MONTH}[-\s,]*\d{{2,4}}|{MONTH}\s\d{{1,2}},?\s\d{{2,4}})(?:[ T].*)?$", re.I)
NUMBER = re.compile(r"^(?:rs\.?|inr|₹)?\s*-?\d[\d,]*(?:\.\d+)?\s*(?:/-|[a-z]{1,6}\.?)?$", re.I)


def _phone(v: str) -> bool:
    if re.search(r"[a-z]", v, re.I):
        return False
    return bool(re.fullmatch(r"(?:0|91)?[6-9]\d{9}", re.sub(r"\D", "", v)))


CHECKS = {
    "email": lambda v: bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", v, re.I)),
    "gstin": lambda v: bool(re.fullmatch(r"\d{2}[A-Z]{5}\d{4}[A-Z][A-Z\d]Z[A-Z\d]", v, re.I)),
    "phone": _phone,
    "pincode": lambda v: bool(re.fullmatch(r"[1-9]\d{2}\s?\d{3}", v)),
    "date": lambda v: bool(DATE.match(v)),
    "number": lambda v: bool(NUMBER.match(v)),
}
# Patterns distinctive enough to suggest a field when the header is no help.
VALUE_ONLY = {"gstin": 0.9, "email": 0.9, "phone": 0.75}


@dataclass
class Suggestion:
    target: str | None
    confidence: float
    reason: str


def normalise(header: str) -> str:
    header = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", header)
    return " ".join(re.sub(r"[\W_]+", " ", header).lower().split())


def match_ratio(kind: str, values: list[str]) -> float:
    checked = values[:200]
    return sum(map(CHECKS[kind], checked)) / len(checked) if checked else 0.0


def suggest(header: str, values: list[str]) -> Suggestion:
    key = normalise(header)
    best, score, alias_hit = None, 0.0, ""
    for f in FIELDS:
        for alias in (normalise(f.name), *f.aliases):
            s = 100.0 if key == alias else min(99.0, fuzz.token_sort_ratio(key, alias))
            if s > score:
                best, score, alias_hit = f, s, alias

    if best and score >= 80:
        if score == 100:
            conf, reason = 0.97, "The column name is a known match."
        else:
            conf, reason = (0.88 if score >= 92 else 0.7), f'The column name is close to "{alias_hit}".'
        if not values:
            return Suggestion(best.name, min(conf, 0.6), reason + " The column has no values to check.")
        if best.kind in CHECKS:
            ratio = match_ratio(best.kind, values)
            if ratio < 0.5:
                conf, reason = 0.4, reason + f" But most values don't look like a {best.kind}."
            elif ratio < 0.8:
                conf, reason = min(conf, 0.75), reason + f" Only {ratio:.0%} of values look like a {best.kind}."
        if conf >= 0.7:
            return Suggestion(best.name, conf, reason)
        fallback = Suggestion(best.name, conf, reason)
    else:
        fallback = Suggestion(None, 0.0, "No rule matched this column.")

    for f in FIELDS:
        if f.kind in VALUE_ONLY and values and match_ratio(f.kind, values) >= 0.8:
            return Suggestion(f.name, VALUE_ONLY[f.kind], f"The values look like a {f.kind}.")
    return fallback
