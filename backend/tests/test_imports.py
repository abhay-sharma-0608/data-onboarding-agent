import json
import os
import sqlite3
import threading

import pytest
import turso_stand_in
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
    monkeypatch.setattr(settings, "turso_database_url", "")
    if os.environ.get("TEST_TURSO"):  # run every test through the online database's code
        use_turso(tmp_path, monkeypatch)


def use_turso(tmp_path, monkeypatch):
    server = turso_stand_in.start(str(tmp_path / "online.sqlite"))
    monkeypatch.setattr(settings, "turso_database_url", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setattr(settings, "turso_auth_token", "test-token")
    return server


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
    if os.environ.get("TEST_TURSO"):
        assert client.post("/api/imports/1/undo").status_code == 503
    else:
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
    monkeypatch.setattr(settings, "turso_database_url", "")
    monkeypatch.setattr(storage, "_db", lambda: pytest.fail("the demo opened the database"))
    res = send(headers={"Origin": "https://demo.vercel.app"})
    assert res.status_code == 201
    assert (res.json()["row_count"], res.json()["skipped_count"]) == (2, 3)
    assert send(include="[5]").status_code == 422  # rows that can't be imported are still refused
    assert client.get("/api/imports").json() == {"total_rows": 0, "imports": []}
    assert client.post("/api/imports/1/undo").status_code == 404
    assert client.get("/api/config").json()["demo"] is True


# --- online, with a database

@pytest.fixture
def online(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "vercel", True)
    return use_turso(tmp_path, monkeypatch)


def visitor(address="9.9.9.9"):
    return TestClient(app, base_url="https://demo.vercel.app", headers={"x-vercel-forwarded-for": address})


def put(who, text=FILE, **kw):
    return who.post("/api/imports", files={"file": ("a.csv", text.encode())}, data={"mapping": json.dumps(MAP), "include_rows": "[]"}, **kw)


def test_online_each_browser_has_its_own_imports(online):
    a, b = visitor(), visitor()
    res = put(a)
    cookie = res.headers["set-cookie"].lower()
    assert res.status_code == 201 and all(w in cookie for w in ("httponly", "secure", "samesite=strict"))
    number = res.json()["id"]
    assert a.get("/api/imports").json()["total_rows"] == 2
    assert b.get("/api/imports").json() == {"total_rows": 0, "imports": []}
    assert b.post(f"/api/imports/{number}/undo").status_code == 409
    assert put(b).status_code == 201  # the same file is fine for someone else
    assert b.post(f"/api/imports/{number}/undo").status_code == 409
    assert put(a).status_code == 409
    assert a.post(f"/api/imports/{number}/undo").json()["removed"] == 2
    assert a.get("/api/imports").json()["total_rows"] == 0 and b.get("/api/imports").json()["total_rows"] == 2
    assert online.streams == {}  # no connection is left open
    assert a.get("/api/config").json()["demo"] is False


def test_online_imports_are_erased_after_a_day(online):
    a = visitor()
    put(a)
    with storage._db() as db:
        db.execute("UPDATE imports SET created_at = '2020-01-01T00:00:00+00:00'")
    assert put(visitor(), FILE.replace("Asha", "Neha")).status_code == 201
    assert a.get("/api/imports").json() == {"total_rows": 0, "imports": []}
    with storage._db() as db:
        assert db.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 2


def test_local_imports_are_never_erased():
    send()
    with storage._db() as db:
        db.execute("UPDATE imports SET created_at = '2020-01-01T00:00:00+00:00'")
    assert client.get("/api/imports").json()["total_rows"] == 2


def test_online_limits(online, monkeypatch):
    monkeypatch.setattr(settings, "visitor_imports", 2)
    monkeypatch.setattr(settings, "network_imports", 3)
    text = lambda n: FILE.replace("Asha", f"Name{n}")
    a = visitor()
    first = put(a, text(1)).json()["id"]
    a.post(f"/api/imports/{first}/undo")  # undoing doesn't give an import back
    assert [put(a, text(n)).status_code for n in (2, 3)] == [201, 429]
    assert [put(visitor(), text(4)).status_code for _ in range(2)] == [201, 429]  # clearing cookies
    assert put(visitor("8.8.8.8")).status_code == 201
    monkeypatch.setattr(settings, "daily_rows", 9)
    assert "limit for today" in put(visitor("7.7.7.7")).json()["detail"]
    monkeypatch.setattr(settings, "max_import_rows", 1)
    assert "up to 1 rows" in put(visitor("6.6.6.6")).json()["detail"]


def test_online_limit_holds_when_sent_at_the_same_moment(online, monkeypatch):
    a = visitor()
    put(a)
    monkeypatch.setattr(settings, "visitor_imports", 3)
    codes = []
    threads = [threading.Thread(target=lambda n=n: codes.append(put(a, FILE.replace("Asha", f"N{n}")).status_code)) for n in range(6)]
    [t.start() for t in threads], [t.join() for t in threads]
    assert sorted(codes) == [201] * 2 + [429] * 4


def test_a_large_file_is_stored_whole(online):
    head = FILE.splitlines()[0]
    text = head + "\n" + "\n".join(f"B{n},05/04/2025,Asha,{9000000000 + n},Rice,{n},1.5" for n in range(1, 1301))
    a = visitor()
    assert put(a, text).json()["row_count"] == 1300
    with storage._db() as db:
        assert tuple(db.execute("SELECT COUNT(*), SUM(quantity), SUM(total_amount), MAX(source_row) FROM orders").fetchone()) == (1300, 845650, 1950.0, 1301)


def test_database_down_is_a_clear_message(monkeypatch):
    monkeypatch.setattr(settings, "turso_database_url", "http://127.0.0.1:9")
    assert client.get("/api/imports").status_code == 503 and client.get("/api/config").status_code == 200


def test_a_database_from_the_older_version_still_works(monkeypatch):
    monkeypatch.setattr(settings, "turso_database_url", "")
    old = sqlite3.connect(settings.database_path)
    old.execute("""CREATE TABLE imports (id INTEGER PRIMARY KEY AUTOINCREMENT, filename TEXT NOT NULL, file_hash TEXT NOT NULL,
        mapping TEXT NOT NULL, row_count INTEGER NOT NULL, skipped_count INTEGER NOT NULL, created_at TEXT NOT NULL, undone_at TEXT)""")
    old.execute("CREATE UNIQUE INDEX one_active_import ON imports (file_hash) WHERE undone_at IS NULL")
    old.execute("INSERT INTO imports VALUES (1, 'old.csv', 'x', '{}', 0, 0, '2026-01-01T00:00:00+00:00', NULL)")
    old.commit()
    old.close()
    assert send().status_code == 201 and send().status_code == 409
    assert [i["filename"] for i in client.get("/api/imports").json()["imports"]] == ["a.csv", "old.csv"]
