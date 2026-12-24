import io
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.config import settings
from app.main import app
from app.parsing import FileError, parse
from app.providers import mask
from app.rules import CHECKS, suggest

client = TestClient(app)
CSV = (
    "Sharma Traders - Sales Register\n\n"
    "Bill No,Dt,Party,Mob No,Kitna Liya,Maal,Amt\n"
    "B-101,05/04/2025,Gupta Stores,9876543210,10,Basmati Rice 5kg,\"4,500\"\n"
    "B-102,06/04/2025,Verma & Sons,+91 91234 56789,4,Toor Dal 1kg,640\n"
).encode()


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "cache_path", str(tmp_path / "cache.sqlite"))
    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.setattr(settings, "ollama_url", "http://127.0.0.1:9")


@pytest.fixture
def fake_ai(monkeypatch):
    """A local server that speaks both the Gemini and Ollama formats."""
    state = {"status": 200, "answer": {"mappings": []}, "requests": []}

    class Handler(BaseHTTPRequestHandler):
        def _send(self, body, status=200):
            out = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def do_GET(self):
            self._send({"models": [{"name": settings.ollama_model}]})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state["requests"].append({"path": self.path, "headers": dict(self.headers), "body": body})
            text = state["answer"] if isinstance(state["answer"], str) else json.dumps(state["answer"])
            if self.path == "/api/chat":
                reply = {"message": {"content": text}}
            else:
                reply = {"steps": [{"type": "thought"},
                                   {"type": "model_output", "content": [{"type": "text", "text": text}]}]}
            self._send(reply, state["status"])

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setattr(settings, "gemini_url", base + "/v1beta/interactions")
    monkeypatch.setattr(settings, "gemini_api_key", "test-key")
    monkeypatch.setattr(settings, "ollama_url", base)
    yield state
    server.shutdown()
    server.server_close()


def upload(data=CSV, name="sales.csv", provider="rules"):
    return client.post("/api/mappings", files={"file": (name, data)}, data={"provider": provider})


def rows(res):
    assert res.status_code == 200, res.text
    return {m["header"]: m for m in res.json()["mappings"]}


GOOD = {"mappings": [
    {"column_id": 4, "target": "quantity", "confidence": 0.99, "reason": "Hinglish for how many taken"},
    {"column_id": 5, "target": "product_name", "confidence": 0.9, "reason": "Maal means goods"}]}


# --- parsing ---
def test_skips_title_rows_and_keeps_quoted_commas():
    t = parse("a.csv", CSV)
    assert (t.header_row, t.row_count) == (2 + 1, 2)
    assert t.columns[-1].values == ["4,500", "640"]


def test_xlsx_types_blank_columns_and_duplicate_headers():
    wb = Workbook()
    wb.active.append(["Name", None, "Mobile", "Name"])
    wb.active.append(["Asha", None, 9876543210.0, "Rice"])
    wb.create_sheet("Other")
    buf = io.BytesIO()
    wb.save(buf)
    t = parse("a.xlsx", buf.getvalue())
    assert [c.header for c in t.columns] == ["Name", "Mobile", "Name (2)"]
    assert t.columns[1].values == ["9876543210"]
    assert "out of 2 sheets" in t.notes[0]


@pytest.mark.parametrize("name,data", [
    ("a.xls", b"x"), ("a.xlsx", b"not a zip"), ("a.csv", b""), ("a.csv", b"name,phone\n"),
    ("a.csv", b"1,2\n3,4\n"), ("a.csv", b"\x00\x01\x02"),
])
def test_bad_files_give_clear_errors(name, data):
    with pytest.raises(FileError):
        parse(name, data)
    assert upload(data, name).status_code == 422


def test_size_limit(monkeypatch):
    monkeypatch.setattr(settings, "max_upload_mb", 0)
    assert upload().status_code == 413


# --- rules ---
@pytest.mark.parametrize("kind,good,bad", [
    ("phone", "+91 98765 43210", "12345"), ("pincode", "122 001", "012345"),
    ("date", "5-Apr-25", "10"), ("date", "2025-04-05", "9876543210"),
    ("number", "Rs. 4,500/-", "B-101"), ("gstin", "27ABCDE1234F1Z5", "27ABCDE"), ("email", "a@b.in", "a@b"),
])
def test_value_checks(kind, good, bad):
    assert CHECKS[kind](good) and not CHECKS[kind](bad)


