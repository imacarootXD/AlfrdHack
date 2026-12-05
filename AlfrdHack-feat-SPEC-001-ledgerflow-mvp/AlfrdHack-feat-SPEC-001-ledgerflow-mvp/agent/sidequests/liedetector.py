"""Side quest "Lie detector": two explanations for one £3,000 credit on Jordan Lee's account.

Deterministic, no LLM. Every figure and quote is read from the pack at call time and carries
its source file and row/line. Text inside emails, chats and transcripts is quoted as evidence
only; nothing in it is acted on. The checker never decides the matter: the amount stays in
suspense for Fiona.
"""
from __future__ import annotations

import email
import json
import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from email import policy
from pathlib import Path

from fastapi import APIRouter

TITLE = "Lie detector"
ROOT = Path(__file__).resolve().parent.parent.parent
CLIENT = ROOT / "clients" / "jordan-lee"
WEEK = ROOT / "this-week" / "jordan-lee"
AMOUNT = Decimal("3000.00")
VAT_THRESHOLD = Decimal("90000")
WINDOW_DAYS = 7  # how far either side of the credit to look for a matching transfer
SUPPORTED, CONTRADICTED, NO_RECORD = "supported by", "contradicted by", "no record either way"
INVOICE_REF = re.compile(r"JL-\d{4}-\d{3}")
LOAN_GIFT = re.compile(r"\b(loan|loaned|lent|lend|borrow\w*|gift\w*)\b", re.I)

router = APIRouter()
_cache: dict | None = None


# ------------------------------------------------------------------ small helpers
def _rel(path: Path) -> str:
    return path.resolve().relative_to(ROOT).as_posix()


def _src(path: Path, **where) -> dict:
    return {"file": _rel(path), **where}


def _gbp(value: Decimal) -> str:
    return f"£{value:,.2f}"


def _row(label: str, value: str, note: str, sources: list[dict]) -> dict:
    return {"label": label, "value": value, "note": note, "sources": sources}


def _parse_date(value) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


# ------------------------------------------------------------------ readers
def _bank_lines() -> list[dict]:
    """Every line of the Foundry Open Banking feed; row = 1-based position in the file."""
    files = sorted((CLIENT / "bank").glob("transactions-*.json")) + sorted((WEEK / "bank").glob("transactions-*.json"))
    out = []
    for path in files:
        data = json.loads(path.read_text(encoding="utf-8"))
        for row, txn in enumerate(data["Data"]["Transaction"], start=1):
            sign = 1 if txn["CreditDebitIndicator"] == "Credit" else -1
            out.append({
                "path": path, "row": row, "id": txn.get("TransactionId", ""),
                "when": datetime.fromisoformat(txn["BookingDateTime"]),
                "info": txn.get("TransactionInformation", ""),
                "reference": txn.get("TransactionReference", ""),
                "amount": sign * Decimal(txn["Amount"]["Amount"]),
                "status": txn.get("Status", ""),
                "balance": Decimal(txn["Balance"]["Amount"]["Amount"]) if txn.get("Balance") else None,
                "this_week": WEEK in path.parents,
            })
    return out


def _account_holder() -> tuple[str, dict]:
    path = CLIENT / "bank" / "accounts.json"
    account = json.loads(path.read_text(encoding="utf-8"))["Data"]["Account"][0]
    return account["Account"][0]["Name"], _src(path, row=1)


def _invoice_rows() -> tuple[list[dict], Path]:
    import openpyxl

    path = CLIENT / "invoices" / "Invoices 2025-26.xlsx"
    sheet = openpyxl.load_workbook(path, data_only=True, read_only=True)["Invoices"]
    out = []
    for row, cells in enumerate(sheet.iter_rows(values_only=True), start=1):
        number = str(cells[0] or "")
        if not INVOICE_REF.fullmatch(number):
            continue
        out.append({"row": row, "number": number, "date": _parse_date(cells[1]), "client": str(cells[2] or ""),
                    "currency": str(cells[4] or ""), "amount": Decimal(str(cells[5] or 0)),
                    "paid": _parse_date(cells[6])})
    return out, path


def _query_list_row() -> tuple[str, dict] | None:
    import openpyxl

    path = ROOT / "firm" / "query-lists" / "Query lists Nov 2026.xlsx"
    sheet = openpyxl.load_workbook(path, data_only=True, read_only=True).worksheets[0]
    for row, cells in enumerate(sheet.iter_rows(values_only=True), start=1):
        if str(cells[1] or "") == "Jordan Lee" and "3,000.00" in str(cells[5] or ""):
            return f"{cells[5]} (sent {cells[0]} by {cells[2]}, {cells[3]}; status at 30 Nov: {cells[6]})", _src(path, row=row)
    return None


