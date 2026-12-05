"""Side quest "Deal or no deal": Steamline Coffee wants ~1,400 kg a month on 60-day terms.

Every input is read from a file in the pack and cited. Anything the files do not
say is listed as an assumption (and flexed in the sensitivities) or as a question.
The model is deliberately simple: one event per weekly delivery, green coffee paid
at supplier terms, Steamline's invoice collected at Steamline's terms.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from email import message_from_bytes

import openpyxl
from fastapi import APIRouter

from readers import ROOT, hmrc_rate, read_bank_csv, read_document_pdf, rel

TITLE = "Deal or no deal"
router = APIRouter()
D = Decimal
PENNY = D("0.01")

CLIENT = ROOT / "clients" / "larkhall"
OFFER = ROOT / "this-week" / "larkhall" / "email" / "2026-12-01_1830_fwd_steamline_supply.eml"
BOOK = CLIENT / "spreadsheet" / "Larkhall accounts 2026-27.xlsx"
PROFILE = CLIENT / "PROFILE.md"
CHAT = CLIENT / "whatsapp" / "WhatsApp Chat - Maya Fernandes" / "_chat.txt"
BLUEBELL_LIST = CLIENT / "price-lists" / "Bluebell_Price_List_2026_H2.pdf"
GREEN_PREFIXES = ("meridian_green_coffee_", "altiplano_coffee_traders_", "bluebell_coffee_imports_")
PRODUCT = "Arch Rival"

# ---- assumptions (NOT from the pack; each is listed in the output and flexed) ----
ROAST_LOSS = D("0.15")           # share of green weight lost in roasting
GREEN_LEAD_DAYS = 7              # green coffee is billed this many days before delivery
WEEKS_PER_YEAR = 52
MODEL_END = date(2027, 6, 30)    # first six months of the deal
QTY_PRICE_RE = re.compile(r"([\d,]+(?:\.\d+)?) kg \D?([\d,]+\.\d\d)$")
MONTH_NAMES = ["January", "February", "March", "April", "May", "June"]

_cache: dict | None = None


def gbp(value: Decimal) -> str:
    value = value.quantize(PENNY, ROUND_HALF_UP)
    return f"-£{-value:,.2f}" if value < 0 else f"£{value:,.2f}"


def day(d: date) -> str:
    return f"{d.day} {d.strftime('%B %Y')}"


def _text_line(path, pattern: str) -> tuple[dict, str]:
    """Source ({file,row}) and text of the first line of a text file matching pattern."""
    for row, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if re.search(pattern, line):
            return {"file": rel(path), "row": row}, line.strip()
    raise LookupError(f"{pattern!r} not found in {rel(path)}")


# ------------------------------------------------------------------------ inputs
def read_offer() -> dict:
    msg = message_from_bytes(OFFER.read_bytes())
    body = msg.get_payload(decode=True).decode("utf-8")
    flat = " ".join(body.split())

    def grab(pattern: str) -> re.Match:
        match = re.search(pattern, flat)
        if not match:
            raise LookupError(f"offer email no longer says {pattern!r}")
        return match

    start = grab(r"all (\d+) Steamline cafes from (\d+) (January)")
    raw_lines = OFFER.read_text(encoding="utf-8").splitlines()

    def src(needle: str) -> dict:
        for row, line in enumerate(raw_lines, start=1):
            if needle in line:
                return {"file": rel(OFFER), "row": row}
        return {"file": rel(OFFER), "row": 1}

    return {
        "cafes": int(start.group(1)),
        "start": date(2027, 1, int(start.group(2))),  # email is dated Dec 2026, so "January" is 2027
        "kg_month": D(grab(r"about ([\d,]+) kg a month").group(1).replace(",", "")),
        "terms_days": int(grab(r"terms are (\d+) days from invoice").group(1)),
        "agreement_months": int(grab(r"a (\d+)-month agreement").group(1)),
        "reply_by": grab(r"by (\d+) December").group(1) + " December 2026",
        "fixed_price": "price fixed for the year" in flat,
        "weekly": "delivered weekly" in flat,
        "src_volume": src("need about 1,400 kg"),
        "src_terms": src("Our terms are 60 days"),
        "src_reply": src("December?"),
        "src_start": src("Steamline cafes from 11 January"),
    }


def read_cafes() -> dict:
    sheet = openpyxl.load_workbook(BOOK, data_only=True, read_only=True)["Cafes"]
    rows = list(enumerate(sheet.iter_rows(values_only=True), start=1))
    header_row, header = next((n, r) for n, r in rows if r and r[0] == "Cafe Name")
    col = {name: i for i, name in enumerate(header)}
    cafes = []
    for n, r in rows:
        if n <= header_row or not r or not r[0] or r[col["Usual Monthly kg"]] is None:
            continue
        price = re.search(r"([\d.]+)/kg", str(r[col["Price Guide"]]))
        cafes.append({"name": r[0], "kg": D(str(r[col["Usual Monthly kg"]])),
                      "terms": r[col["Terms (Days)"]], "guide": D(price.group(1)) if price else None,
                      "source": {"file": rel(BOOK), "row": n}})
    return {"cafes": cafes, "total_kg": sum((c["kg"] for c in cafes), D(0)),
            "biggest": max(cafes, key=lambda c: c["kg"]),
            "guides": sorted({c["guide"] for c in cafes if c["guide"] is not None})}


def read_selling_price() -> dict:
    """Unit prices actually invoiced for Arch Rival (GBP sales invoices)."""
    hits = []
    for path in sorted((CLIENT / "sales-invoices").glob("*.pdf")):
        doc = read_document_pdf(path)
        if doc["currency"] != "GBP":
            continue
        for line in doc["lines"]:
            match = QTY_PRICE_RE.search(line["description"])
            if PRODUCT in line["description"] and match:
                hits.append({"kg": D(match.group(1).replace(",", "")), "price": D(match.group(2).replace(",", "")),
                             "source": line["source"]})
    if not hits:
        raise LookupError("no Arch Rival lines found on the sales invoices")
    prices = sorted({h["price"] for h in hits})
    return {"hits": hits, "prices": prices, "kg": sum((h["kg"] for h in hits), D(0))}


def read_green_bills() -> list[dict]:
    """Green coffee bills: kg, net, GBP value (USD at the HMRC monthly rate for the bill month)."""
    bills = []
    for path in sorted((CLIENT / "bills").glob("*.pdf")):
        if not path.name.startswith(GREEN_PREFIXES):
            continue
        doc = read_document_pdf(path)
        for line in doc["lines"]:
            match = QTY_PRICE_RE.search(line["description"])
            if not match:
                continue
            kg = D(match.group(1).replace(",", ""))
            sources = [line["source"]]
            net_gbp = line["net"]
            if doc["currency"] != "GBP":
                rate, rate_source = hmrc_rate(doc["currency"], doc["date"].year, doc["date"].month)
                net_gbp = (line["net"] / rate).quantize(PENNY, ROUND_HALF_UP)
                sources.append(rate_source)
            bills.append({"number": doc["number"], "supplier": doc["party"], "date": doc["date"], "due": doc["due"],
                          "currency": doc["currency"], "kg": kg, "net": line["net"], "net_gbp": net_gbp,
                          "per_kg": net_gbp / kg, "terms_days": (doc["due"] - doc["date"]).days if doc["due"] else None,
                          "sources": sources})
    if not bills:
        raise LookupError("no green coffee bills could be read")
    return bills


def read_bank() -> dict:
    months = []
    for path in sorted((CLIENT / "bank").glob("*.csv")):
        rows = read_bank_csv(path)
        months.append({"month": path.stem, "date": rows[-1]["date"], "balance": rows[-1]["balance"],
                       "source": rows[-1]["source"], "descriptions": [r["description"] for r in rows]})
    return {"months": months, "closing": months[-1]}


# ------------------------------------------------------------------------- model
def run_model(offer: dict, price: Decimal, green_per_kg: Decimal, supplier_days: int,
              loss: Decimal = ROAST_LOSS, customer_days: int | None = None) -> dict:
    """Weekly deliveries from the start date to 30 June 2027; returns dated cash events."""
    customer_days = offer["terms_days"] if customer_days is None else customer_days
    weekly_kg = offer["kg_month"] * 12 / WEEKS_PER_YEAR
    weekly_cost = (weekly_kg / (1 - loss) * green_per_kg).quantize(PENNY, ROUND_HALF_UP)
    weekly_sale = (weekly_kg * price).quantize(PENNY, ROUND_HALF_UP)
    events = []  # (date, amount, kind)
    delivery, deliveries = offer["start"], 0
    while delivery <= MODEL_END:
        deliveries += 1
        events.append((delivery - timedelta(days=GREEN_LEAD_DAYS) + timedelta(days=supplier_days), -weekly_cost, "green"))
        events.append((delivery + timedelta(days=customer_days), weekly_sale, "receipt"))
        delivery += timedelta(days=7)
    events = sorted(e for e in events if e[0] <= MODEL_END)
    series, running = [], D(0)
    for when, amount, kind in events:
        running += amount
        series.append({"date": when, "amount": amount, "kind": kind, "cumulative": running})
    lowest = min(series, key=lambda p: p["cumulative"])
    after = [p for p in series if p["date"] > lowest["date"]]
    positive_on = None
    for i, point in enumerate(after):
        if all(q["cumulative"] >= 0 for q in after[i:]):
            positive_on = point["date"]
            break
    months = []
    for index, name in enumerate(MONTH_NAMES, start=1):
        in_month = [p for p in series if p["date"].month == index and p["date"].year == MODEL_END.year]
        upto = [p for p in series if (p["date"].year, p["date"].month) <= (MODEL_END.year, index)]
        months.append({
            "month": f"{name} {MODEL_END.year}",
            "deliveries": sum(1 for n in range(deliveries) if (offer["start"] + timedelta(days=7 * n)).month == index),
            "paid": -sum((p["amount"] for p in in_month if p["kind"] == "green"), D(0)),
            "received": sum((p["amount"] for p in in_month if p["kind"] == "receipt"), D(0)),
            "cumulative": upto[-1]["cumulative"] if upto else D(0),
            "low": min((p["cumulative"] for p in in_month), default=None),
        })
    return {"weekly_kg": weekly_kg, "weekly_cost": weekly_cost, "weekly_sale": weekly_sale, "deliveries": deliveries,
            "series": series, "cumulative": [p["cumulative"] for p in series], "months": months,
            "peak": lowest["cumulative"], "peak_date": lowest["date"], "positive_on": positive_on,
            "outstanding_at_end": deliveries * weekly_sale - sum((p["amount"] for p in series if p["kind"] == "receipt"), D(0))}


def gather() -> dict:
    """All inputs plus the base model and sensitivities, as Decimals (used by analyse and the tests)."""
    offer, cafes, sales, bills, bank = read_offer(), read_cafes(), read_selling_price(), read_green_bills(), read_bank()
    guide = cafes["guides"][0] if len(cafes["guides"]) == 1 else None
    price = sales["prices"][0] if len(sales["prices"]) == 1 else guide
    if price is None:
        raise LookupError("Arch Rival is invoiced at more than one price and the Cafes tab does not settle it")
    total_kg = sum((b["kg"] for b in bills), D(0))
    green_avg = sum((b["net_gbp"] for b in bills), D(0)) / total_kg
    terms = sorted({b["terms_days"] for b in bills if b["terms_days"] is not None})
    supplier_days = max(terms)
    paid_refs = " ".join(d for m in bank["months"] for d in m["descriptions"])
    unpaid = [b for b in bills if b["due"] and b["due"] > bank["closing"]["date"] and b["number"] not in paid_refs]
    base = run_model(offer, price, green_avg, supplier_days)
    dearest, cheapest = max(bills, key=lambda b: b["per_kg"]), min(bills, key=lambda b: b["per_kg"])
    cases = [
        ("Roast weight loss 12% instead of 15%", dict(loss=D("0.12")), "Assumption flexed; not from the pack.", []),
        ("Roast weight loss 18% instead of 15%", dict(loss=D("0.18")), "Assumption flexed; not from the pack.", []),
        ("Steamline pays at 75 days, not 60", dict(customer_days=75), "Fifteen days late on every invoice.", [offer["src_terms"]]),
        ("Price 5% below the current guide", dict(price=price * D("0.95")), f"{gbp(price * D('0.95'))} per kg.", []),
        ("Price 10% below the current guide", dict(price=price * D("0.90")), f"{gbp(price * D('0.90'))} per kg.", []),
        (f"Green coffee at the dearest recent bill ({gbp(dearest['per_kg'])}/kg)", dict(green=dearest["per_kg"]),
         f"{dearest['number']}; the blend recipe is not in the files.", dearest["sources"]),
        (f"Green coffee at the cheapest recent bill ({gbp(cheapest['per_kg'])}/kg)", dict(green=cheapest["per_kg"]),
         f"{cheapest['number']}; the blend recipe is not in the files.", cheapest["sources"]),
    ]
    sensitivities = []
    for label, change, note, sources in cases:
        result = run_model(offer, change.get("price", price), change.get("green", green_avg), supplier_days,
                           loss=change.get("loss", ROAST_LOSS), customer_days=change.get("customer_days"))
        sensitivities.append({"label": label, "note": note, "sources": sources, "result": result,
                              "margin": change.get("price", price) - change.get("green", green_avg) / (1 - change.get("loss", ROAST_LOSS))})
    unpaid_total = sum((b["net_gbp"] for b in unpaid), D(0))
    return {"offer": offer, "cafes": cafes, "sales": sales, "bills": bills, "bank": bank, "price": price,
            "green_kg": total_kg, "green_avg": green_avg, "roasted_cost": green_avg / (1 - ROAST_LOSS),
            "supplier_terms": terms, "supplier_days": supplier_days, "unpaid": unpaid, "unpaid_total": unpaid_total,
            "headroom": bank["closing"]["balance"] - unpaid_total, "base": base, "sensitivities": sensitivities}


# ------------------------------------------------------------------------ output
def _row(label: str, value: str, note: str = "", sources: list | None = None) -> dict:
    return {"label": label, "value": value, "note": note, "sources": list(sources or [])}


def _build() -> dict:
    g = gather()
    offer, cafes, sales, bank, base = g["offer"], g["cafes"], g["sales"], g["bank"], g["base"]
    price, closing, need = g["price"], g["bank"]["closing"], -g["base"]["peak"]
    margin = price - g["roasted_cost"]
    bill_sources = [s for b in g["bills"] for s in b["sources"]]
    profile_loan, loan_text = _text_line(PROFILE, r"Business loan")
    profile_rent, rent_text = _text_line(PROFILE, r"Premises")
    loan_month = re.search(r"£([\d,]+)/month", loan_text).group(1)
    rent_month = re.search(r"£([\d,]+)/month", rent_text).group(1)
    profile_staff, _ = _text_line(PROFILE, r"Payroll")
    profile_terms, _ = _text_line(PROFILE, r"Green coffee \(0% VAT\)")
    profile_cafes, _ = _text_line(PROFILE, r"Wholesale to 14")
    chat_source, chat_text = _text_line(CHAT, r"Sales are up but the bank keeps going down")
    positive = day(base["positive_on"]) if base["positive_on"] else "not within the six months modelled"

    the_offer = [
        _row("Who", f"Steamline Coffee, {offer['cafes']} cafes", "Forwarded by Maya on 1 December 2026.", [offer["src_start"]]),
        _row("Volume", f"about {offer['kg_month']:,.0f} kg a month of {PRODUCT}",
             f"Delivered weekly from {day(offer['start'])}.", [offer["src_volume"], offer["src_start"]]),
        _row("Payment terms", f"{offer['terms_days']} days from invoice",
             f"{offer['agreement_months']}-month agreement, price fixed for the year. Maya's cafes pay at 30 days.",
             [offer["src_terms"], profile_cafes]),
        _row("Reply needed by", offer["reply_by"], "Best price per kilo and a delivery plan.", [offer["src_reply"]]),
    ]

    today = [
        _row(f"Selling price of {PRODUCT}", f"{gbp(price)} per kg",
             f"Same price on all {len(sales['hits'])} {PRODUCT} lines on the sales invoices ({sales['kg']:,.0f} kg, Sep-Nov) "
             f"and the Price Guide on the Cafes tab." if len(sales["prices"]) == 1 else
             "Invoices show more than one price; the Cafes tab Price Guide is used.",
             [h["source"] for h in sales["hits"][:3]] + [cafes["biggest"]["source"]]),
        _row("Green coffee cost", f"{gbp(g['green_avg'])} per kg green",
             f"Weighted average of {len(g['bills'])} green coffee bills, Sep-Nov ({g['green_kg']:,.0f} kg); USD bills at the "
             f"HMRC monthly rate for the bill month. Range {gbp(min(b['per_kg'] for b in g['bills']))} to "
             f"{gbp(max(b['per_kg'] for b in g['bills']))}.", bill_sources),
        _row("Green coffee cost per roasted kg", f"{gbp(g['roasted_cost'])} per kg roasted",
             f"ASSUMPTION: {ROAST_LOSS:.0%} roast weight loss (not from the pack).", []),
        _row("Margin per kg after green coffee", f"{gbp(margin)} per kg",
             "Before packaging, delivery, labour and energy, which are not costed here.", []),
        _row("Supplier payment terms", " / ".join(f"{t} days" for t in g["supplier_terms"]),
             "Days between bill date and due date on the green coffee bills; the profile says 30 days.",
             [{"file": b["sources"][0]["file"], "page": 1, "line": 1} for b in g["bills"][:3]] + [profile_terms]),
        _row("Current wholesale volume", f"{cafes['total_kg']:,.0f} kg a month across {len(cafes['cafes'])} cafes",
             f"Sum of Usual Monthly kg on the Cafes tab. Steamline alone would be "
             f"{offer['kg_month'] / cafes['total_kg'] * 100:.0f}% of that again.", [c["source"] for c in cafes["cafes"]]),
        _row("Biggest cafe today", f"{cafes['biggest']['name']}, {cafes['biggest']['kg']:,.0f} kg a month",
             f"Steamline is {offer['kg_month'] / cafes['biggest']['kg']:.0f} times that.", [cafes["biggest"]["source"]]),
        _row(f"Bank balance at {day(closing['date'])}", gbp(closing["balance"]),
             "Month-end closing balances: " + ", ".join(f"{m['month']} {gbp(m['balance'])}" for m in bank["months"]) +
             f". Maya, 24 November: \"{chat_text.split(': ', 1)[-1]}\"", [m["source"] for m in bank["months"]] + [chat_source]),
        _row("Green coffee bills not yet paid at that date", gbp(g["unpaid_total"]),
             ", ".join(f"{b['number']} due {b['due']:%d/%m/%Y}" for b in g["unpaid"]) +
             ". Not found in the bank lines to 30 November; leaves " + gbp(g["headroom"]) + " of the balance.",
             [s for b in g["unpaid"] for s in b["sources"]]),
        _row("Fixed monthly commitments in the profile", f"£{loan_month} loan + £{rent_month} rent",
             "Plus two part-time staff. These go out whatever Steamline does.", [profile_loan, profile_rent, profile_staff]),
    ]

    monthly = [
        _row(m["month"],
             f"paid out {gbp(m['paid'])}, received {gbp(m['received'])}, cumulative {gbp(m['cumulative'])}",
             f"{m['deliveries']} weekly deliveries." + (f" Lowest point in the month {gbp(m['low'])}." if m["low"] is not None else
                                                       " No cash moves yet."), [offer["src_volume"], offer["src_terms"]])
        for m in base["months"]
    ]
    monthly.append(_row("Peak funding need", gbp(need),
                        f"Lowest cumulative point, reached on {day(base['peak_date'])}. Bank was {gbp(closing['balance'])} at "
                        f"{day(closing['date'])} ({gbp(g['headroom'])} after the unpaid green coffee bills).", [closing["source"]]))
    monthly.append(_row("Cumulative cash turns positive", positive,
                        f"Each week after that brings in {gbp(base['weekly_sale'])} against {gbp(base['weekly_cost'])} of green coffee.", []))
    monthly.append(_row("Still owed by Steamline at 30 June 2027", gbp(base["outstanding_at_end"]),
                        "Invoiced but not yet due under the offered terms.", [offer["src_terms"]]))

    def tier(amount: Decimal) -> int:
        """0 = covered after December's bills, 1 = within the bank balance, 2 = more than the bank balance."""
        return (amount > g["headroom"]) + (amount > closing["balance"])

    changes = []
    breakers = []
    for case in g["sensitivities"]:
        result = case["result"]
        case_need = -result["peak"]
        over = case_need > g["headroom"]
        beyond_bank = case_need > closing["balance"]
        if tier(case_need) != tier(need):
            breakers.append(f"{case['label']} (peak {gbp(case_need)})")
        changes.append(_row(case["label"], f"peak need {gbp(case_need)} on {day(result['peak_date'])}",
                            f"{case['note']} Margin {gbp(case['margin'])} per kg; positive from "
                            f"{day(result['positive_on']) if result['positive_on'] else 'after June 2027'}. "
                            + (f"More than the whole {gbp(closing['balance'])} bank balance at {day(closing['date'])}." if beyond_bank else
                               f"{'More' if over else 'Less'} than the {gbp(g['headroom'])} left after December's green coffee bills."),
                            case["sources"]))
    changes.insert(0, _row("As modelled", f"peak need {gbp(need)} on {day(base['peak_date'])}",
                           f"{ROAST_LOSS:.0%} roast loss, {offer['terms_days']} days, {gbp(price)} per kg, {gbp(g['green_avg'])} per kg green.", []))

    unknown = [
        _row("Roaster capacity", "Not in the files",
             f"Nothing in the pack says whether the roaster and two part-time staff can produce {offer['kg_month']:,.0f} kg a month "
             f"on top of {cafes['total_kg']:,.0f} kg for the cafes. Question for Maya.", [profile_staff, offer["src_volume"]]),
        _row(f"{PRODUCT} blend recipe and roast loss", "Not in the files",
             "The bills show green coffee by origin, not what goes into each blend, and no roast yield is recorded.", bill_sources[:1]),
        _row("Packaging, delivery, labour and energy for the extra volume", "Not costed",
             "Weekly delivery to Vauxhall and any extra staff hours would add to the cash need shown here.", [offer["src_volume"]]),
        _row("The rest of the business from December to June", "Not forecast",
             "The balance fell in each of the last three months before this deal; this model shows only the extra cash the deal needs.",
             [m["source"] for m in bank["months"]]),
        _row("Steamline's payment record and credit standing", "Not in the files",
             "No trading history with Steamline; one customer would owe more than every cafe put together.", [offer["src_terms"]]),
        _row("Green coffee price for 2027", "Not in the files",
             "The Bluebell price list runs to 31 December 2026 and two suppliers bill in USD, while Steamline wants a price fixed for a year.",
             [{"file": rel(BLUEBELL_LIST), "page": 1, "line": 7}, offer["src_terms"]]),
    ]

    if need <= g["headroom"]:
        advice = (f"Worth pursuing: at {gbp(price)} per kg the coffee earns about {gbp(margin)} per kg after green coffee, "
                  f"but Maya must fund about {gbp(need)} by {day(base['peak_date'])} before Steamline's money catches up")
    elif need <= closing["balance"]:
        advice = (f"Profitable on paper (about {gbp(margin)} per kg after green coffee) but do not accept 60 days as offered without "
                  f"funding in place: Maya must find about {gbp(need)} by {day(base['peak_date'])}, more than the "
                  f"{gbp(g['headroom'])} left once December's green coffee bills are paid")
    else:
        advice = (f"Not on these terms: Maya would need about {gbp(need)} by {day(base['peak_date'])}, more than the "
                  f"{gbp(closing['balance'])} in the bank at {day(closing['date'])}")
    verdict = (f"{advice}; the deal's cumulative cash turns positive on {positive}. "
               + (f"It gets worse than the whole bank balance, or better, if: {'; '.join(breakers)}." if breakers else
                  "None of the tested changes moves the peak across the cash available, but capacity is unknown."))

    return {
        "id": "deal", "title": TITLE, "verdict": verdict,
        "held": "Nothing is sent to Maya or Steamline until Fiona has checked the working",
        "sections": [
            {"heading": "The offer", "rows": the_offer},
            {"heading": "What the records say today", "rows": today},
            {"heading": "Month-by-month cash (January to June 2027, the deal only)", "rows": monthly},
            {"heading": "What changes the answer", "rows": changes},
            {"heading": "What I can't tell from the files", "rows": unknown},
        ],
        "assumptions": [
            f"Roast weight loss is {ROAST_LOSS:.0%} of green weight. This is a commonly quoted figure, NOT from the pack; 12% and 18% are shown.",
            f"Steamline is charged the current guide price of {gbp(price)} per kg with no volume discount; 5% and 10% discounts are shown.",
            f"{PRODUCT} is made from green coffee costing the weighted average of the Sep-Nov bills ({gbp(g['green_avg'])} per kg); "
            "the blend recipe is not in the files. The dearest and cheapest recent bills are shown.",
            "Green coffee prices and the USD rate in 2027 stay where the Sep-Nov 2026 bills and HMRC rates put them.",
            f"'About {offer['kg_month']:,.0f} kg a month' is delivered as {base['weekly_kg']:,.1f} kg every Monday from {day(offer['start'])} "
            f"({offer['kg_month']:,.0f} x 12 / {WEEKS_PER_YEAR}), and each delivery is invoiced the day it is delivered.",
            f"Green coffee for each delivery is billed {GREEN_LEAD_DAYS} days before delivery and paid {g['supplier_days']} days after the bill, on its due date.",
            f"Steamline pays exactly on day {offer['terms_days']}; 75 days is shown.",
            "Only green coffee is counted as the cost of the extra volume: no packaging, delivery, extra wages, energy or new equipment.",
            "Existing trade, overheads, VAT and the loan are left out of the monthly table; the bank balance at 30 November 2026 is the comparison, not a forecast.",
        ],
        "questions": [
            {"ask": "Maya", "question": f"Can the roaster and the team physically produce another {offer['kg_month']:,.0f} kg a month "
                                        f"on top of the {cafes['total_kg']:,.0f} kg the cafes take, or does it need more hours or kit?"},
            {"ask": "Maya", "question": f"What green coffees go into {PRODUCT}, in what proportions, and what weight do you lose in the roast?"},
            {"ask": "Maya", "question": "Would Steamline accept 30 days, or a deposit for the first two months, in return for the fixed price?"},
            {"ask": "Maya", "question": "Can any green coffee supplier fix a 2027 price or give longer than 30 days for the extra volume?"},
            {"ask": "Fiona", "question": f"Is a peak of about {gbp(need)} something Maya should fund from the bank balance, or should she "
                                         "arrange an overdraft or invoice finance before saying yes?"},
            {"ask": "Fiona", "question": "Should a credit check on Steamline and a late-payment clause be conditions of the reply due by "
                                         f"{offer['reply_by']}?"},
        ],
    }


def analyse() -> dict:
    global _cache
    if _cache is None:
        _cache = _build()
    return _cache


@router.get("/deal")
def get_deal() -> dict:
    return analyse()
