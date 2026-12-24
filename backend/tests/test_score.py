"""Uses made-up files and answers only. Never point these tests at the real answer sheet."""
import csv

import pytest
from openpyxl import Workbook

from app.config import settings
from app.providers import Gemini, ProviderError
from benchmark import score

FILES = {
    "01-made-up-shop.csv": "Party,Mob No,Maal,Kitna,Remarks\nAsha Stores,9876543210,Rice,2,urgent\nOm Traders,9123456789,Dal,5,call\n",
    "12-made-up-bills.csv": "Invoice No,Zzz\nA1,x\nA2,y\n",
}
RIGHT = {"01-made-up-shop.csv": ["customer_name", "phone", "product_name", "quantity", "none"],
         "12-made-up-bills.csv": ["order_id", "unsure"]}


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "cache_path", str(tmp_path / "cache.sqlite"))
    calls = []

    def ask(self, prompt, schema):
        calls.append(prompt)
        if "Maal" not in prompt:
            return {"mappings": [{"column_id": 1, "target": "none", "confidence": 1, "reason": ""}]}
        return {"mappings": [  # right, right, and one wrong guess for Remarks
            {"column_id": 2, "target": "product_name", "confidence": 0.9, "reason": ""},
            {"column_id": 3, "target": "quantity", "confidence": 0.9, "reason": ""},
            {"column_id": 4, "target": "payment_status", "confidence": 0.9, "reason": ""}]}

    monkeypatch.setattr(Gemini, "available", lambda self: True)
    monkeypatch.setattr(Gemini, "ask", ask)
    for name, text in FILES.items():
        (tmp_path / name).write_text(text, "utf-8")

    def go(answers=RIGHT, *extra):
        book = Workbook()
        sheet = book.active
        sheet.title = "Answers"
        sheet.append(["File", "Column no.", "Column name", "S1", "S2", "S3", "Correct field", "Notes"])
        for name, given in answers.items():
            for i, (header, a) in enumerate(zip(FILES[name].split("\n")[0].split(","), given), 1):
                sheet.append([name, i, header, "", "", "", a, None])
        book.save(tmp_path / "a.xlsx")
        return score.main([str(tmp_path / "a.xlsx"), "--data", str(tmp_path), "--delay", "0",
                           "--out", str(tmp_path / "r.csv"), *extra])

    go.calls, go.dir = calls, tmp_path
    return go


def test_scores_by_hand_count(setup, capsys):
    assert setup() == 0
    out = capsys.readouterr().out
    rules, gemini = out.split("All files")[1].split("Sales and order")[0].split("Rules + Gemini")
    # 6 scored columns. Rules: party, phone, remarks(none), invoice right; maal and kitna missed.
    assert "All columns correct:         4/6 (67%)" in rules and "Real fields matched:         3/5 (60%)" in rules
    # Gemini fixes both but wrongly fills in Remarks.
    assert "All columns correct:         5/6 (83%)" in gemini and "Real fields matched:         5/5 (100%)" in gemini
    assert "Extra columns left alone:    0/1 (0%)" in gemini and "but wrong: 0/3 (0%)" in gemini
    assert 'every time: 1/6 (17%)' in gemini and '1 "unsure"' in out
    assert "Purchase and payment files (1 files)" in out


def test_saves_every_column_with_marks(setup):
    setup()
    rows = list(csv.reader(open(setup.dir / "r.csv", encoding="utf-8-sig")))
    assert len(rows) == 8
    assert rows[5] == ["01-made-up-shop.csv", "Remarks", "none", "none", "payment_status", "yes", "NO"]
    assert rows[7][-2:] == ["", ""]  # unsure is not marked


@pytest.mark.parametrize("change,message", [
    ("", "1 columns have no answer"), ("phnoe", "not in the list"), ("phone", "used 2 times")])
def test_unfinished_or_wrong_sheets_are_refused_before_matching(setup, capsys, monkeypatch, change, message):
    monkeypatch.setattr(score, "map_table", lambda *a: pytest.fail("matched before the sheet was ready"))
    bad = {**RIGHT, "01-made-up-shop.csv": [change, "phone", "product_name", "quantity", "none"]}
    assert setup(bad) == 1
    printed = capsys.readouterr()
    assert message in printed.err and not printed.out
    assert not (setup.dir / "r.csv").exists()


def test_changed_file_is_refused(setup, capsys, monkeypatch):
    monkeypatch.setitem(FILES, "12-made-up-bills.csv", "Invoice No,Other\nA1,x\n")
    assert setup() == 1
    assert "no longer match" in capsys.readouterr().err


def test_limit_gives_no_score_then_resumes(setup, capsys, monkeypatch):
    working = Gemini.ask

    def limited(self, prompt, schema):
        if "Maal" in prompt:
            return working(self, prompt, schema)
        raise ProviderError("Gemini's free limit is used up for now.")

    monkeypatch.setattr(Gemini, "ask", limited)
    assert setup() == 2
    printed = capsys.readouterr()
    assert "Stopped at file 2 of 2" in printed.err and "correct" not in printed.out
    monkeypatch.setattr(Gemini, "ask", working)
    assert setup() == 0
    assert len(setup.calls) == 2  # the first file came from the cache


def test_rules_only_makes_no_ai_requests(setup):
    assert setup(RIGHT, "--provider", "rules") == 0
    assert setup.calls == []
