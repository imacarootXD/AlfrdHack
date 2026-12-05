"""Side quest "Never seen it before": read a tabular file whose layout nobody told us about.

`sniff(path)` is a deterministic layout-sniffing reader (no LLM, nothing keyed to one file):
it finds the header row, maps columns to roles from header words AND from the values, parses
rows into the common transaction shape, then checks its own work (running balance, dates,
duplicates against lines already held, unassigned columns). `analyse()` runs it over every
tabular file under this-week/ and reports what a person still has to confirm.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from fastapi import APIRouter

TITLE = "Never seen it before"
QUEST_ID = "newlayout"
router = APIRouter()

REPO = Path(__file__).resolve().parents[2]
KNOWN_LINES = REPO / "starter" / "data" / "bank_lines.jsonl"
TABULAR_EXT = (".csv", ".tsv", ".txt", ".xlsx")
DATA_EXT = (".csv", ".tsv", ".xlsx", ".json", ".pdf")
ENCODINGS = ("utf-8-sig", "utf-8", "cp1252")
DELIMITERS = (",", ";", "\t", "|")
HEADER_SCAN_ROWS = 50
MIN_FRACTION = Decimal("0.9")
MAJORITY_FRACTION = Decimal("0.6")
PENNY = Decimal("0.005")
EARLIEST_PLAUSIBLE = date(2000, 1, 1)
SIMILAR_DESCRIPTION = 0.6
MIRROR_WINDOW_DAYS = 3
SAMPLE_ROWS = 5

DATE_FORMATS = (
    "%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%d.%m.%Y", "%Y/%m/%d", "%d/%m/%y", "%d %b %Y",
    "%d %B %Y", "%d-%b-%Y", "%d-%b-%y", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y%m%d", "%m/%d/%Y",
)
ROLE_LABEL = {
    "date": "date", "description": "description", "money_in": "money in", "money_out": "money out",
    "amount": "signed amount", "balance": "balance", "reference": "reference", "type": "type",
    "indicator": "debit/credit indicator", "sort_code": "sort code", "account_number": "account number",
    "currency": "currency",
}
SYNONYMS: dict[str, tuple[str, ...]] = {
    "date": ("date", "transaction date", "posting date", "posted date", "value date", "booking date", "booked", "posted"),
    "description": ("description", "transaction description", "details", "narrative", "memo", "particulars",
                    "payee", "transaction information", "transaction details"),
    "money_out": ("debit", "debit amount", "paid out", "money out", "withdrawal", "withdrawals", "payments", "out"),
    "money_in": ("credit", "credit amount", "paid in", "money in", "deposit", "deposits", "receipts", "in"),
    "amount": ("amount", "transaction amount", "value", "net", "net amount"),
    "balance": ("balance", "running balance", "closing balance", "account balance"),
    "reference": ("reference", "ref", "transaction reference", "cheque number", "transaction id"),
    "type": ("type", "transaction type", "code", "tran type", "transaction code"),
    "indicator": ("dr cr", "cr dr", "credit debit indicator", "debit credit", "credit debit"),
    "sort_code": ("sort code", "sortcode"),
    "account_number": ("account number", "account no", "account"),
    "currency": ("currency", "ccy"),
}
MONEY_ROLES = ("money_in", "money_out", "amount", "balance")
DEBIT_WORDS = {"dr", "d", "debit", "debits", "out"}
CREDIT_WORDS = {"cr", "c", "credit", "credits", "in"}

_cache: dict[str, Any] | None = None


# ---------------------------------------------------------------- value parsing
def _text(cell: Any) -> str:
    if cell is None:
        return ""
    if isinstance(cell, datetime):
        return cell.date().isoformat() if cell.time() == datetime.min.time() else cell.isoformat(sep=" ")
    if isinstance(cell, date):
        return cell.isoformat()
    return str(cell).strip()


def _norm(header: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", header.lower()).strip()


def _plausible_year(day: date) -> bool:
    return 1990 <= day.year <= 2100


def parse_date(value: str, fmt: str | None = None) -> date | None:
    value = value.strip()
    if not value:
        return None
    for candidate in ((fmt,) if fmt else DATE_FORMATS):
        try:
            day = datetime.strptime(value, candidate).date()
        except ValueError:
            continue
        if _plausible_year(day):
            return day
    if fmt is None or fmt == "iso":
        try:
            day = datetime.fromisoformat(value.replace("Z", "+00:00")).date()
        except ValueError:
            return None
        return day if _plausible_year(day) else None
    return None


def parse_number(value: str) -> Decimal | None:
    raw = value.strip()
    if not raw:
        return None
    negative = False
    suffix = re.search(r"\s*(cr|dr)$", raw, re.I)
    if suffix:
        negative = suffix.group(1).lower() == "dr"
        raw = raw[: suffix.start()]
    if raw.startswith("(") and raw.endswith(")"):
        negative, raw = True, raw[1:-1]
    raw = re.sub(r"[£$€\s]|GBP|USD|EUR", "", raw)
    if raw.endswith("-"):
        negative, raw = True, raw[:-1]
    if re.fullmatch(r"[-+]?\d{1,3}(\.\d{3})*,\d{1,2}", raw) or re.fullmatch(r"[-+]?\d+,\d{1,2}", raw):
        raw = raw.replace(".", "").replace(",", ".")
    raw = raw.replace(",", "")
    if not re.fullmatch(r"[-+]?(\d+(\.\d*)?|\.\d+)", raw):
        return None
    try:
        number = Decimal(raw)
    except InvalidOperation:
        return None
    return -number if negative else number


# ---------------------------------------------------------------- reading the grid
def _rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(REPO).as_posix()
    except ValueError:
        return path.as_posix()


def _read_grid(path: Path) -> dict[str, Any]:
    """Rows as (source_row_number, [cell text]) plus how the file was opened."""
    if path.suffix.lower() == ".xlsx":
        import openpyxl  # noqa: PLC0415 - only needed for workbooks

        book = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            sheet = max(book.worksheets, key=lambda ws: ws.max_row or 0)
            rows = [(i, [_text(c) for c in row]) for i, row in enumerate(sheet.iter_rows(values_only=True), start=1)]
            return {"rows": rows, "container": f"xlsx sheet '{sheet.title}'", "encoding": None, "delimiter": None}
        finally:
            book.close()
    data = path.read_bytes()
    text, encoding = None, None
    for candidate in ENCODINGS:
        try:
            text, encoding = data.decode(candidate), candidate
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError(f"{path.name}: could not decode as any of {ENCODINGS}")
    if encoding == "utf-8-sig" and not data.startswith(b"\xef\xbb\xbf"):
        encoding = "utf-8"
    delimiter = _pick_delimiter(text)
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    rows = []
    for record in reader:
        rows.append((reader.line_num, [cell.strip() for cell in record]))
    return {"rows": rows, "container": "delimited text", "encoding": encoding, "delimiter": delimiter}


def _pick_delimiter(text: str) -> str:
    """The delimiter that splits the most lines into the same (>1) number of fields."""
    lines = [line for line in text.splitlines()[:200] if line.strip()]
    best, best_score = ",", -1
    for delimiter in DELIMITERS:
        widths = [len(rec) for rec in csv.reader(lines, delimiter=delimiter)]
        counts: dict[int, int] = {}
        for width in widths:
            if width > 1:
                counts[width] = counts.get(width, 0) + 1
        score = max(counts.values(), default=0) * max(counts, key=counts.get, default=0) if counts else 0
        if score > best_score:
            best, best_score = delimiter, score
    return best


def _is_value(cell: str) -> bool:
    return parse_number(cell) is not None or parse_date(cell) is not None


def _find_header(rows: list[tuple[int, list[str]]]) -> int | None:
    """Index of the first row of labels that is followed by rows of values; None if there is none."""
    width = max((len([c for c in cells if c]) for _, cells in rows[:HEADER_SCAN_ROWS]), default=0)
    for index, (_, cells) in enumerate(rows[:HEADER_SCAN_ROWS]):
        filled = [c for c in cells if c]
        if len(filled) < 2 or len(filled) * 2 < width or any(_is_value(c) for c in filled):
            continue
        following = [cells2 for _, cells2 in rows[index + 1: index + 6] if any(cells2)]
        if any(len([c for c in f if c]) >= 2 and any(_is_value(c) for c in f) for f in following):
            return index
    return None


# ---------------------------------------------------------------- column profiling and mapping
def _profile(name: str, index: int, values: list[str]) -> dict[str, Any]:
    filled = [v for v in values if v]
    best_fmt, best_dates = None, 0
    for fmt in DATE_FORMATS + ("iso",):
        hits = sum(1 for v in filled if parse_date(v, fmt) is not None)
        if hits > best_dates:
            best_fmt, best_dates = fmt, hits
    numbers = [parse_number(v) for v in filled]
    numeric = [n for n in numbers if n is not None]
    words = {v.lower() for v in filled}
    return {
        "index": index, "name": name, "norm": _norm(name), "values": values, "filled": len(filled),
        "total": len(values), "dates": best_dates, "date_format": best_fmt,
        "ambiguous_day_month": bool(filled) and all(parse_date(v, "%d/%m/%Y") and parse_date(v, "%m/%d/%Y") for v in filled),
        "numeric": len(numeric), "negative": sum(1 for n in numeric if n < 0),
        "distinct": len(set(filled)), "mean_len": (sum(len(v) for v in filled) / len(filled)) if filled else 0,
        "is_indicator": bool(filled) and words <= (DEBIT_WORDS | CREDIT_WORDS) and len(words) <= 2,
        "numbers": [parse_number(v) if v else None for v in values],
    }


def _mostly(count: int, total: int) -> bool:
    return total > 0 and Decimal(count) >= MIN_FRACTION * total


def _majority(count: int, total: int) -> bool:
    """Looser bar for content-only inference: a few broken rows must not hide the column."""
    return total > 0 and Decimal(count) >= MAJORITY_FRACTION * total


def _content_ok(role: str, col: dict[str, Any]) -> bool:
    if role == "date":
        return _mostly(col["dates"], col["filled"])
    if role in MONEY_ROLES:
        return _mostly(col["numeric"], col["filled"])
    if role == "indicator":
        return col["is_indicator"]
    return col["filled"] > 0


def _header_score(role: str, norm: str) -> int:
    if not norm:
        return 0
    if norm in SYNONYMS[role]:
        return 3 + len(norm.split())  # a longer exact phrase is the more specific match
    padded = f" {norm} "
    hits = [s for s in SYNONYMS[role] if f" {s} " in padded]
    return 1 + max(len(s.split()) for s in hits) if hits else 0


def _assign_by_header(cols: list[dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], list[str]]:
    scored = sorted(
        ((_header_score(role, col["norm"]), role, col) for role in SYNONYMS for col in cols),
        key=lambda item: -item[0],
    )
    mapping: dict[str, dict[str, Any]] = {}
    taken: set[int] = set()
    rejected: list[str] = []
    for score, role, col in scored:
        if score == 0 or role in mapping or col["index"] in taken:
            continue
        if not _content_ok(role, col):
            if col["filled"]:
                rejected.append(f"header '{col['name']}' reads like {ROLE_LABEL[role]} but its values do not fit")
            continue
        mapping[role] = col
        taken.add(col["index"])
    return mapping, rejected


def _delta_agreement(balance: dict[str, Any], col: dict[str, Any]) -> dict[str, int]:
    """On rows where `col` has a value, how often the balance moved by +value / -value / |value|."""
    plus = minus = rows = 0
    previous = None
    for bal, val in zip(balance["numbers"], col["numbers"]):
        if bal is not None and previous is not None and val is not None and val != 0:
            rows += 1
            plus += abs((bal - previous) - val) < PENNY
            minus += abs((bal - previous) + val) < PENNY
        if bal is not None:
            previous = bal
    return {"rows": rows, "plus": int(plus), "minus": int(minus)}


def _assign_by_content(cols: list[dict[str, Any]], mapping: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    mapping = dict(mapping)

    def free() -> list[dict[str, Any]]:
        used = {c["index"] for c in mapping.values()}
        return [c for c in cols if c["index"] not in used and c["filled"]]

    if "date" not in mapping:
        dated = [c for c in free() if _mostly(c["dates"], c["filled"]) and _mostly(c["filled"], c["total"])]
        if dated:
            mapping["date"] = dated[0]

    def numeric_free() -> list[dict[str, Any]]:
        return [c for c in free() if _mostly(c["numeric"], c["filled"]) and not (c["distinct"] == 1 and c["total"] > 3)]

    if "balance" not in mapping:
        best, best_hits = None, 0
        for cand in numeric_free():
            if not _mostly(cand["filled"], cand["total"]):
                continue
            others = [c for c in cols if c["index"] != cand["index"] and c["numeric"]]
            hits = sum(max(a["plus"], a["minus"]) for a in (_delta_agreement(cand, o) for o in others))
            if hits > best_hits:
                best, best_hits = cand, hits
        if best is not None and _majority(best_hits, best["total"] - 1):
            mapping["balance"] = best
    if "balance" in mapping:
        for cand in numeric_free():
            agree = _delta_agreement(mapping["balance"], cand)
            if not agree["rows"]:
                continue
            if cand["negative"] and "amount" not in mapping and _majority(agree["plus"], agree["rows"]):
                mapping["amount"] = cand
            elif not cand["negative"] and "money_in" not in mapping and _majority(agree["plus"], agree["rows"]):
                mapping["money_in"] = cand
            elif not cand["negative"] and "money_out" not in mapping and _majority(agree["minus"], agree["rows"]):
                mapping["money_out"] = cand
    elif not any(r in mapping for r in ("amount", "money_in", "money_out")):
        signed = [c for c in numeric_free() if c["negative"] and c["negative"] < c["numeric"]]
        if len(signed) == 1:
            mapping["amount"] = signed[0]
    if "indicator" not in mapping:
        flags = [c for c in free() if c["is_indicator"]]
        if flags:
            mapping["indicator"] = flags[0]
    if "description" not in mapping:
        texty = [c for c in free() if c["numeric"] * 2 < c["filled"] and c["dates"] * 2 < c["filled"]
                 and c["distinct"] * 3 > c["filled"]]
        if texty:
            mapping["description"] = max(texty, key=lambda c: c["mean_len"])
    if "type" not in mapping:
        codes = [c for c in free() if c["numeric"] == 0 and c["mean_len"] <= 6 and 1 < c["distinct"] * 2 <= c["filled"]]
        if codes:
            mapping["type"] = codes[0]
    return mapping


def _evidence(role: str, col: dict[str, Any], mapping: dict[str, dict[str, Any]], by_header: bool) -> dict[str, Any]:
    parts = [f"header '{col['name']}' is a known name for {ROLE_LABEL[role]}" if by_header
             else f"header '{col['name']}' is not a name we know; assigned from the values alone"]
    filled, total = col["filled"], col["total"]
    strong = True
    if role == "date":
        parts.append(f"{col['dates']} of {filled} values parse as dates ({col['date_format']})")
        strong = col["dates"] == filled and filled == total
        if filled != total:
            parts.append(f"{total - filled} rows have no date")
    elif role in MONEY_ROLES:
        sign = "non-negative" if not col["negative"] else f"{col['negative']} negative"
        parts.append(f"{col['numeric']} of {filled} filled values numeric and {sign} ({total - filled} of {total} rows blank)")
        strong = col["numeric"] == filled
        balance = mapping.get("balance")
        if role != "balance" and balance is not None:
            agree = _delta_agreement(balance, col)
            if role == "money_out":
                hits, verb = agree["minus"], "falls by this amount"
            elif role == "money_in":
                hits, verb = agree["plus"], "rises by this amount"
            else:
                hits, verb = max(agree["plus"], agree["minus"]), "moves by this amount"
            parts.append(f"balance {verb} on {hits} of {agree['rows']} rows that have a preceding balance")
            strong = strong and hits == agree["rows"] and agree["rows"] > 0
        elif role != "balance":
            parts.append("no balance column to test it against")
            strong = False
    elif role == "indicator":
        parts.append(f"values are only {sorted({v for v in col['values'] if v})}")
    else:
        parts.append(f"{filled} of {total} rows filled, {col['distinct']} distinct values")
        strong = filled > 0
    confidence = "high" if by_header and strong else ("medium" if by_header or strong else "low")
    return {"role": role, "role_label": ROLE_LABEL[role], "column": col["name"], "column_index": col["index"] + 1,
            "matched_by": "header and content" if by_header else "content only",
            "confidence": confidence, "evidence": "; ".join(parts)}


# ---------------------------------------------------------------- parsing rows
def _client_of(path: Path) -> str | None:
    parts = Path(_rel(path)).parts
    for anchor in ("this-week", "clients", "worked-examples"):
        if anchor in parts and parts.index(anchor) + 1 < len(parts) - 1:
            return parts[parts.index(anchor) + 1]
    return None


def _signed_amount(mapping: dict[str, dict[str, Any]], i: int) -> tuple[Decimal | None, str | None]:
    def num(role: str) -> Decimal | None:
        return mapping[role]["numbers"][i] if role in mapping else None

    amount, money_in, money_out = num("amount"), num("money_in"), num("money_out")
    if amount is not None:
        flag = mapping["indicator"]["values"][i].lower() if "indicator" in mapping else ""
        if flag in DEBIT_WORDS:
            return -abs(amount), None
        if flag in CREDIT_WORDS:
            return abs(amount), None
        return amount, None
    if money_in is not None and money_out is not None and money_in != 0 and money_out != 0:
        return abs(money_in) - abs(money_out), "both money in and money out are filled"
    if money_in is not None and money_in != 0:
        return abs(money_in), None
    if money_out is not None and money_out != 0:
        return -abs(money_out), None
    if money_in is not None or money_out is not None:
        return Decimal("0"), "amount is zero"
    return None, "no amount in any money column"


def _parse_rows(path: Path, data: list[tuple[int, list[str]]], mapping: dict[str, dict[str, Any]],
                client: str | None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    rel = _rel(path)
    rows: list[dict[str, Any]] = []
    problems: list[dict[str, Any]] = []
    date_col = mapping.get("date")

    def cell(role: str, i: int) -> str | None:
        return (mapping[role]["values"][i] or None) if role in mapping else None

    for i, (row_no, cells) in enumerate(data):
        day = parse_date(date_col["values"][i], date_col["date_format"]) if date_col else None
        amount, issue = _signed_amount(mapping, i)
        if day is None or amount is None:
            reason = "no readable date" if day is None else issue
            problems.append({"row": row_no, "reason": reason, "raw": " | ".join(c for c in cells if c)[:120]})
            continue
        if issue:
            problems.append({"row": row_no, "reason": issue, "raw": " | ".join(c for c in cells if c)[:120]})
        balance = mapping["balance"]["numbers"][i] if "balance" in mapping else None
        rows.append({
            "id": f"staged-{client or 'unknown'}-{path.stem}-{row_no:04d}",
            "client": client, "source": {"file": rel, "row": row_no}, "date": day.isoformat(),
            "description": cell("description", i) or "", "counterparty": None, "amount": float(amount),
            "currency": cell("currency", i), "balance": float(balance) if balance is not None else None,
            "bank_type_code": cell("type", i), "reference": cell("reference", i),
            "sort_code": cell("sort_code", i), "account_number": cell("account_number", i),
            "type": None, "documents": [], "status": "staged",
        })
    return rows, problems


# ---------------------------------------------------------------- self-checks
def _check_balance(rows: list[dict[str, Any]], has_balance: bool) -> dict[str, Any]:
    if not has_balance:
        return {"possible": False, "passed": None, "checked": 0, "breaks": [],
                "detail": "No balance column, so the amounts cannot be proved against a running balance."}
    ordered = [r for r in rows if r["balance"] is not None]
    descending = len(ordered) > 1 and ordered[0]["date"] > ordered[-1]["date"]
    if descending:
        ordered = list(reversed(ordered))
    breaks = []
    for prev, cur in zip(ordered, ordered[1:]):
        expected = Decimal(str(prev["balance"])) + Decimal(str(cur["amount"]))
        if abs(expected - Decimal(str(cur["balance"]))) >= PENNY:
            breaks.append({"row": cur["source"]["row"], "expected": float(expected), "found": cur["balance"]})
    checked = max(len(ordered) - 1, 0)
    opening = (Decimal(str(ordered[0]["balance"])) - Decimal(str(ordered[0]["amount"]))) if ordered else None
    return {"possible": True, "passed": checked > 0 and not breaks, "checked": checked, "breaks": breaks,
            "order": "newest first" if descending else "oldest first",
            "opening_balance": float(opening) if opening is not None else None,
            "closing_balance": ordered[-1]["balance"] if ordered else None,
            "detail": f"{checked - len(breaks)} of {checked} row-to-row steps follow from the amounts"}


def _check_dates(path: Path, rows: list[dict[str, Any]], date_col: dict[str, Any] | None) -> dict[str, Any]:
    if not rows:
        return {"passed": False, "first": None, "last": None, "out_of_range": [], "out_of_order": [],
                "detail": "No dated rows were read."}
    days = [date.fromisoformat(r["date"]) for r in rows]
    today = date.today()
    out_of_range = [r["source"]["row"] for r, d in zip(rows, days) if not EARLIEST_PLAUSIBLE <= d <= today]
    ascending = [b["source"]["row"] for a, b in zip(rows, rows[1:]) if b["date"] < a["date"]]
    descending = [b["source"]["row"] for a, b in zip(rows, rows[1:]) if b["date"] > a["date"]]
    out_of_order = min(ascending, descending, key=len)
    named = [parse_date(m, "%Y-%m-%d") for m in re.findall(r"\d{4}-\d{2}-\d{2}", path.name)]
    named = [d for d in named if d]
    outside_name = []
    if len(named) >= 2:
        outside_name = [r["source"]["row"] for r, d in zip(rows, days) if not min(named) <= d <= max(named)]
    detail = f"{min(days).isoformat()} to {max(days).isoformat()}, {'in order' if not out_of_order else 'NOT in order'}"
    if len(named) >= 2:
        detail += (f"; all inside the period in the file name ({min(named).isoformat()} to {max(named).isoformat()})"
                   if not outside_name else f"; {len(outside_name)} rows fall outside the period in the file name")
    return {"passed": not out_of_range and not out_of_order and not outside_name,
            "first": min(days).isoformat(), "last": max(days).isoformat(), "out_of_range": out_of_range,
            "out_of_order": out_of_order, "outside_filename_period": outside_name,
            "ambiguous_day_month": bool(date_col and date_col["ambiguous_day_month"]), "detail": detail}


def _known_lines(client: str | None) -> list[dict[str, Any]]:
    if not client or not KNOWN_LINES.exists():
        return []
    lines = []
    with KNOWN_LINES.open(encoding="utf-8") as handle:
        for raw in handle:
            if raw.strip():
                line = json.loads(raw)
                if line.get("client") == client:
                    lines.append(line)
    return lines


def _similar(a: str, b: str) -> bool:
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return False
    return a in b or b in a or SequenceMatcher(None, a, b).ratio() >= SIMILAR_DESCRIPTION


def _check_known(path: Path, rows: list[dict[str, Any]], client: str | None) -> dict[str, Any]:
    rel = _rel(path)
    known = [k for k in _known_lines(client) if k.get("source", {}).get("file") != rel]
    by_key: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for line in known:
        by_key.setdefault((line["date"], round(line["amount"] * 100)), []).append(line)
    duplicates, mirrors = [], []
    for row in rows:
        pence = round(row["amount"] * 100)
        for line in by_key.get((row["date"], pence), []):
            if _similar(row["description"], line.get("description", "")):
                duplicates.append({"row": row["source"]["row"], "known": line["source"], "known_id": line["id"]})
                break
        day = date.fromisoformat(row["date"])
        for offset in range(-MIRROR_WINDOW_DAYS, MIRROR_WINDOW_DAYS + 1):
            hits = by_key.get(((day + timedelta(days=offset)).isoformat(), -pence), [])
            if hits and pence:
                mirrors.append({"row": row["source"]["row"], "known": hits[0]["source"], "known_id": hits[0]["id"],
                                "known_description": hits[0].get("description", ""), "amount": row["amount"]})
                break
    known_dates = sorted(k["date"] for k in known)
    overlap = 0
    if rows and known_dates:
        first, last = min(r["date"] for r in rows), max(r["date"] for r in rows)
        overlap = sum(1 for d in known_dates if first <= d <= last)
    return {"known_lines": len(known), "known_first": known_dates[0] if known_dates else None,
            "known_last": known_dates[-1] if known_dates else None, "known_in_file_period": overlap,
            "known_files": sorted({k["source"]["file"] for k in known}),
            "duplicates": duplicates, "possible_transfers": mirrors}


def _check_account(rows: list[dict[str, Any]], client: str | None) -> dict[str, Any]:
    """Is the sort code + account number in the file one we already hold for this client?"""
    seen = sorted({(r["sort_code"] or "", r["account_number"] or "") for r in rows} - {("", "")})
    held: list[str] = []
    register = REPO / "clients" / (client or "") / "bank" / "accounts.json"
    if client and register.exists():
        try:
            accounts = json.loads(register.read_text(encoding="utf-8")).get("Data", {}).get("Account", [])
        except (json.JSONDecodeError, AttributeError):
            accounts = []
        held = [ident.get("Identification", "") for acc in accounts for ident in acc.get("Account", [])]
    in_file = [re.sub(r"\D", "", s) + re.sub(r"\D", "", a) for s, a in seen]
    return {"in_file": [f"{s} {a}".strip() for s, a in seen], "held": held,
            "register": _rel(register) if held else None,
            "matches_held": bool(in_file) and bool(held) and all(i in held for i in in_file),
            "comparable": bool(in_file) and bool(held)}


# ---------------------------------------------------------------- the general reader
def sniff(path: str | Path) -> dict[str, Any]:
    """Read a tabular file of unknown layout; return mapping, rows, evidence and self-checks."""
    path = Path(path)
    if not path.is_absolute():
        path = REPO / path
    grid = _read_grid(path)
    rows = [(n, cells) for n, cells in grid["rows"]]
    header_index = _find_header(rows)
    if header_index is None:
        first = next((i for i, (_, cells) in enumerate(rows) if any(_is_value(c) for c in cells)), 0)
        width = max((len(cells) for _, cells in rows), default=0)
        names, body, header_row, preamble = [f"column {i + 1}" for i in range(width)], rows[first:], None, rows[:first]
    else:
        header_row, header_cells = rows[header_index]
        names = [name or f"column {i + 1}" for i, name in enumerate(header_cells)]
        body, preamble = rows[header_index + 1:], rows[:header_index]
    width = len(names)
    data = [(n, (cells + [""] * width)[:width]) for n, cells in body if any(cells)]
    cols = [_profile(names[i], i, [cells[i] for _, cells in data]) for i in range(width)]
    by_header, rejected = _assign_by_header(cols) if header_index is not None else ({}, [])
    mapping = _assign_by_content(cols, by_header)
    client = _client_of(path)
    parsed, problems = _parse_rows(path, data, mapping, client)
    used = {c["index"] for c in mapping.values()}
    unassigned = [{"column": c["name"], "column_index": c["index"] + 1, "filled": c["filled"],
                   "sample": next((v for v in c["values"] if v), "")} for c in cols if c["index"] not in used]
    has_amount = any(r in mapping for r in ("amount", "money_in", "money_out"))
    missing = [ROLE_LABEL[r] for r in ("date", "description") if r not in mapping] + ([] if has_amount else ["any amount column"])
    return {
        "file": _rel(path), "client": client, "container": grid["container"], "encoding": grid["encoding"],
        "delimiter": grid["delimiter"], "header_row": header_row,
        "preamble_rows": [n for n, cells in preamble if any(cells)],
        "columns": names, "signature": "|".join(_norm(n) for n in names),
        "mapping": {role: col["name"] for role, col in mapping.items()},
        "evidence": [_evidence(role, col, mapping, role in by_header) for role, col in mapping.items()],
        "header_rejections": rejected, "unassigned": unassigned, "missing_roles": missing,
        "data_rows": len(data), "rows": parsed, "row_problems": problems,
        "checks": {
            "balance": _check_balance(parsed, "balance" in mapping),
            "dates": _check_dates(path, parsed, mapping.get("date")),
            "known": _check_known(path, parsed, client),
            "account": _check_account(parsed, client),
        },
    }


# ---------------------------------------------------------------- the quest
def _is_tabular(path: Path) -> bool:
    if path.suffix.lower() in (".csv", ".tsv", ".xlsx"):
        return True
    return False


def _layout_library() -> dict[str, dict[str, set[str]]]:
    """Header signatures of every tabular file already held: signature -> client -> files."""
    library: dict[str, dict[str, set[str]]] = {}
    for root in (REPO / "clients", REPO / "worked-examples"):
        if not root.exists():
            continue
        for path in sorted(root.rglob("*")):
            if not path.is_file() or not _is_tabular(path):
                continue
            try:
                grid = _read_grid(path)
            except Exception:  # noqa: BLE001 - an unreadable old file just teaches us nothing
                continue
            index = _find_header(grid["rows"])
            if index is None:
                continue
            signature = "|".join(_norm(n) for n in grid["rows"][index][1])
            library.setdefault(signature, {}).setdefault(_client_of(path) or "?", set()).add(_rel(path))
    return library


def _name_shape(name: str) -> str:
    return re.sub(r"\d+", "#", name.lower())


def _prior_same_kind(path: Path, client: str) -> list[str]:
    """Earlier files from this client with the same extension in the same folder, or the same name shape."""
    base = REPO / "clients" / client
    if not base.exists():
        return []
    parts = Path(_rel(path)).parts
    sub = parts[2] if len(parts) > 3 else None
    found = []
    for old in sorted(base.rglob(f"*{path.suffix}")):
        old_parts = old.relative_to(base).parts
        same_folder = sub is not None and old_parts[0] == sub
        if same_folder or _name_shape(old.name) == _name_shape(path.name):
            found.append(_rel(old))
    return found


def _first_name(client: str) -> str:
    """The client's first name, taken from the WhatsApp export folder name; else the client id."""
    for folder in sorted((REPO / "this-week" / client).glob("whatsapp/*")):
        match = re.match(r"WhatsApp Chat (?:- |with )(\w+)", folder.name)
        if match:
            return match.group(1)
    return client