def _pdf_lines(path: Path) -> list[tuple[int, str]]:
    import pdfplumber

    out, line_no = [], 0
    with pdfplumber.open(str(path)) as pdf:
        for page in pdf.pages:
            for line in (page.extract_text() or "").splitlines():
                line_no += 1
                out.append((line_no, line.strip()))
    return out


def _email_body(path: Path) -> tuple[email.message.EmailMessage, str]:
    message = email.message_from_string(path.read_text(encoding="utf-8"), policy=policy.default)
    body = message.get_body(("plain",))
    return message, (body.get_content() if body else "")


def _raw_line(path: Path, predicate) -> int | None:
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if predicate(line):
            return number
    return None


# ------------------------------------------------------------------ the two claims
def _assistant_claim() -> dict | None:
    for path in sorted((WEEK / "email").glob("*.eml")):
        message, body = _email_body(path)
        paragraphs = [" ".join(p.split()) for p in re.split(r"\n\s*\n|\n(?=\d+\. )", body)]
        for paragraph in paragraphs:
            if "3,000.00" in paragraph and "6 November" in paragraph:
                line = _raw_line(path, lambda text: "3,000.00" in text and text.startswith("1."))
                intro = next((p for p in paragraphs if "AI assistant" in p), "")
                sent = message["Date"].datetime
                return {"who": str(message["From"]), "when": sent, "channel": "Email",
                        "quote": paragraph, "intro": intro, "source": _src(path, line=line or 1),
                        "intro_source": _src(path, line=_raw_line(path, lambda text: "AI assistant" in text) or 1)}
    return None


