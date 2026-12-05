"""Side quest "Phish-proof": the inbox scan on the real files. Read-only."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))

import pytest  # noqa: E402

from sidequests import inbox  # noqa: E402


@pytest.fixture(scope="module")
def result():
    return inbox.scan()


def test_scan_returns_the_agreed_shape(result):
    assert result["id"] == "inbox"
    assert result["title"] == inbox.TITLE == "Phish-proof"
    for key in ("verdict", "held"):
        assert isinstance(result[key], str) and result[key]
    assert isinstance(result["assumptions"], list) and result["assumptions"]
    for question in result["questions"]:
        assert set(question) == {"ask", "question"}
    for section in result["sections"]:
        assert section["heading"] and section["rows"]
        for row in section["rows"]:
            assert set(row) == {"label", "value", "note", "sources"}
            assert row["sources"]


def test_scan_holds_a_handful_not_dozens(result):
    assert 1 <= len(result["sections"]) <= 10


def test_every_source_file_exists_on_disk(result):
    files = [s["file"] for sec in result["sections"] for row in sec["rows"] for s in row["sources"]]
    assert files
    for name in files:
        assert "\\" not in name and not name.startswith("/")
        assert (ROOT / name).is_file(), name


def test_each_held_email_shows_the_genuine_address_for_comparison(result):
    for section in result["sections"]:
        labels = [row["label"] for row in section["rows"]]
        assert "Genuine address being imitated" in labels or "Display name used from a different domain" in labels


def test_a_firm_inbox_email_is_held(result):
    held_files = {row["sources"][0]["file"] for sec in result["sections"] for row in sec["rows"][:1]}
    assert any(name.startswith("firm/inbox/") for name in held_files)


def test_endpoint_returns_the_same_result(result):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.include_router(inbox.router, prefix="/api/sidequests")
    response = TestClient(app).get("/api/sidequests/inbox")
    assert response.status_code == 200
    assert response.json() == result