def _money(value: float | None) -> str:
    return "n/a" if value is None else f"{'-' if value < 0 else ''}£{abs(value):,.2f}"


def _row(label: str, value: str, note: str = "", sources: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"label": label, "value": value, "note": note, "sources": sources or []}


def _src(file: str, row: int | None = None) -> dict[str, Any]:
    return {"file": file, "row": row if row is not None else 1}


def _inventory(library: dict[str, dict[str, set[str]]]) -> list[dict[str, Any]]:
    """Every data file under this-week/, with whether its layout is one this client has sent before."""
    items: list[dict[str, Any]] = []
    seen_hash: dict[str, str] = {}
    root = REPO / "this-week"
    paths = sorted((p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in DATA_EXT),
                   key=lambda p: ("whatsapp" in p.parts, _rel(p)))
    for path in paths:
        rel, client = _rel(path), _client_of(path) or "?"
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        item: dict[str, Any] = {"file": rel, "client": client, "tabular": _is_tabular(path), "status": "", "note": "",
                                "copy_of": seen_hash.get(digest), "sniff": None, "is_new": False}
        if item["copy_of"]:
            item["status"] = "duplicate copy"
            item["note"] = f"Byte-identical to {item['copy_of']}; read once, not twice."
            items.append(item)
            continue
        seen_hash[digest] = rel
        prior = _prior_same_kind(path, client)
        if not item["tabular"]:
            item["status"] = "recognised file type" if prior else "new file type for this client"
            item["is_new"] = not prior
            item["note"] = ((f"Same kind of file as {prior[-1]} ({len(prior)} earlier). " if prior else
                             f"{client} has not sent a {path.suffix} file here before. ")
                            + "Not a table, so the layout sniffer did not open it.")
            items.append(item)
            continue
        try:
            result = sniff(path)
        except Exception as exc:  # noqa: BLE001 - report the file as unreadable rather than hide it
            item["status"], item["note"], item["is_new"] = "could not be opened", f"{type(exc).__name__}: {exc}", True
            items.append(item)
            continue
        item["sniff"] = result
        owners = library.get(result["signature"], {})
        if client in owners:
            item["status"] = "recognised layout"
            item["note"] = f"Same column headings as {sorted(owners[client])[-1]}, which {client} sent before."
        else:
            item["is_new"] = True
            others = sorted(owners)
            folder = REPO / "clients" / client / Path(rel).parts[2] if len(Path(rel).parts) > 3 else None
            sent_before = sorted({p.suffix for p in folder.iterdir() if p.is_file()} if folder and folder.is_dir() else []) or ["nothing"]
            item["status"] = "NEW layout for this client"
            item["note"] = (f"{client} has never sent these column headings (earlier files in this folder: "
                            f"{', '.join(sent_before)}). "
                            + (f"The same headings are familiar from {', '.join(others)} "
                               f"({sum(len(v) for v in owners.values())} files), so the reader has an independent check."
                               if others else "No client has sent these headings before."))
        items.append(item)
    return items


