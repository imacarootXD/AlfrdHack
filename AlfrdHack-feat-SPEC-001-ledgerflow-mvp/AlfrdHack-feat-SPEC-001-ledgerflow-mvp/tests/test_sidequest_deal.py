"""Side quest "Deal or no deal": shape, citations and the arithmetic of the cash model."""
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "agent"))

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from sidequests import deal  # noqa: E402

MONTHS = ["January 2027", "February 2027", "March 2027", "April 2027", "May 2027", "June 2027"]


def section(result, start):
    return next(s for s in result["sections"] if s["heading"].startswith(start))


def test_analyse_returns_the_shared_shape():
    result = deal.analyse()
    assert set(result) == {"id", "title", "verdict", "held", "sections", "assumptions", "questions"}
    assert result["id"] == "deal" and result["title"] == deal.TITLE == "Deal or no deal"
    assert result["verdict"] and result["held"]
    for sec in result["sections"]:
        assert sec["heading"] and sec["rows"]
        for row in sec["rows"]:
            assert set(row) == {"label", "value", "note", "sources"}
            assert isinstance(row["value"], str) and row["value"]
    assert all(q["ask"] in ("Maya", "Fiona") and q["question"] for q in result["questions"])
    assert deal.analyse() is result  # cached


def test_every_cited_source_file_exists():
    cited = [s for sec in deal.analyse()["sections"] for row in sec["rows"] for s in row["sources"]]
    assert cited
    for source in cited:
        assert (ROOT / source["file"]).is_file(), source
        assert "row" in source or ("page" in source and "line" in source), source


def test_month_rows_are_present():
    labels = [row["label"] for row in section(deal.analyse(), "Month-by-month")["rows"]]
    assert labels[:6] == MONTHS


def test_peak_funding_is_the_minimum_of_the_cumulative_series():
    g = deal.gather()
    base = g["base"]
    running, cumulative = Decimal(0), []
    for point in base["series"]:
        running += point["amount"]
        cumulative.append(running)
    assert cumulative == base["cumulative"]
    assert base["peak"] == min(cumulative) < 0
    peak_row = next(r for r in section(deal.analyse(), "Month-by-month")["rows"] if r["label"] == "Peak funding need")
    assert peak_row["value"] == deal.gbp(-min(cumulative))
    assert deal.gbp(-min(cumulative)) in deal.analyse()["verdict"]


def test_inputs_come_from_the_files():
    g = deal.gather()
    assert g["offer"]["kg_month"] == Decimal("1400") and g["offer"]["terms_days"] == 60
    assert g["price"] == Decimal("19.50")
    assert g["bank"]["closing"]["balance"] == Decimal("20779.62")
    assert g["cafes"]["biggest"]["kg"] == Decimal("140")
    assert g["supplier_days"] == 30
    assert sum(b["net_gbp"] for b in g["bills"]) / g["green_kg"] == g["green_avg"]


def test_sensitivities_move_the_right_way():
    g = deal.gather()
    by_label = {c["label"]: c["result"]["peak"] for c in g["sensitivities"]}
    base = g["base"]["peak"]
    assert by_label["Roast weight loss 18% instead of 15%"] < base < by_label["Roast weight loss 12% instead of 15%"]
    assert by_label["Steamline pays at 75 days, not 60"] < base
    assert any("ASSUMPTION" in r["note"] for r in section(deal.analyse(), "What the records")["rows"])
    assert any("NOT from the pack" in a for a in deal.analyse()["assumptions"])
    assert any("capacity" in r["label"].lower() for r in section(deal.analyse(), "What I can't tell")["rows"])


def test_endpoint_serves_the_analysis():
    app = FastAPI()
    app.include_router(deal.router, prefix="/api/sidequests")
    response = TestClient(app).get("/api/sidequests/deal")
    assert response.status_code == 200
    assert response.json()["id"] == "deal"
