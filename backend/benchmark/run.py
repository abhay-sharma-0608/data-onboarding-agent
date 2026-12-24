"""Score column mapping on labelled files.  uv run python -m benchmark.run --provider rules"""
import argparse
import json
from pathlib import Path

from app.mapper import map_table
from app.parsing import Column, Table

p = argparse.ArgumentParser()
p.add_argument("--provider", choices=["rules", "gemini", "ollama"], default="rules")
provider = p.parse_args().provider

total = correct = ready = ready_wrong = 0
for case in json.loads((Path(__file__).parent / "cases.json").read_text("utf-8")):
    table = Table([Column(i, h, v) for i, (h, _, v) in enumerate(case["columns"])], 2, 1)
    result = map_table(table, provider)
    if result["ai"]["error"]:
        raise SystemExit(f'{case["name"]}: {result["ai"]["error"]}')
    wrong = []
    for (header, want, _), got in zip(case["columns"], result["mappings"]):
        ok = got["target"] == want
        total += 1
        correct += ok
        if got["status"] == "ready":
            ready += 1
            ready_wrong += not ok
        if not ok:
            wrong.append(f'{header}: got {got["target"]}, want {want}')
    print(f'{case["name"]}: {len(case["columns"]) - len(wrong)}/{len(case["columns"])}', *wrong, sep="\n    ")
print(f"\n{provider}: {correct}/{total} correct ({correct / total:.0%}). "
      f"{ready} auto-accepted, {ready_wrong} of those wrong.")