def analyse() -> dict[str, Any]:
    library = _layout_library()
    items = _inventory(library)
    new_tables = [i for i in items if i["is_new"] and i["sniff"]]
    sections: list[dict[str, Any]] = []
    assumptions = [
        "Only data files (.csv, .tsv, .xlsx, .json, .pdf) under this-week/ are listed; photos, voice notes, chats and emails are messages, not ledgers.",
        "A layout counts as 'recognised' only when this same client has sent the same column headings before; headings seen from other clients are evidence, not permission.",
        "Money out is stored as a negative amount and money in as a positive amount, as in schema/transaction.schema.json.",
        "Nothing read here is classified (type is left empty) or posted; rows are staged with their source row numbers.",
    ]
    questions: list[dict[str, str]] = []

    sections.append({"heading": "Files that arrived this week", "rows": [
        _row(i["file"], i["status"] + (f" - {len(i['sniff']['rows'])} rows read" if i["sniff"] else ""),
             i["note"], [_src(i["file"], i["sniff"]["header_row"] if i["sniff"] else None)])
        for i in items]})

    if not new_tables:
        verdict = "No tabular file under this-week/ uses a layout that its client has not sent before."
        held = "Nothing is staged by this check."
        sections.append({"heading": "What needs a person", "rows": []})
        return {"id": QUEST_ID, "title": TITLE, "verdict": verdict, "held": held, "sections": sections,
                "assumptions": assumptions, "questions": questions}

    item = new_tables[0]
    res, file, client = item["sniff"], item["file"], item["client"]
    checks, rows = res["checks"], res["rows"]
    head = [_src(file, res["header_row"])]
    name = _first_name(client)

    how = [_row("How the file was opened",
                f"{res['container']}, encoding {res['encoding']}, delimiter {res['delimiter']!r}",
                f"Header found on row {res['header_row']}; {len(res['preamble_rows'])} preamble rows before it; "
                f"{res['data_rows']} data rows, {len(rows)} parsed.", head)]
    for ev in res["evidence"]:
        how.append(_row(f"Column {ev['column_index']} '{ev['column']}' -> {ev['role_label']}",
                        f"{ev['confidence']} confidence ({ev['matched_by']})", ev["evidence"], head))
    sections.append({"heading": "How the new file was read", "rows": how})

    bal, dates, known, account = checks["balance"], checks["dates"], checks["known"], checks["account"]
    selfchecks = []
    if bal["possible"]:
        selfchecks.append(_row(
            "Running balance follows from the amounts",
            "PASS" if bal["passed"] else f"FAIL - {len(bal['breaks'])} breaks",
            f"{bal['detail']} ({bal['order']}). Implied opening balance {_money(bal['opening_balance'])}, "
            f"closing balance {_money(bal['closing_balance'])}."
            + ("".join(f" Row {b['row']}: expected {_money(b['expected'])}, file says {_money(b['found'])}." for b in bal["breaks"][:5])),
            [_src(file, b["row"]) for b in bal["breaks"][:10]] or [_src(file, rows[0]["source"]["row"]), _src(file, rows[-1]["source"]["row"])]))
    else:
        selfchecks.append(_row("Running balance follows from the amounts", "NOT POSSIBLE", bal["detail"], head))
    selfchecks.append(_row(
        "Dates plausible and in order", "PASS" if dates["passed"] else "CHECK",
        dates["detail"] + (". Day and month are interchangeable on every row, so day-first (UK) was assumed"
                           if dates.get("ambiguous_day_month") else ""),
        [_src(file, r) for r in (dates["out_of_range"] + dates["out_of_order"])[:10]] or head))
    selfchecks.append(_row(
        "Duplicates of lines already held", "none" if not known["duplicates"] else f"{len(known['duplicates'])} duplicates",
        f"Compared on same date, same amount and similar description against {known['known_lines']} lines already held for "
        f"{client} ({known['known_first']} to {known['known_last']}).",
        [_src(file, d["row"]) for d in known["duplicates"][:10]] + [_src(f) for f in known["known_files"]]))
    selfchecks.append(_row(
        "Overlap with the period already held",
        f"{known['known_in_file_period']} held lines fall inside this file's dates",
        "The period overlaps what we hold, yet no line repeats - consistent with a different account rather than a re-send."
        if known["known_in_file_period"] and not known["duplicates"] else
        ("Overlapping period AND repeated lines: part of this file may already be in the books." if known["duplicates"]
         else "No overlap with the period already held."),
        [_src(f) for f in known["known_files"]]))
    if account["in_file"]:
        selfchecks.append(_row(
            "Account in the file vs accounts held for this client",
            ", ".join(account["in_file"]) + (" - matches" if account["matches_held"] else " - NOT an account we hold"),
            (f"Accounts on file for {client}: {', '.join(account['held'])}." if account["comparable"]
             else "No account register for this client to compare against."),
            [_src(file, rows[0]["source"]["row"])] + ([_src(account["register"])] if account["register"] else [])))
    if known["possible_transfers"]:
        mirrors = known["possible_transfers"]
        selfchecks.append(_row(
            "Lines that mirror a line already held (opposite sign, within 3 days)", f"{len(mirrors)} lines",
            "Possible transfers between accounts; first: row "
            f"{mirrors[0]['row']} {_money(mirrors[0]['amount'])} vs held '{mirrors[0]['known_description']}'.",
            [s for m in mirrors[:5] for s in (_src(file, m["row"]), m["known"])]))
    selfchecks.append(_row(
        "Columns the reader could not assign",
        "none" if not res["unassigned"] else ", ".join(f"'{u['column']}'" for u in res["unassigned"]),
        "Every column has a role." if not res["unassigned"] else
        "; ".join(f"'{u['column']}' ({u['filled']} filled, e.g. {u['sample']!r})" for u in res["unassigned"]), head))
    selfchecks.append(_row(
        "Rows that could not be read", "none" if not res["row_problems"] else f"{len(res['row_problems'])} rows",
        "; ".join(f"row {p['row']}: {p['reason']}" for p in res["row_problems"][:8]) or
        f"All {res['data_rows']} data rows produced a dated, signed amount.",
        [_src(file, p["row"]) for p in res["row_problems"][:10]] or head))
    sections.append({"heading": "Self-checks", "rows": selfchecks})

    sections.append({"heading": "First rows as read", "rows": [
        _row(f"Row {r['source']['row']} - {r['date']}", _money(r["amount"]),
             f"{r['description']}" + (f" [{r['bank_type_code']}]" if r["bank_type_code"] else "")
             + (f"; balance after {_money(r['balance'])}" if r["balance"] is not None else ""),
             [r["source"]]) for r in rows[:SAMPLE_ROWS]]})

    money_in = sum(r["amount"] for r in rows if r["amount"] > 0)
    money_out = sum(r["amount"] for r in rows if r["amount"] < 0)
    person = [_row("Confirm the column mapping", f"{len(res['evidence'])} columns mapped, {len(res['unassigned'])} unassigned",
                   f"{len(rows)} lines ({_money(money_in)} in, {_money(money_out)} out) stay staged until confirmed.", head)]
    questions.append({"ask": "Tom", "question": (
        f"{file} is a layout {client} has never sent. I read {len(rows)} rows as: "
        + "; ".join(f"'{e['column']}' = {e['role_label']}" for e in res["evidence"])
        + ". Is that mapping right, so the lines can go into the books?")})
    if account["comparable"] and not account["matches_held"]:
        person.append(_row("An account we do not hold", ", ".join(account["in_file"]),
                           f"Not in {account['register']}. Someone must decide whether this account belongs in {client}'s books.",
                           [_src(file, rows[0]["source"]["row"]), _src(account["register"])]))
        questions.append({"ask": name, "question": (
            f"The file you sent is for account {', '.join(account['in_file'])}, which we do not have on record. "
            "Is it a business account, and how long has money been going into it?")})
        questions.append({"ask": "Fiona", "question": (
            f"{name}'s file covers {dates['first']} to {dates['last']} for an account not on our records. "
            "Should this account be brought into the books for the period, and do we need earlier statements for it?")})
    if "currency" not in res["mapping"]:
        person.append(_row("Currency is not stated in the file", "left empty",
                           "No currency column and no symbol in the amounts; the reader does not guess one.", head))
        questions.append({"ask": "Tom", "question": f"{file} states no currency. Confirm it is a pound account before posting."})
    if dates.get("ambiguous_day_month"):
        person.append(_row("Day/month order", "assumed day-first", "Every date would also parse month-first.", head))
    for label, problem_rows in (("Balance breaks", [b["row"] for b in bal["breaks"]]),
                                ("Possible duplicates", [d["row"] for d in known["duplicates"]]),
                                ("Unreadable rows", [p["row"] for p in res["row_problems"]])):
        if problem_rows:
            person.append(_row(label, f"{len(problem_rows)} rows", "Check these rows against the bank's own statement.",
                               [_src(file, r) for r in problem_rows[:10]]))
    if known["possible_transfers"]:
        person.append(_row("Possible transfers between accounts", f"{len(known['possible_transfers'])} lines",
                           "Opposite-sign matches with lines already held; must not be counted as income or cost twice.",
                           [_src(file, m["row"]) for m in known["possible_transfers"][:10]]))
    for extra in new_tables[1:]:
        person.append(_row("Another new layout", extra["file"], extra["note"], [_src(extra["file"])]))
    sections.append({"heading": "What needs a person", "rows": person})

    checks_ok = bool(bal["passed"]) and dates["passed"] and not known["duplicates"] and not res["row_problems"]
    verdict = (
        f"{file} is a layout {client} has never sent ({res['container']}, {len(res['columns'])} columns). "
        f"{len(rows)} of {res['data_rows']} rows were read with no code change and "
        + ("the self-checks passed: the running balance follows on every row, dates are in order and nothing duplicates what we hold."
           if checks_ok else "at least one self-check needs a person - see Self-checks.")
        + (f" The account ({', '.join(account['in_file'])}) is not one we hold for {client}."
           if account["comparable"] and not account["matches_held"] else ""))
    held = (f"The {len(rows)} lines are staged, not posted to the books, until Tom confirms the column mapping"
            + (f" and {name} confirms what the account is." if account["comparable"] and not account["matches_held"] else "."))
    return {"id": QUEST_ID, "title": TITLE, "verdict": verdict, "held": held, "sections": sections,
            "assumptions": assumptions, "questions": questions}


def get_result() -> dict[str, Any]:
    global _cache  # noqa: PLW0603 - computed once, lazily
    if _cache is None:
        _cache = analyse()
    return _cache


@router.get("/newlayout")
def newlayout() -> dict[str, Any]:
    return get_result()
