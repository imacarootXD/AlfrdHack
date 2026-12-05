"""Side quest "Never seen it before": the layout-sniffing reader and its report."""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
AGENT_DIR = REPO / "agent"
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

from sidequests import newlayout  # noqa: E402

KNOWN_FORMAT_A = "clients/larkhall/bank/2026-09.csv"


def _result():
    return newlayout.get_result()


def _new_file():
    rows = _result()["sections"][0]["rows"]
    new = [r for r in rows if r["value"].startswith("NEW layout")]
    assert new, "no new-layout file was found under this-week/"
    return new[0]["label"]


def test_result_has_the_shared_sidequest_shape():
    result = _result()
    assert set(result) == {"id", "title", "verdict", "held", "sections", "assumptions", "questions"}
    assert result["id"] == "newlayout"
    assert result["title"] == newlayout.TITLE == "Never seen it before"
    assert result["verdict"] and result["held"]
    assert [s["heading"] for s in result["sections"]] == [
        "Files that arrived this week", "How the new file was read", "Self-checks",
        "First rows as read", "What needs a person"]
    for section in result["sections"]:
        assert section["rows"]
        for row in section["rows"]:
            assert set(row) == {"label", "value", "note", "sources"}
            assert all(isinstance(row[k], str) for k in ("label", "value", "note"))
    assert all(isinstance(a, str) for a in result["assumptions"])
    assert result["questions"]
    assert all(set(q) == {"ask", "question"} for q in result["questions"])


def test_first_rows_section_shows_five_rows_with_row_numbers():
    rows = _result()["sections"][3]["rows"]
    assert len(rows) == 5
    assert all(r["sources"][0]["row"] >= 2 for r in rows)


def test_known_format_a_file_is_mapped_and_its_balance_check_passes():
    result = newlayout.sniff(KNOWN_FORMAT_A)
    for role in ("date", "description", "money_in", "money_out", "balance"):
        assert role in result["mapping"], role
    assert result["mapping"]["date"] == "Transaction Date"
    assert result["mapping"]["money_out"] == "Debit Amount"
    assert result["mapping"]["money_in"] == "Credit Amount"
    balance = result["checks"]["balance"]
    assert balance["passed"] is True
    assert balance["breaks"] == []
    assert len(result["rows"]) == result["data_rows"] > 0


def test_new_file_is_read():
    result = newlayout.sniff(_new_file())
    assert len(result["rows"]) > 0
    assert result["rows"][0]["source"]["file"] == _new_file()
    assert result["checks"]["balance"]["possible"]


def test_every_cited_file_exists():
    for section in _result()["sections"]:
        for row in section["rows"]:
            for source in row["sources"]:
                assert (REPO / source["file"]).is_file(), source
                assert isinstance(source["row"], int)


def test_reader_handles_preamble_unknown_headers_and_semicolons(tmp_path):
    text = (
        "Kontoauszug;;;\n"
        "Erstellt 01.12.2026;;;\n"
        "\n"
        "Buchung;Text;Betrag;Saldo\n"
        "02.11.2026;MIETE NOVEMBER;-500,00;1.500,00\n"
        "05.11.2026;KUNDE A RECHNUNG 12;250,00;1.750,00\n"
        "09.11.2026;STROM ABSCHLAG;-80,50;1.669,50\n"
        "12.11.2026;KUNDE B RECHNUNG 13;100,00;1.800,00\n"
    )
    path = tmp_path / "unknown.csv"
    path.write_bytes(text.encode("cp1252"))
    result = newlayout.sniff(path)
    assert result["delimiter"] == ";"
    assert result["header_row"] == 4
    assert result["mapping"]["date"] == "Buchung"
    assert result["mapping"]["amount"] == "Betrag"
    assert result["mapping"]["balance"] == "Saldo"
    assert result["mapping"]["description"] == "Text"
    assert [r["amount"] for r in result["rows"]] == [-500.0, 250.0, -80.5, 100.0]
    breaks = result["checks"]["balance"]["breaks"]
    assert [b["row"] for b in breaks] == [8]  # 1669.50 + 100.00 is not 1800.00


def test_endpoint_is_mounted_and_returns_the_result():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.include_router(newlayout.router, prefix="/api/sidequests")
    response = TestClient(app).get("/api/sidequests/newlayout")
    assert response.status_code == 200
    assert response.json()["id"] == "newlayout"
