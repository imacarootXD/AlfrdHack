"""Readers: turn the pack's raw files into plain records that remember their source.

Every record carries `source = {"file": <path relative to pack root>, "row"/"page"/"line": n}`
so any figure built from it can be opened back to the exact file and line.
Nothing here guesses: if a document cannot be read with confidence the reader
says so (`problems`) and the close engine turns that into a question for a person.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import xml.etree.ElementTree as ET
from datetime import date, datetime
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

import pdfplumber

ROOT = Path(
    os.environ.get(
        "ALFRD_PACK_ROOT",
        Path(__file__).resolve().parents[3],  # the data pack at the repository root
    )
).resolve()
CACHE_DIR = Path(__file__).resolve().parent / ".cache"
D = Decimal
ZERO = D("0.00")
MONEY = r"(-?)([£$€])?(-?)([\d,]+\.\d\d)"
CURRENCY_BY_SYMBOL = {"£": "GBP", "$": "USD", "€": "EUR"}


def rel(path: Path) -> str:
    return path.resolve().relative_to(ROOT).as_posix()


def to_money(text: str) -> Decimal:
    cleaned = re.sub(r"[£$€,\s]", "", text or "").replace("Â", "")
    return D(cleaned) if cleaned not in ("", "-") else ZERO


def uk_date(text: str) -> date:
    return datetime.strptime(text.strip(), "%d/%m/%Y").date()


# --------------------------------------------------------------------------- bank
def read_bank_csv(path: Path) -> list[dict]:
    """Bank Format A (Lloyds-layout CSV, Windows-1252). Row 1 is the header."""
    text = path.read_bytes().decode("cp1252")
    lines = []
    for row_no, row in enumerate(csv.DictReader(io.StringIO(text)), start=2):
        debit, credit = to_money(row["Debit Amount"]), to_money(row["Credit Amount"])
        lines.append({
            "source": {"file": rel(path), "row": row_no},
            "date": uk_date(row["Transaction Date"]),
            "type": row["Transaction Type"].strip(),
            "description": row["Transaction Description"].strip(),
            "amount": credit - debit,
            "balance": to_money(row["Balance"]),
        })
    return lines


# ------------------------------------------------------------------------- stripe
def read_stripe_csv(path: Path) -> list[dict]:
    rows = []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for row_no, row in enumerate(csv.DictReader(handle), start=2):
            rows.append({
                "source": {"file": rel(path), "row": row_no},
                "txn": row["balance_transaction_id"],
                "created": datetime.strptime(row["created"], "%Y-%m-%d %H:%M:%S"),
                "payout_id": row.get("automatic_payout_id", ""),
                "payout_date": (row.get("automatic_payout_effective_at") or "")[:10],
                "description": row["description"],
                "category": row["reporting_category"],
                "gross": D(row["gross"]), "fee": D(row["fee"]), "net": D(row["net"]),
            })
    return rows


# --------------------------------------------------------------------------- till
def read_till_csv(path: Path) -> list[dict]:
    """TillPoint item export (Square 'Item Details' layout)."""
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252")
    rows = []
    for row_no, row in enumerate(csv.DictReader(io.StringIO(text)), start=2):
        rows.append({
            "source": {"file": rel(path), "row": row_no},
            "date": uk_date(row["Date"]),
            "category": row["Category"].strip(),
            "item": row["Item"].strip(),
            "qty": row["Qty"],
            "gross": to_money(row["Gross Sales"]),
            "discount": to_money(row["Discounts"]),
            "net": to_money(row["Net Sales"]),
            "tax": row["Tax"].strip(),
            "event": row["Event Type"].strip(),
            "transaction_id": row["Transaction ID"].strip(),
        })
    return rows


# ---------------------------------------------------------------------------- pdf
@lru_cache(maxsize=None)
def pdf_lines(path_str: str) -> tuple[tuple[int, int, str], ...]:
    """(page, line, text) for every text line in a PDF."""
    # Text extraction is the slow step, so keep it on disk keyed by the file's size and
    # modified time. A changed or new file is always re-read; nothing is edited by hand.
    stat = Path(path_str).stat()
    key = hashlib.sha1(f"{path_str}|{stat.st_size}|{stat.st_mtime_ns}".encode()).hexdigest()
    cached = CACHE_DIR / f"{key}.json"
    if cached.exists():
        return tuple(tuple(item) for item in json.loads(cached.read_text(encoding="utf-8")))
    out = []
    with pdfplumber.open(path_str) as pdf:
        for page_no, page in enumerate(pdf.pages, start=1):
            for line_no, line in enumerate((page.extract_text() or "").splitlines(), start=1):
                out.append((page_no, line_no, line.strip()))
    CACHE_DIR.mkdir(exist_ok=True)
    cached.write_text(json.dumps(out), encoding="utf-8")
    return tuple(out)


ITEM_RE = re.compile(
    r"^(?P<desc>.*?)\s*(?P<rate>\d+(?:\.\d+)?%|Exempt|EXEMPT|Zero|N/A|Outside Scope|OS)\s+"
    r"(?P<net>-?[£$€]?-?[\d,]+\.\d\d)\s+(?P<vat>-?[£$€]?-?[\d,]+\.\d\d)\s+(?P<total>-?[£$€]?-?[\d,]+\.\d\d)$")
TOTAL_LABELS = {
    "net": [r"Subtotal \(ex VAT\)", r"Net(?: Total)?", r"Subtotal"],
    "vat": [r"Total VAT", r"VAT(?: Total)?(?: \(\d+%\))?"],
    "total": [r"Total Due", r"Total Payable", r"Paid", r"Total(?: \(inc VAT\))?", r"Amount Due", r"Balance Due"],
}


def _find_total(lines, labels):
    for label in labels:
        pattern = re.compile(rf"(?:^|\s){label}:?\s+(-?[£$€]?-?[\d,]+\.\d\d)$")
        for page, line_no, text in lines:
            match = pattern.search(text)
            if match:
                return to_money(match.group(1)), {"page": page, "line": line_no}
    return None, None


def read_document_pdf(path: Path) -> dict:
    """Read an invoice / bill / receipt PDF into header + VAT-rated lines.

    Layout-tolerant rather than template-bound: it looks for labelled fields and
    for lines that end `<rate> <net> <vat> <total>`. It then checks its own work
    (lines must add up to the printed totals) and reports a problem if they do not.
    """
    lines = pdf_lines(str(path))
    text = "\n".join(t for _, _, t in lines)
    doc = {"source": {"file": rel(path)}, "problems": [], "lines": [], "text": text}
    first = lines[0][2] if lines else ""
    title = re.search(r"((?:[A-Z]{2,}[ ]?)+(?:\(USD\))?)$", first)
    doc["title"] = title.group(1).strip() if title else ""
    doc["party"] = first[: title.start()].strip() if title else first

    def field(pattern, flags=0):
        match = re.search(pattern, text, flags)
        return match.group(1).strip() if match else None

    doc["number"] = field(r"(?:Invoice (?:No\.?|Number)|Number|Receipt Ref):?\s+([A-Z0-9][A-Za-z0-9\-/]+)")
    raw_date = field(r"(?:^|\n|\s)(?:Invoice )?Date:?\s+(\d\d/\d\d/\d{4})")
    doc["date"] = uk_date(raw_date) if raw_date else None
    raw_due = field(r"Due(?: Date)?:?\s+(\d\d/\d\d/\d{4})")
    doc["due"] = uk_date(raw_due) if raw_due else None
    doc["currency"] = field(r"Currency:?\s+([A-Z]{3})")
    doc["bill_to"] = field(r"BILL TO[^\n]*\n(.+?)(?:\s+(?:Bank|USD Wire|Document|Sort Code)\b|\n)")
    doc["paid_by"] = field(r"Paid By\s+(.+)")
    doc["sort_code"] = field(r"Sort Code:?\s*(\d\d-\d\d-\d\d)")
    doc["account_number"] = field(r"Account Number:[\s\S]{0,90}?\b(\d{8})\b")
    vat_regs = re.findall(r"VAT Reg(?:istration)?(?: No\.?)?:?\s*(GB\d{9})", text)
    doc["vat_regs"] = vat_regs

    for page, line_no, line in lines:
        match = ITEM_RE.match(line)
        if not match or re.match(r"^(VAT Rate|Subtotal|Total|\d+% (Zero|Standard))", line):
            continue
        rate = match.group("rate")
        doc["lines"].append({
            "description": match.group("desc").strip(),
            "rate": D(rate.rstrip("%")) if rate.endswith("%") else None,
            "rate_label": rate,
            "net": to_money(match.group("net")),
            "vat": to_money(match.group("vat")),
            "total": to_money(match.group("total")),
            "source": {"file": rel(path), "page": page, "line": line_no},
        })
    if not doc["currency"]:
        symbol = re.search(r"[£$€]", text)
        doc["currency"] = CURRENCY_BY_SYMBOL.get(symbol.group(0), "GBP") if symbol else "GBP"

    for key, labels in TOTAL_LABELS.items():
        doc[key], doc[key + "_at"] = _find_total(lines, labels)
    line_net = sum((l["net"] for l in doc["lines"]), ZERO)
    line_vat = sum((l["vat"] for l in doc["lines"]), ZERO)
    if not doc["lines"]:
        doc["problems"].append("No VAT-rated lines could be read from this document.")
    if doc["date"] is None:
        doc["problems"].append("No document date could be read.")
    if doc["net"] is not None and doc["lines"] and line_net != doc["net"]:
        doc["problems"].append(f"Lines add up to {line_net} net but the document prints {doc['net']}.")
    if doc["vat"] is not None and doc["lines"] and line_vat != doc["vat"]:
        doc["problems"].append(f"Lines add up to {line_vat} VAT but the document prints {doc['vat']}.")
    doc["line_net"], doc["line_vat"] = line_net, line_vat
    return doc


def read_card_statement(path: Path) -> dict:
    lines = pdf_lines(str(path))
    text = "\n".join(t for _, _, t in lines)
    statement = {"source": {"file": rel(path)}, "lines": []}
    period = re.search(r"(\d\d/\d\d/\d{4}) to\s+(?:Period\s+)?(?:[^\n]*\n)?.*?(\d\d/\d\d/\d{4})", text, re.S)
    if period:
        statement["start"], statement["end"] = uk_date(period.group(1)), uk_date(period.group(2))
    for page, line_no, line in lines:
        match = re.match(r"^(\d\d/\d\d/\d{4}) (.+?) (-?£[\d,]+\.\d\d)$", line)
        if match:
            statement["lines"].append({
                "date": uk_date(match.group(1)),
                "description": match.group(2).strip(),
                "amount": to_money(match.group(3)),
                "source": {"file": rel(path), "page": page, "line": line_no},
            })
    return statement


def read_ubl(path: Path) -> dict:
    """Peppol BIS 3.0 UBL invoice: just the fields needed to cross-check the PDF."""
    ns = {"cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
          "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"}
    root = ET.parse(path).getroot()

    def text(xpath):
        node = root.find(xpath, ns)
        return node.text.strip() if node is not None and node.text else None

    return {
        "source": {"file": rel(path)},
        "number": text("cbc:ID"),
        "date": text("cbc:IssueDate"),
        "net": D(text("cac:LegalMonetaryTotal/cbc:TaxExclusiveAmount") or "0"),
        "vat": D(text("cac:TaxTotal/cbc:TaxAmount") or "0"),
        "total": D(text("cac:LegalMonetaryTotal/cbc:PayableAmount") or "0"),
        "iban_or_account": text("cac:PaymentMeans/cac:PayeeFinancialAccount/cbc:ID"),
        "lines": [{
            "description": (line.find("cac:Item/cbc:Name", ns).text if line.find("cac:Item/cbc:Name", ns) is not None else ""),
            "qty": D(line.find("cbc:InvoicedQuantity", ns).text),
            "unit_price": D(line.find("cac:Price/cbc:PriceAmount", ns).text),
            "net": D(line.find("cbc:LineExtensionAmount", ns).text),
        } for line in root.findall("cac:InvoiceLine", ns)],
    }


# ----------------------------------------------------------------------------- fx
@lru_cache(maxsize=None)
def hmrc_rate(currency: str, year: int, month: int) -> tuple[Decimal, dict]:
    """HMRC monthly rate (currency units per £1) and where it was read from."""
    path = ROOT / "reference" / "exchange_rates" / f"monthly_csv_{year}-{month:02d}.csv"
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for row_no, row in enumerate(csv.DictReader(handle), start=2):
            if row["Currency Code"].strip() == currency:
                return D(row["Currency Units per £1"]), {"file": rel(path), "row": row_no}
    raise LookupError(f"No HMRC rate for {currency} in {year}-{month:02d}")