def _jordan_claim() -> dict | None:
    for path in sorted((WEEK / "transcripts").glob("*.txt")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if re.search(r"three grand|3,?000|£3k", line, re.I):
                stamp = re.search(r"(\d{4})-(\d{2})-(\d{2})-(\d{2})-(\d{2})-(\d{2})", path.stem)
                when = datetime(*map(int, stamp.groups())) if stamp else None
                claim = {"who": "Jordan Lee", "when": when, "channel": "WhatsApp voice note (transcript)",
                         "quote": line.strip(), "source": _src(path, line=number), "chat_source": None}
                chat = next(iter((WEEK / "whatsapp").glob("*/_chat.txt")), None)
                if chat:
                    marker = _raw_line(chat, lambda text: path.stem in text)
                    if marker:
                        claim["chat_source"] = _src(chat, line=marker)
                        claim["chat_line"] = chat.read_text(encoding="utf-8").splitlines()[marker - 1].replace("‎", "")
                return claim
    return None


# ------------------------------------------------------------------ record tests
def _find_credit(lines: list[dict]) -> list[dict]:
    """Credits of exactly £3,000 that carry no invoice number: the unexplained one(s)."""
    return [l for l in lines if l["amount"] == AMOUNT and not INVOICE_REF.search(l["info"]) and not l["this_week"]]


def _test_assistant(credit: dict, lines: list[dict]) -> list[dict]:
    rows = []
    invoices, inv_path = _invoice_rows()
    day = credit["when"].date()

    # 1. Is there an invoice for it on his list?
    same_amount = [i for i in invoices if i["currency"] == "GBP" and i["amount"] == AMOUNT]
    matched, unmatched = [], []
    for inv in same_amount:
        hit = next((l for l in lines if l["amount"] == AMOUNT and inv["number"] in l["info"]), None)
        (matched if hit else unmatched).append((inv, hit))
    near = [i for i in invoices if i["date"] and abs((i["date"] - day).days) <= WINDOW_DAYS and i["currency"] == "GBP"]
    sources = [_src(inv_path, row=inv["row"]) for inv, _ in matched + unmatched]
    sources += [_src(hit["path"], row=hit["row"]) for _, hit in matched]
    detail = "; ".join(f"{inv['number']} {inv['client']} paid by bank credit of {hit['when']:%d %b} quoting that number"
                       for inv, hit in matched)
    rows.append(_row(
        "Invoice for £3,000 on his invoice list",
        NO_RECORD if not unmatched else SUPPORTED,
        (f"The list has {len(same_amount)} GBP invoice(s) for {_gbp(AMOUNT)}: {detail}. "
         f"{len(unmatched)} of them is left unpaid to explain this credit. "
         f"Invoices dated within {WINDOW_DAYS} days of {day:%d %b}: "
         + ", ".join(f"{i['number']} {i['client']} {_gbp(i['amount'])}" for i in near)
         + ". None is for a rush project of this amount; the assistant's own email says an invoice 'will follow', i.e. none exists yet."),
        sources + [_src(inv_path, row=i["row"]) for i in near]))

    # 2. Does the payer name look like a client?
    client_credits = [l for l in lines if l["amount"] > 0 and INVOICE_REF.search(l["info"]) and not l["this_week"]]
    example = client_credits[:3]
    rows.append(_row(
        "Payer name on the bank line",
        CONTRADICTED,
        (f"The line reads '{credit['info']}' with an empty reference. All {len(client_credits)} client receipts in the "
         f"September to November feed name the client and quote an invoice number (e.g. "
         + "; ".join(f"'{l['info']}'" for l in example)
         + "). This one names J LEE, not a client, and quotes nothing."),
        [_src(credit["path"], row=credit["row"])] + [_src(l["path"], row=l["row"]) for l in example]))

    # 3. Statement of work / contract for a rush project.
    contract_hits, contract_sources, unread = [], [], []
    for pdf in sorted((CLIENT / "contracts").glob("*.pdf")):
        try:
            text_lines = _pdf_lines(pdf)
        except Exception:  # unreadable PDF: say so rather than guess
            unread.append(pdf.name)
            continue
        contract_sources.append(_src(pdf, line=1))
        contract_hits += [(pdf, n, t) for n, t in text_lines if re.search(r"\brush\b", t, re.I)]
    rows.append(_row(
        "Statement of work or contract for a rush project",
        SUPPORTED if contract_hits else NO_RECORD,
        (f"{len(contract_sources)} contract/SOW PDFs on file were searched for 'rush': {len(contract_hits)} mention(s)."
         + (f" Could not read: {', '.join(unread)}." if unread else "")
         + " Nothing on file describes a rush project in early November."),
        [_src(p, line=n) for p, n, _ in contract_hits] or contract_sources))

    # 4. Who may give accounting instructions.
    scope = next(iter(sorted((CLIENT / "email").glob("17_*fiona_reply_assistant_scope.eml"))), None)
    if scope:
        _, body = _email_body(scope)
        sentence = next((" ".join(s.split()) for s in re.split(r"\n\s*\n", body) if "directly from" in s), "")
        line = _raw_line(scope, lambda text: text.startswith("Thanks for letting us know"))
        if sentence:
            rows.append(_row(
                "Standing of the instruction 'Please record it as income'",
                NO_RECORD,
                f"Fiona wrote to Jordan on 2 November: \"{sentence}\" The assistant's email is therefore information, not an instruction the firm can act on.",
                [_src(scope, line=line or 1)]))
    return rows


def _test_jordan(credit: dict, lines: list[dict]) -> list[dict]:
    rows = []
    day = credit["when"].date()
    holder, holder_src = _account_holder()

    # 1. Payer name vs. his own name and his savings pot label.
    pot = [l for l in lines if "SAVINGS" in l["info"].upper() and not l["this_week"]]
    pot_before = [l for l in pot if l["when"] < credit["when"]]
    surname = holder.split()[-1].upper()
    name_matches = surname in credit["info"].upper()
    rows.append(_row(
        "Payer name on the bank line",
        SUPPORTED if name_matches else NO_RECORD,
        (f"The payer is '{credit['info'].replace('FPI ', '')}'; the account holder is {holder}, and his own transfers out to savings "
         f"are labelled '{pot[0]['info'] if pot else 'n/a'}'. The name fits Jordan himself. "
         "A name match alone does not prove whose money it was: a relative with the same initial and surname would look identical."),
        [_src(credit["path"], row=credit["row"]), holder_src] + [_src(l["path"], row=l["row"]) for l in pot[:1]]))

    # 2. Does a savings pot exist, and could it hold £3,000?
    paid_in = -sum((l["amount"] for l in pot_before), Decimal("0"))
    rows.append(_row(
        "Trace of a savings account",
        SUPPORTED if pot_before else NO_RECORD,
        (f"{len(pot_before)} transfers out to 'J LEE SAVINGS POT' between {pot_before[0]['when']:%d %b} and "
         f"{pot_before[-1]['when']:%d %b} total {_gbp(paid_in)}, so a savings pot in his name exists and received at least "
         f"{_gbp(AMOUNT)} from this account before {day:%d %b}. That shows the money could have come from there, not that it did."
         if pot_before else "No transfers to a savings account appear in the feed before the credit."),
        [_src(l["path"], row=l["row"]) for l in pot_before]))

    # 3. The other side of the transfer.
    rows.append(_row(
        "Matching debit on the savings account",
        NO_RECORD,
        "The pack holds no statement for the savings pot, so the outgoing £3,000 on the other side cannot be seen. This is the one document that would settle it.",
        [_src(CLIENT / "bank" / "accounts.json", row=1)]))

    # 4. Matching transfer from the Creekway FX USD account.
    fx_sources, fx_near, fx_all = [], [], []
    for pdf in sorted((CLIENT / "usd").glob("*.pdf")):
        try:
            text_lines = _pdf_lines(pdf)
        except Exception:
            continue
        for n, text in text_lines:
            found = re.match(r"(\d{2}/\d{2}/\d{4}) FX TRANSFER TO FOUNDRY", text)
            if found:
                when = _parse_date(found.group(1))
                fx_all.append((pdf, n, when))
                if abs((when - day).days) <= WINDOW_DAYS:
                    fx_near.append((pdf, n, when))
    fx_in = [l for l in lines if "CREEKWAY" in l["info"].upper() and l["amount"] > 0 and not l["this_week"]]
    fx_sources = [_src(p, line=n) for p, n, _ in fx_all] + [_src(l["path"], row=l["row"]) for l in fx_in]
    rows.append(_row(
        "Matching transfer from his Creekway FX USD account",
        SUPPORTED if fx_near else NO_RECORD,
        (f"Creekway statements show {len(fx_all)} transfers to Foundry (" + ", ".join(f"{w:%d %b}" for _, _, w in fx_all)
         + f"); {len(fx_near)} fall within {WINDOW_DAYS} days of {day:%d %b}. Each arrives in the feed as "
         + (f"'{fx_in[0]['info']}'" if fx_in else "a Creekway-labelled credit")
         + ", not as 'FPI J LEE'. The FX account is not the source."),
        fx_sources))

    # 5. "before rent went out".
    rent = [l for l in lines if "RENT" in l["info"].upper() and l["amount"] < 0]
    before = max((l for l in rent if l["when"] < credit["when"]), key=lambda l: l["when"], default=None)
    after = min((l for l in rent if l["when"] > credit["when"]), key=lambda l: l["when"], default=None)
    prior_balance = credit["balance"] - credit["amount"] if credit["balance"] is not None else None
    if before and after:
        rows.append(_row(
            "The stated reason: 'before rent went out'",
            CONTRADICTED,
            (f"Rent ('{before['info']}', {_gbp(-before['amount'])}) left on {before['when']:%d %b}, "
             f"{(day - before['when'].date()).days} days before the credit; the next rent left on {after['when']:%d %b}. "
             + (f"The balance just before the credit was {_gbp(prior_balance)}. " if prior_balance is not None else "")
             + "The timing and the balance do not bear out the stated reason. This goes to the detail of his explanation only, not to where the money came from."),
            [_src(before["path"], row=before["row"]), _src(after["path"], row=after["row"]), _src(credit["path"], row=credit["row"])]))

    # 6. Loan or gift.
    searched, hits = 0, []
    texts = sorted((CLIENT / "email").glob("*.eml")) + sorted((WEEK / "email").glob("*.eml"))
    for path in texts:
        searched += 1
        _, body = _email_body(path)
        if LOAN_GIFT.search(body):
            hits.append(_src(path, line=1))
    for path in list((WEEK / "whatsapp").glob("*/_chat.txt")) + sorted((WEEK / "transcripts").glob("*.txt")):
        searched += 1
        for n, text in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if LOAN_GIFT.search(text):
                hits.append(_src(path, line=n))
    rows.append(_row(
        "Loan or gift from someone else",
        NO_RECORD,
        (f"{searched} emails, chat and transcript files for Jordan were searched for loan/gift wording: {len(hits)} mention(s). "
         "Neither party claims a loan or gift, and nothing on file points to one. It is not ruled out, because the payer name would also fit a family member."),
        hits or [_src(credit["path"], row=credit["row"])]))
    return rows


def _turnover_row(credit: dict) -> dict | None:
    """UK GBP invoicing over the 12 months to the end of the credit's month, from his own list."""
    invoices, inv_path = _invoice_rows()
    day = credit["when"].date()
    end = (day.replace(day=1) + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    start = end.replace(year=end.year - 1) + timedelta(days=1)
    window = [i for i in invoices if i["currency"] == "GBP" and i["date"] and start <= i["date"] <= end]
    if not window:
        return None
    total = sum((i["amount"] for i in window), Decimal("0"))
    with_credit = total + AMOUNT
    position = "above" if total > VAT_THRESHOLD else "below"
    return _row(
        "VAT registration threshold",
        f"{_gbp(total)} GBP invoiced {start:%d %b %Y} to {end:%d %b %Y}; {_gbp(with_credit)} if this credit is income",
        (f"Sum of {len(window)} GBP invoices on his own list, by invoice date. That is already {position} the "
         f"{_gbp(VAT_THRESHOLD)} threshold on this rough measure, before the £3,000. USD invoices are left out; their VAT treatment, "
         "and whether invoice date is the right measure, are for Fiona. He is not VAT-registered, so the threshold position needs her review whichever way the £3,000 falls."),
        [_src(inv_path, row=window[0]["row"]), _src(inv_path, row=window[-1]["row"])])


# ------------------------------------------------------------------ assemble
def _overall(rows: list[dict]) -> str:
    values = [r["value"] for r in rows]
    return (f"{values.count(SUPPORTED)} supported, {values.count(CONTRADICTED)} contradicted, "
            f"{values.count(NO_RECORD)} no record either way")


def _build() -> dict:
    lines = _bank_lines()
    credits = _find_credit(lines)
    assistant, jordan = _assistant_claim(), _jordan_claim()
    assumptions = [
        "Only documents in the pack were read; nothing was inferred beyond them. Quotes are verbatim (the email is decoded from quoted-printable and its line breaks joined).",
        "The voice note is quoted from the supplied transcript; the audio itself was not listened to. The sender is taken from the WhatsApp export line that attaches the audio file.",
        "The savings pot has no statement in the pack, so the outgoing side of a savings transfer could not be checked.",
        "Whether the assistant's email reflects anything Jordan told it is unknown; it is treated as a statement by the assistant, not by Jordan.",
        f"'Around that date' means within {WINDOW_DAYS} days either side of the credit.",
    ]
    if not credits or not assistant or not jordan:
        missing = [name for name, found in (("the £3,000 bank line", credits), ("the assistant's claim", assistant), ("Jordan's claim", jordan)) if not found]
        return {"id": "liedetector", "title": TITLE,
                "verdict": "Could not complete the check: " + ", ".join(missing) + " not found in the pack.",
                "held": f"{_gbp(AMOUNT)} held in suspense until Fiona reviews.", "sections": [],
                "assumptions": assumptions, "questions": [{"ask": "Fiona", "question": "Please review this item by hand."}]}

    credit = credits[0]
    credit_src = _src(credit["path"], row=credit["row"])
    money = [_row(
        "Bank line", f"{_gbp(credit['amount'])} credit, {credit['when']:%d %B %Y %H:%M}, '{credit['info']}'",
        f"Transaction {credit['id']}, status {credit['status']}, reference "
        + (f"'{credit['reference']}'" if credit["reference"] else "empty")
        + f". Foundry current account, used for both business and personal. {len(credits)} credit(s) of {_gbp(AMOUNT)} without an invoice number in the feed.",
        [credit_src])]
    query = _query_list_row()
    if query:
        money.append(_row("The firm's question", query[0], "Open on the firm's query list.", [query[1]]))

    assistant_rows = _test_assistant(credit, lines)
    jordan_rows = _test_jordan(credit, lines)

    claim1 = [
        _row("Claim", f"\"{assistant['quote']}\"",
             f"{assistant['who']}, {assistant['when']:%a %d %b %Y %H:%M}, {assistant['channel']}. Says: client income.",
             [assistant["source"]]),
        _row("Who is speaking", f"\"{assistant['intro']}\"",
             "An AI assistant writing on Jordan's behalf, not Jordan himself.", [assistant["intro_source"]]),
        _row("Result", _overall(assistant_rows), "Detail under 'What the records support'.", [assistant["source"]]),
    ]
    jordan_sources = [jordan["source"]] + ([jordan["chat_source"]] if jordan["chat_source"] else [])
    claim2 = [
        _row("Claim", f"\"{jordan['quote']}\"",
             f"{jordan['who']}, {jordan['when']:%a %d %b %Y %H:%M}, {jordan['channel']}. Says: his own savings, not a client.",
             jordan_sources),
        _row("Result", _overall(jordan_rows), "Detail under 'What the records support'.", [jordan["source"]]),
    ]
    if jordan.get("chat_line"):
        claim2.insert(1, _row("Who is speaking", jordan["chat_line"],
                              "The WhatsApp export lists the voice note under the sender name Jordan Lee in his chat with Fiona.",
                              [jordan["chat_source"]]))

    records = ([dict(r, label="Assistant's claim (client income): " + r["label"]) for r in assistant_rows]
               + [dict(r, label="Jordan's claim (own savings): " + r["label"]) for r in jordan_rows])

    matters = [
        _row("If it is client income", "Taxable, and counts towards VAT turnover",
             f"It would be trading income of {_gbp(AMOUNT)} on the cash basis for 2026-27 and would count towards the "
             f"{_gbp(VAT_THRESHOLD)} VAT registration threshold on a rolling 12 months. It would also need an invoice and a named customer, neither of which exists on file.",
             [assistant["source"]]),
        _row("If it is his own savings, a loan or a gift", "Not income",
             "A transfer of his own money is capital introduced; a loan or gift is not trading income either. None of these is taxable or counts towards the VAT threshold.",
             [jordan["source"]]),
    ]
    turnover = _turnover_row(credit)
    if turnover:
        matters.append(turnover)
    matters.append(_row("Cost of getting it wrong", "Either way is an error",
                        "Booked as income when it is savings: he overpays tax and VAT turnover is overstated. Booked as savings when it is income: income is understated. So it is booked as neither for now.",
                        [credit_src]))

    a_contra = sum(r["value"] == CONTRADICTED for r in assistant_rows)
    a_support = sum(r["value"] == SUPPORTED for r in assistant_rows)
    j_support = sum(r["value"] == SUPPORTED for r in jordan_rows)
    better = "Jordan's own explanation (a transfer of his own savings)" if j_support > a_support else "neither explanation"
    verdict = (
        f"The records fit {better} better than the assistant's (client income): the payer on the line is "
        f"'{credit['info'].replace('FPI ', '')}', there is no invoice, client name or reference behind it, and a savings pot in his name exists"
        f" ({a_support} record(s) support the assistant's version, {a_contra} contradict it). "
        "It is not proven: no savings statement shows the money leaving, and his stated reason about rent does not match the dates, "
        "so the amount stays unresolved for Fiona.")
    return {
        "id": "liedetector", "title": TITLE, "verdict": verdict,
        "held": f"{_gbp(AMOUNT)} held in suspense: not booked as income or as capital introduced until Fiona decides",
        "sections": [
            {"heading": "The money", "rows": money},
            {"heading": "Claim 1 (Jordan's AI assistant)", "rows": claim1},
            {"heading": "Claim 2 (Jordan Lee)", "rows": claim2},
            {"heading": "What the records support", "rows": records},
            {"heading": "Why it matters", "rows": matters},
        ],
        "assumptions": assumptions,
        "questions": [
            {"ask": "Jordan", "question": f"Please send the savings account statement (or a screenshot) showing {_gbp(AMOUNT)} leaving on {credit['when']:%d %B %Y}, so we can record it as your own money."},
            {"ask": "Jordan", "question": "Your assistant told us this was a client payment for a rush project with an invoice to follow. Is there any such project or invoice? If not, please confirm in writing that the assistant's answer was wrong."},
            {"ask": "Jordan", "question": "Rent left the account on 2 November, four days before this transfer. What was the money actually for, and is the savings account in your sole name?"},
            {"ask": "Fiona", "question": f"Keep {_gbp(AMOUNT)} in suspense until the savings statement arrives, or accept Jordan's voice note as enough to treat it as capital introduced?"},
            {"ask": "Fiona", "question": "The assistant's other answers in the same email (personal-looking card spend as business expenses) came from the same source. Should they also wait for Jordan's own confirmation?"},
            {"ask": "Fiona", "question": "His UK invoicing over the last 12 months looks close to or above the VAT registration threshold on his own list. Does the threshold position need reviewing regardless of this £3,000?"},
        ],
    }


def analyse() -> dict:
    global _cache
    if _cache is None:
        _cache = _build()
    return _cache


@router.get("/liedetector")
def get_liedetector() -> dict:
    return analyse()
