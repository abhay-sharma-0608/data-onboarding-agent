"""Score rules and Gemini against the answers a person filled in.

    uv run python -m benchmark.score ../../answers.xlsx

Nothing is matched until the sheet is complete, so the app's guesses can't leak into the answers.
If Gemini's free limit runs out, run it again later: finished files are remembered.
"""
import argparse
import csv
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

from openpyxl import load_workbook

from app.mapper import map_table
from app.parsing import parse
from app.schema import BY_NAME

DATA = Path(__file__).resolve().parents[2] / "data"
# Files that record purchases or payments rather than sales. Scored separately as well.
PAYMENTS = {"12", "13", "14", "15", "16", "17", "18", "19", "20", "23", "25", "26", "28"}


class SheetError(ValueError):
    """Something in the answer sheet has to be fixed first."""


def read_answers(sheet: Path) -> dict[str, dict[int, tuple[str, str]]]:
    """{file: {column number: (column name, answer)}}"""
    book = load_workbook(sheet, read_only=True, data_only=True)
    out: dict = defaultdict(dict)
    blank, problems = 0, []
    for file, number, header, *_, answer, _notes in book["Answers"].iter_rows(min_row=2, max_col=8, values_only=True):
        if not file:
            continue
        answer = str(answer or "").strip()
        if not answer:
            blank += 1
        elif answer not in BY_NAME and answer not in ("none", "unsure"):
            problems.append(f'{file}, column {number}: "{answer}" is not in the list')
        out[file][int(number)] = (str(header), answer)
    book.close()
    if blank:
        raise SheetError(f"{blank} columns have no answer yet. Fill in every yellow cell first.")
    for file, cols in out.items():
        for field, n in Counter(a for _, a in cols.values()).items():
            if field in BY_NAME and n > 1:
                problems.append(f"{file}: {field} is used {n} times")
    if problems:
        raise SheetError("Fix these answers first:\n  " + "\n  ".join(problems[:20]))
    if not out:
        raise SheetError("The Answers sheet is empty.")
    return out


def load_tables(answers: dict, data: Path) -> dict:
    tables = {}
    for file, cols in answers.items():
        path = data / Path(file).name
        if not path.is_file():
            raise SheetError(f"{file} is missing from {data}.")
        tables[file] = parse(file, path.read_bytes())
        if {c.id + 1: c.header for c in tables[file].columns} != {n: h for n, (h, _) in cols.items()}:
            raise SheetError(f"The columns listed for {file} no longer match the file.")
    return tables


def run(tables: dict, answers: dict, provider: str, delay: float) -> list[dict]:
    rows = []
    for i, (file, table) in enumerate(tables.items(), 1):
        result = map_table(table, provider)
        if result["ai"]["error"]:
            raise RuntimeError(f'Stopped at file {i} of {len(tables)}. {result["ai"]["error"].split(" Showing")[0]}')
        for m in result["mappings"]:
            rows.append({"file": file, "column": m["header"], "answer": answers[file][m["column_id"] + 1][1],
                         "guess": m["target"] or "none", "auto": m["status"] == "ready"})
        if provider != "rules":
            print(f"  {provider}: file {i} of {len(tables)}", file=sys.stderr)
            if result["ai"]["columns_sent"] and i < len(tables):
                time.sleep(delay)  # stay under the free per-minute limit
    return rows


def score(rows: list[dict]) -> dict:
    rows = [r for r in rows if r["answer"] != "unsure"]
    fields = [r for r in rows if r["answer"] != "none"]
    nones = [r for r in rows if r["answer"] == "none"]
    auto = [r for r in rows if r["auto"]]
    right = lambda rs: sum(r["guess"] == r["answer"] for r in rs)  # noqa: E731
    return {"all": (right(rows), len(rows)), "fields": (right(fields), len(fields)),
            "none": (right(nones), len(nones)), "auto_wrong": (len(auto) - right(auto), len(auto))}


def pct(pair: tuple[int, int]) -> str:
    return f"{pair[0]}/{pair[1]} ({pair[0] / pair[1]:.0%})" if pair[1] else "no columns"


def report(results: dict[str, list[dict]]) -> str:
    base = next(iter(results.values()))
    groups = {"All files": lambda f: True,
              "Sales and order files": lambda f: f[:2] not in PAYMENTS,
              "Purchase and payment files": lambda f: f[:2] in PAYMENTS}
    lines = [f'Left out of the score: {sum(r["answer"] == "unsure" for r in base)} "unsure" columns.']
    for title, keep in groups.items():
        files = {r["file"] for r in base if keep(r["file"])}
        if not files:
            continue
        lines += ["", f"{title} ({len(files)} files)"]
        for name, rows in results.items():
            s = score([r for r in rows if r["file"] in files])
            lines += [f"  {name}", f'    All columns correct:         {pct(s["all"])}',
                      f'    Real fields matched:         {pct(s["fields"])}',
                      f'    Extra columns left alone:    {pct(s["none"])}',
                      f'    Accepted by rules but wrong: {pct(s["auto_wrong"])}']
        n = s["none"][1], s["all"][1]
        lines.append(f"  For comparison, answering \"none\" every time: {pct(n)}")
    return "\n".join(lines)


def save(results: dict[str, list[dict]], path: Path) -> None:
    names = list(results)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["file", "column", "answer", *names, *(f"{n}: correct" for n in names)])
        for group in zip(*results.values()):
            r = group[0]
            marks = ["" if r["answer"] == "unsure" else "yes" if g["guess"] == g["answer"] else "NO" for g in group]
            w.writerow([r["file"], r["column"], r["answer"], *(g["guess"] for g in group), *marks])


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Score rules and Gemini against a finished answer sheet.")
    p.add_argument("sheet", type=Path)
    p.add_argument("--data", type=Path, default=DATA)
    p.add_argument("--provider", choices=["gemini", "ollama", "rules"], default="gemini", help="compared with rules")
    p.add_argument("--delay", type=float, default=6, help="seconds between AI requests")
    p.add_argument("--out", type=Path, default=Path("results.csv"))
    a = p.parse_args(argv)
    try:
        answers = read_answers(a.sheet)
        tables = load_tables(answers, a.data)
        results = {"Rules alone": run(tables, answers, "rules", 0)}
        if a.provider != "rules":
            results[f"Rules + {a.provider.title()}"] = run(tables, answers, a.provider, a.delay)
    except (SheetError, FileNotFoundError) as e:
        print(e, file=sys.stderr)
        return 1
    except RuntimeError as e:
        print(f"{e}\nNo score yet. Run the same command later to carry on.", file=sys.stderr)
        return 2
    print(report(results))
    save(results, a.out)
    print(f"\nEvery column is listed in {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
