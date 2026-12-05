"""The JSON API end to end, on the q3 run. Decisions go to a temp file, never the real one."""
import json

import pytest
from fastapi.testclient import TestClient

import api

RUN = "q3"


@pytest.fixture(scope="module")
def client():
    # No `with`: the startup warm-up thread is not started; the run is built once on first use.
    return TestClient(api.app)


@pytest.fixture(scope="module")
def flags(client):
    response = client.get(f"/api/run/{RUN}/flags")
    assert response.status_code == 200
    return response.json()


@pytest.fixture
def temp_files(tmp_path, monkeypatch):
    decisions, history = tmp_path / "decisions.json", tmp_path / "review_history.jsonl"
    monkeypatch.setattr(api, "DECISIONS_FILE", decisions)
    monkeypatch.setattr(api, "HISTORY_FILE", history)
    return decisions, history


def test_health_returns_ok(client):
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_runs_lists_the_three_runs(client):
    assert {r["run"] for r in client.get("/api/runs").json()} == {"q2", "q3", "q3w"}


def test_unknown_run_is_404(client):
    assert client.get("/api/run/nope/return").status_code == 404


def test_return_has_nine_numeric_boxes_and_a_due_date(client):
    body = client.get(f"/api/run/{RUN}/return").json()

    assert set(body["boxes"]) == {f"box{n}" for n in range(1, 10)}
    assert all(isinstance(v, (int, float)) for v in body["boxes"].values())
    assert body["direction"] in ("to pay HMRC", "repayment due from HMRC")
    assert body["obligation"]["due"]
    assert isinstance(body["notes"], list)
    assert body["selftest"] == []  # no filed return for 26A3 yet


def test_box_drilldown_groups_add_up_to_the_total(client):
    body = client.get(f"/api/run/{RUN}/box/box1").json()

    assert body["groups"]
    assert round(sum(g["amount"] for g in body["groups"]), 2) == body["total"]
    entry = body["groups"][0]["entries"][0]
    assert {"date", "label", "amount", "note", "sources"} <= set(entry)


def test_box_that_cannot_be_opened_is_422(client):
    assert client.get(f"/api/run/{RUN}/box/box5").status_code == 422


def test_transactions_use_the_agreed_shape(client):
    rows = client.get(f"/api/run/{RUN}/transactions").json()

    assert rows
    first = rows[0]
    assert first["transaction_id"].startswith("lar-bank-2026")
    assert first["currency"] == "GBP"
    assert first["status"] in ("matched", "unmatched")
    assert all("2026-09-01" <= r["date"] <= "2026-11-30" for r in rows)
    assert len({r["transaction_id"] for r in rows}) == len(rows)
    assert sum(1 for r in rows if r["type"] == "stripe_payout") == 13


def test_flags_have_the_contract_fields(flags):
    assert flags
    wanted = {"id", "severity", "title", "why", "rule", "ask", "question", "held", "sources", "replies", "decision"}
    assert all(wanted <= set(flag) for flag in flags)
    assert {"injection", "phish"} <= {flag["kind"] for flag in flags}


def test_decision_round_trip_saves_then_reopens(client, flags, temp_files):
    decisions_file, history_file = temp_files
    flag_id = flags[0]["id"]
    url = f"/api/run/{RUN}/flags/{flag_id}/decision"

    saved = client.post(url, json={"choice": "approve", "note": "  checked  ", "by": "Test Reviewer"})

    assert saved.status_code == 200
    assert saved.json()["decision"]["choice"] == "approve"
    assert saved.json()["decision"]["note"] == "checked"
    on_disk = json.loads(decisions_file.read_text(encoding="utf-8"))
    assert set(on_disk[flag_id]) == {"choice", "note", "title", "by", "at"}
    listed = client.get(f"/api/run/{RUN}/flags").json()
    assert next(f for f in listed if f["id"] == flag_id)["decision"]["by"] == "Test Reviewer"
    assert listed[-1]["id"] == flag_id  # decided flags sort last

    reopened = client.post(url, json={"choice": "reopen"})

    assert reopened.status_code == 200
    assert reopened.json()["decision"] is None
    assert json.loads(decisions_file.read_text(encoding="utf-8")) == {}
    trail = client.get(f"/api/run/{RUN}/history").json()
    assert [line["choice"] for line in trail] == ["approve", "reopen"]
    assert len(history_file.read_text(encoding="utf-8").splitlines()) == 2


def test_decision_with_a_bad_choice_is_422(client, flags, temp_files):
    response = client.post(f"/api/run/{RUN}/flags/{flags[0]['id']}/decision", json={"choice": "delete"})

    assert response.status_code == 422
    assert not temp_files[0].exists()


def test_decision_on_an_unknown_flag_is_404(client, temp_files):
    response = client.post(f"/api/run/{RUN}/flags/nope/decision", json={"choice": "approve"})

    assert response.status_code == 404


def test_message_is_a_string(client, temp_files):
    assert isinstance(client.get(f"/api/run/{RUN}/message").json()["message"], str)


def test_source_marks_the_requested_csv_row(client):
    body = client.get("/api/source", params={"file": "clients/larkhall/bank/2026-09.csv", "row": 3}).json()

    assert body["kind"] == "csv"
    assert [r["n"] for r in body["rows"] if r["hit"]] == [3]


@pytest.mark.parametrize("path", ["../../etc/passwd", "..\\..\\Windows\\win.ini", "C:/Windows/win.ini",
                                  "clients/../../outside.txt", ".git/config", "", "clients"])
def test_source_path_traversal_is_404(client, path):
    assert client.get("/api/source", params={"file": path}).status_code == 404
    assert client.get("/api/raw", params={"file": path}).status_code == 404


def test_raw_serves_a_real_file(client):
    assert client.get("/api/raw", params={"file": "clients/larkhall/bank/2026-09.csv"}).status_code == 200
