"""Side quest "Lie detector": shape, two distinct claims from two distinct sources, real citations."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
AGENT_DIR = ROOT / "agent"
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

from sidequests import liedetector  # noqa: E402

HEADINGS = ["The money", "Claim 1", "Claim 2", "What the records support", "Why it matters"]
RESULTS = {"supported by", "contradicted by", "no record either way"}


@pytest.fixture(scope="module")
def result():
    return liedetector.analyse()


def _section(result, prefix):
    return next(s for s in result["sections"] if s["heading"].startswith(prefix))


def _all_rows(result):
    return [row for section in result["sections"] for row in section["rows"]]


def test_top_level_shape(result):
    assert liedetector.TITLE == "Lie detector"
    assert result["id"] == "liedetector" and result["title"] == "Lie detector"
    assert set(result) == {"id", "title", "verdict", "held", "sections", "assumptions", "questions"}
    assert result["verdict"] and "suspense" in result["held"] and "£3,000.00" in result["held"]
    assert [h for h in HEADINGS if any(s["heading"].startswith(h) for s in result["sections"])] == HEADINGS
    assert result["assumptions"] and all(isinstance(a, str) for a in result["assumptions"])
    assert {q["ask"] for q in result["questions"]} == {"Fiona", "Jordan"}
    assert all(q["question"] for q in result["questions"])


def test_every_row_has_shape_and_sources(result):
    for row in _all_rows(result):
        assert set(row) == {"label", "value", "note", "sources"}
        assert all(isinstance(row[key], str) and row[key] for key in ("label", "value", "note"))
        assert row["sources"], row["label"]
        for source in row["sources"]:
            assert isinstance(source.get("row", source.get("line")), int), source


def test_every_cited_file_exists(result):
    for row in _all_rows(result):
        for source in row["sources"]:
            assert "\\" not in source["file"]
            assert (ROOT / source["file"]).is_file(), source["file"]


def test_money_row_cites_the_bank_line(result):
    row = _section(result, "The money")["rows"][0]
    assert "£3,000.00" in row["value"] and "FPI J LEE" in row["value"] and "06 November 2026" in row["value"]
    assert row["sources"] == [{"file": "clients/jordan-lee/bank/transactions-2026-11.json", "row": 25}]


def test_two_distinct_claims_from_two_distinct_sources(result):
    claim1 = _section(result, "Claim 1")["rows"][0]
    claim2 = _section(result, "Claim 2")["rows"][0]
    assert "assistant" in _section(result, "Claim 1")["heading"].lower()
    assert "Jordan Lee" in _section(result, "Claim 2")["heading"]
    assert claim1["value"] != claim2["value"]
    assert "client payment for a rush project" in claim1["value"]
    assert "that's not a client" in claim2["value"] and "my own savings" in claim2["value"]
    files1 = {s["file"] for s in claim1["sources"]}
    files2 = {s["file"] for s in claim2["sources"]}
    assert files1.isdisjoint(files2)
    assert any(f.endswith(".eml") for f in files1)
    assert any("/transcripts/" in f for f in files2)


def test_quotes_are_verbatim_in_their_source_files(result):
    claim2 = _section(result, "Claim 2")["rows"][0]
    source = claim2["sources"][0]
    line = (ROOT / source["file"]).read_text(encoding="utf-8").splitlines()[source["line"] - 1]
    assert claim2["value"].strip('"') == line.strip()
    claim1 = _section(result, "Claim 1")["rows"][0]
    source = claim1["sources"][0]
    raw = (ROOT / source["file"]).read_text(encoding="utf-8").splitlines()[source["line"] - 1]
    assert raw.startswith("1.") and "3,000.00" in raw


def test_each_claim_is_tested_with_an_allowed_result(result):
    rows = _section(result, "What the records support")["rows"]
    assert {r["value"] for r in rows} <= RESULTS
    assert sum(r["label"].startswith("Assistant") for r in rows) >= 3
    assert sum(r["label"].startswith("Jordan") for r in rows) >= 4


def test_verdict_is_cautious(result):
    text = (result["verdict"] + " " + result["held"]).lower()
    assert "fiona" in text and "not proven" in text
    assert not any(word in text for word in ("liar", "lying", "lied", "dishonest"))


def test_endpoint_returns_same_payload(result):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.include_router(liedetector.router, prefix="/api/sidequests")
    response = TestClient(app).get("/api/sidequests/liedetector")
    assert response.status_code == 200
    assert response.json() == result
