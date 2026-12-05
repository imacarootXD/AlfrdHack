"""The dashboard read models (/api/dashboard/...) on the real engine output. Read-only: no decisions written."""
import pytest
from fastapi.testclient import TestClient

import api

RUN = "q3"


@pytest.fixture(scope="module")
def client():
    # No `with`: the startup warm-up thread is not started; runs are built once on first use.
    return TestClient(api.app)


@pytest.fixture(scope="module")
def summary(client):
    response = client.get(f"/api/dashboard/{RUN}/summary")
    assert response.status_code == 200
    return response.json()


def test_summary_matched_plus_unmatched_equals_total(summary):
    assert summary["total_transactions"] > 0
    assert summary["matched"] + summary["unmatched"] == summary["total_transactions"]
    assert 0 <= summary["matched_pct"] <= 100


def test_summary_transaction_total_matches_transactions_endpoint(client, summary):
    transactions = client.get(f"/api/run/{RUN}/transactions").json()

    assert summary["total_transactions"] == len(transactions)
    assert summary["matched"] == sum(1 for t in transactions if t["status"] == "matched")


def test_summary_stripe_payouts_all_matched_for_q3(summary):
    stripe = summary["stripe"]

    assert stripe["payouts"] == 13
    assert stripe["payouts_matched"] == 13
    assert stripe["net"] == 23907.27
    assert round(stripe["gross"] + stripe["refunds"] - stripe["fees"], 2) == stripe["net"]


def test_summary_flags_and_vat_agree_with_return_endpoint(client, summary):
    vat_return = client.get(f"/api/run/{RUN}/return").json()

    assert summary["discrepancies"] == vat_return["flag_count"]
    assert summary["needs_attention"] == vat_return["open_count"]
    assert summary["high_risk"] <= summary["needs_attention"]
    assert summary["vat"]["box5"] == vat_return["boxes"]["box5"]
    assert summary["period"]["due"] == vat_return["due"]


def test_activity_sums_to_summary_totals(client, summary):
    weeks = client.get(f"/api/dashboard/{RUN}/activity").json()

    assert sum(w["transactions"] for w in weeks) == summary["total_transactions"]
    assert sum(w["matched"] for w in weeks) == summary["matched"]
    assert sum(w["unmatched"] for w in weeks) == summary["unmatched"]
    assert round(sum(w["payout_value"] for w in weeks), 2) == summary["stripe"]["net"]
    assert [w["week_start"] for w in weeks] == sorted(w["week_start"] for w in weeks)


def test_status_counts_match_summary(client, summary):
    status = client.get(f"/api/dashboard/{RUN}/status").json()

    counts = {row["label"]: row["count"] for row in status["transactions"]}
    assert counts == {"Matched": summary["matched"], "Unmatched": summary["unmatched"]}
    assert [row["label"] for row in status["flags"]] == ["High", "Medium", "Low"]
    assert sum(row["count"] for row in status["flags"]) == summary["discrepancies"]


def test_queue_is_non_empty_and_undecided_first(client):
    queue = client.get("/api/dashboard/queue").json()

    assert queue["clients_with_data"] == ["larkhall"]
    assert queue["items"] and queue["total"] == len(queue["items"])
    assert all(item["client_id"] == "larkhall" for item in queue["items"])
    decided = [item["status"] != "open" for item in queue["items"]]
    assert decided == sorted(decided)


def test_clients_lists_larkhall_with_real_due_date(client):
    clients = client.get("/api/dashboard/clients").json()

    assert [c["id"] for c in clients] == ["larkhall"]
    assert clients[0]["due"] == api.obligation(clients[0]["period"])["due"]
    assert clients[0]["high_flags"] <= clients[0]["open_flags"]


@pytest.mark.parametrize("path", ["summary", "activity", "status"])
def test_unknown_run_returns_404(client, path):
    assert client.get(f"/api/dashboard/nope/{path}").status_code == 404
