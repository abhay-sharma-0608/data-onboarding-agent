import json

import pytest
from fastapi.testclient import TestClient

from app.checks import phone_problem
from app.main import app

client = TestClient(app)
HEAD = "Shop register\n\nBill,Date,Party,Mob,Item,Qty\n"
MAP = {0: "order_id", 1: "order_date", 2: "customer_name", 3: "phone", 4: "product_name", 5: "quantity"}


def check(body, mapping=MAP, name="a.csv"):
    text = mapping if isinstance(mapping, str) else json.dumps(mapping)
    return client.post("/api/checks", files={"file": (name, (HEAD + body).encode())}, data={"mapping": text})


def found(res):
    assert res.status_code == 200, res.text
    return [(i["row"], i["kind"], i["severity"], i["field"]) for i in res.json()["issues"]]


@pytest.mark.parametrize("value", ["9876543210", "+91 98765 43210", "098765-43210", "919876543210", "(+91) 98765.43210"])
def test_good_phones(value):
    assert phone_problem(value) is None


@pytest.mark.parametrize("value,severity,message", [
    ("98765432", "error", "8 digits"), ("987654321012", "error", "12 digits"), ("1234567890", "error", "start with"),
    ("9999999999", "error", "placeholder"), ("9.87654E+09", "error", "Excel"), ("call Ravi", "error", "letters"),
    ("9876543210/9123456789", "error", "more than one"), ("0124-4567890", "warning", "landline"),
    ("+1 862 817 0124", "warning", "Not an Indian"),
])
def test_bad_phones(value, severity, message):
    got = phone_problem(value)
    assert got and got[0] == severity and message in got[1]


def test_clean_rows_have_no_issues():
    res = check("A1,1/4/25,Asha,9876543210,Rice,2\nA1,1/4/25,Asha,9876543210,Dal,1\n")  # two lines of one order
    assert found(res) == [] and res.json()["row_count"] == 2


def test_missing_values_and_row_numbers_match_the_file():
    # The title, blank line and blank row in the middle must not shift the numbers.
    res = check("A1,1/4/25,Asha,,Rice,2\n,,,,,\nA2,1/4/25,N/A,9876543210,Rice\n")
    assert found(res) == [(4, "missing", "warning", "phone"), (6, "missing", "error", "customer_name"),
                          (6, "missing", "error", "quantity")]
    body = res.json()
    assert (body["rows_with_errors"], body["rows_with_warnings_only"]) == (1, 1)
    assert body["counts"] == {"phone": 0, "duplicate": 0, "missing": 3}


def test_duplicates_ignore_formatting():
    res = check("A1,1/4/25,Asha Devi,9876543210,Rice,2\na1,1/4/25,asha  devi,+91 98765 43210,RICE,2\n"
                "A1,1/4/25,Asha Devi,9876543210,Rice,5\n")
    assert found(res) == [(5, "duplicate", "warning", None), (6, "duplicate", "warning", "order_id")]
    assert "row 4" in res.json()["issues"][0]["message"] and "differ" in res.json()["issues"][1]["message"]


def test_unmapped_columns_are_ignored_for_missing_but_order_id_is_optional():
    mapping = {k: v for k, v in MAP.items() if v not in ("order_id", "phone")}
    assert found(check(",1/4/25,Asha,bad,Rice,2\n", mapping)) == []


@pytest.mark.parametrize("mapping,message", [
    ("nope", "could not be read"), ("[1]", "could not be read"), ({0: "drop_table"}, "doesn't exist"),
    ({99: "phone"}, "doesn't exist"), ({0: ["phone"]}, "doesn't exist"), ({}, "doesn't exist"),
    ({**MAP, 0: "phone"}, "same field"), ({0: "order_id"}, "required fields first"),
])
def test_bad_mappings_are_refused(mapping, message):
    res = check("A1,1/4/25,Asha,9876543210,Rice,2\n", mapping)
    assert res.status_code == 422 and message in res.json()["detail"]


def test_long_issue_lists_are_cut_but_counted():
    body = check("".join(f"A{i},1/4/25,Asha,123,Rice,2\n" for i in range(1200))).json()
    assert len(body["issues"]) == 1000 and body["total_issues"] == 1200 == body["counts"]["phone"]