def test_header_that_disagrees_with_values_needs_review():
    assert suggest("Phone", ["Asha", "Ravi"]).confidence < 0.7


# --- mapping ---
def test_rules_map_clear_columns_and_leave_unclear_ones():
    res = upload()
    r = rows(res)
    assert r["Party"]["target"] == "customer_name" and r["Party"]["status"] == "ready"
    assert r["Mob No"]["target"] == "phone"
    assert r["Kitna Liya"]["status"] == "review" and r["Kitna Liya"]["target"] is None
    assert res.json()["missing_required"] == ["product_name", "quantity"]


def test_two_columns_cannot_share_a_field():
    r = rows(upload(b"Mobile,Phone No,Item\n9876543210,9123456789,Rice\n"))
    assert [r["Mobile"]["target"], r["Phone No"]["target"]].count("phone") == 1


@pytest.mark.parametrize("provider", ["gemini", "ollama"])
def test_ai_fills_only_unclear_columns_and_needs_approval(fake_ai, provider):
    fake_ai["answer"] = GOOD
    res = upload(provider=provider)
    r = rows(res)
    assert r["Kitna Liya"]["target"] == "quantity" and r["Kitna Liya"]["source"] == provider
    assert r["Kitna Liya"]["status"] == "review"  # even at 0.99 confidence
    assert r["Party"]["source"] == "rules"
    assert res.json()["missing_required"] == []
    assert res.json()["ai"]["columns_sent"] == 2


def test_gemini_request_format_and_masking(fake_ai):
    fake_ai["answer"] = GOOD
    data = b"Ref,Item\n98765 a@b.com,Rice\n12345 c@d.com,Dal\n"
    upload(data, provider="gemini")
    req = fake_ai["requests"][0]
    headers = {k.lower(): v for k, v in req["headers"].items()}
    assert headers["x-goog-api-key"] == "test-key"
    assert req["body"]["store"] is False
    assert req["body"]["response_format"]["mime_type"] == "application/json"
    assert "98765" not in req["body"]["input"] and "a@b.com" not in req["body"]["input"]
    assert mask("Ravi 98765 a@b.com") == "Ravi 99999 name@example.com"


def test_same_columns_use_the_cache(fake_ai):
    fake_ai["answer"] = GOOD
    upload(provider="gemini")
    second = upload(provider="gemini").json()
    assert len(fake_ai["requests"]) == 1
    assert second["ai"]["cached"] and second["ai"]["columns_sent"] == 0


@pytest.mark.parametrize("status,answer,message", [
    (429, GOOD, "free limit"), (500, GOOD, "error (500)"), (403, GOOD, "GEMINI_API_KEY"),
    (200, "not json", "valid JSON"), (200, {"mappings": "x"}, "no usable"),
])
def test_ai_failure_falls_back_to_rules(fake_ai, status, answer, message):
    fake_ai.update(status=status, answer=answer)
    res = upload(provider="gemini")
    assert message in res.json()["ai"]["error"]
    assert "test-key" not in res.text
    assert rows(res)["Party"]["target"] == "customer_name"


def test_invalid_ai_suggestions_are_dropped(fake_ai):
    fake_ai["answer"] = {"mappings": [
        {"column_id": 2, "target": "city", "confidence": 1, "reason": "overrides a rule"},
        {"column_id": 4, "target": "drop_table", "confidence": 1, "reason": ""},
        {"column_id": 99, "target": "city", "confidence": 1, "reason": ""},
        {"column_id": 5, "target": "product_name", "confidence": 7, "reason": "ok"}]}
    r = rows(upload(provider="gemini"))
    assert r["Party"]["target"] == "customer_name"
    assert r["Kitna Liya"]["target"] is None
    assert r["Maal"]["target"] == "product_name" and r["Maal"]["confidence"] == 1


def test_unavailable_provider_is_reported():
    assert "isn't set up" in upload(provider="gemini").json()["ai"]["error"]
    assert client.get("/api/config").json()["providers"]["ollama"]["available"] is False


def test_too_many_real_columns_is_rejected():
    wide = ",".join(f"col{i}" for i in range(101))
    with pytest.raises(FileError, match="more than 100 columns"):
        parse("a.csv", f"{wide}\n{wide}\n".encode())
