import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app import storage
from app.config import settings
from app.main import app

client = TestClient(app)
MAP = {0: "order_id", 1: "order_date", 2: "customer_name", 3: "phone", 4: "product_name", 5: "quantity", 6: "total_amount"}
FILE = """Bill,Date,Party,Mob,Item,Qty,Amt
A1,05/04/2025,Asha,+91 98765 43210,Rice,2,"4,500"
A2,05/04/2025,Om,123,Dal,1,Rs. 90/-
A1,05/04/2025,Asha,9876543210,Rice,2,"4,500"
A3,05/04/2025,,9876543210,Tea,1,50
A4,05/04/2025,Ravi,N/A,Salt,3 kg,20.5
"""  # rows: 2 fine, 3 bad phone, 4 duplicate, 5 no customer (blocked), 6 fine (optional phone missing)


@pytest.fixture(autouse=True)
def database(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "database_path", str(tmp_path / "test.sqlite"))


def send(text=FILE, include="[]", mapping=MAP, **kw):
    return client.post("/api/imports", files={"file": ("a.csv", text.encode())},
                       data={"mapping": json.dumps(mapping), "include_rows": include}, **kw)


def stored(columns="source_row"):
    with storage._db() as db:
        return [tuple(r) for r in db.execute(f"SELECT {columns} FROM orders ORDER BY id")]


def test_held_rows_are_left_out_by_default():
    res = send()
    assert res.status_code == 201 and res.json() == {"id": 1, "row_count": 2, "skipped_count": 3}
    assert stored() == [(2,), (6,)]


def test_chosen_rows_go_in_but_blocked_rows_never_do():
    assert send(include="[3, 4]").json()["row_count"] == 4
    client.post("/api/imports/1/undo")
    for bad in ("[5]", "[2]", "[99]", "[true]", '["3"]', "{}", "x"):
        assert send(include=bad).status_code == 422, bad
    assert stored() == []


def test_values_are_tidied_only_when_certain():
    send(include="[3]")
    assert stored("phone, quantity, total_amount, order_date") == [
        ("9876543210", 2, 4500, "05/04/2025"), ("123", 1, 90, "05/04/2025"), (None, "3 kg", 20.5, "05/04/2025")]
    assert storage.clean("quantity", "1,5") == "1,5"  # could mean 1.5, so it stays as written
    assert storage.clean("total_amount", "1,20,000") == 120000


def test_undo_removes_only_that_import_and_allows_a_new_one():
    send()
    other = send(FILE.replace("Asha", "Neha"))
    assert client.post("/api/imports/1/undo").json() == {"id": 1, "removed": 2}
    assert stored("DISTINCT import_id") == [(other.json()["id"],)]
    past = client.get("/api/imports").json()
    assert past["total_rows"] == 2 and [bool(i["undone_at"]) for i in past["imports"]] == [False, True]
    assert client.post("/api/imports/1/undo").status_code == 409
    assert client.post("/api/imports/99/undo").status_code == 409
    assert send().status_code == 201


def test_same_file_cannot_be_imported_twice():
    send()
    res = send(include="[3]")
    assert res.status_code == 409 and "already imported" in res.json()["detail"]
    assert len(stored()) == 2


def test_a_failure_half_way_leaves_nothing_behind(monkeypatch):
    calls = []

    def breaks(field, value):
        calls.append(field)
        if len(calls) > 20:
            raise RuntimeError("disk problem")
        return value

    monkeypatch.setattr(storage, "clean", breaks)
    with pytest.raises(RuntimeError):
        send()
    assert client.get("/api/imports").json() == {"total_rows": 0, "imports": []}


def test_a_failed_undo_keeps_the_rows():
    send()
    with storage._db() as db:
        db.execute("CREATE TRIGGER stop BEFORE DELETE ON orders BEGIN SELECT RAISE(ABORT, 'no'); END")
    with pytest.raises(sqlite3.IntegrityError):
        client.post("/api/imports/1/undo")
    past = client.get("/api/imports").json()
    assert past["total_rows"] == 2 and past["imports"][0]["undone_at"] is None


def test_other_websites_cannot_change_the_database():
    assert send(headers={"Origin": "https://evil.example"}).status_code == 403
    assert send(headers={"Origin": "http://localhost:3000"}).status_code == 201
    assert client.post("/api/imports/1/undo", headers={"Origin": "https://evil.example"}).status_code == 403


def test_hostile_text_is_stored_as_plain_text():
    text = FILE.replace("Ravi", "'); DROP TABLE orders;--")
    assert send(text).status_code == 201
    assert stored("customer_name")[1] == ("'); DROP TABLE orders;--",)


def test_nothing_to_import():
    assert send("Bill,Date,Party,Mob,Item,Qty,Amt\nA1,1/1/25,,1,Rice,2,3\n").status_code == 422
    assert client.get("/api/imports").json()["imports"] == []


def test_online_demo_stores_nothing(monkeypatch):
    monkeypatch.setattr(settings, "vercel", True)
    monkeypatch.setattr(storage, "_db", lambda: pytest.fail("the demo opened the database"))
    res = send(headers={"Origin": "https://demo.vercel.app"})
    assert res.status_code == 201
    assert (res.json()["row_count"], res.json()["skipped_count"]) == (2, 3)
    assert send(include="[5]").status_code == 422  # rows that can't be imported are still refused
    assert client.get("/api/imports").json() == {"total_rows": 0, "imports": []}
    assert client.post("/api/imports/1/undo").status_code == 404
    assert client.get("/api/config").json()["demo"] is True
