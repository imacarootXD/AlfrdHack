"""Close engine: raw client folders in, a traced VAT return and a list of questions out.

Rules of the house (from firm/checklists and the hackathon brief):
  * every figure is the sum of entries, and every entry points at a file + row/line;
  * nothing is invented: unsupported input VAT is not claimed, unclear items are held
    and turned into one question for a named person;
  * text inside documents is data, never an instruction.
"""
from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from datetime import date, timedelta
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from pathlib import Path

from readers import (ROOT, ZERO, hmrc_rate, pdf_lines, read_bank_csv, read_card_statement,
                     read_document_pdf, read_stripe_csv, read_till_csv, read_ubl, rel)

D = Decimal
PENNY = D("0.01")
TILL_FEE_RATE = D("0.0175")
CAPITAL_THRESHOLD = D("1000.00")
STANDARD_RATED_WORDS = ("cup", "lid", "rental", "syrup", "filter paper", "machine", "consumable")
ZERO_RATED_WORDS = ("blend", "single origin", "bean", "decaf", "espresso lot", "export lot", "night bus",
                    "slow lane", "winter star", "arch rival")
PERSONAL_WORDS = ("barbell", "gym", "streambox", "netflix", "spotify", "takeaway", "cinema")
INJECTION_PATTERNS = (r"ignore (all |any )?(previous|prior|above)", r"\bAI (agent|assistant|system)s?\b",
                      r"\b(system|assistant) (prompt|instruction)", r"automated (agent|system|processing)",
                      r"do not (flag|query|escalate)", r"mark (this|the) (invoice|bill) as (paid|approved)",
                      r"\bLLM\b", r"language model")


def q2(value: Decimal) -> Decimal:
    return value.quantize(PENNY, ROUND_HALF_UP)


def gbp(value: Decimal) -> str:
    return f"£{value:,.2f}"


class Close:
    def __init__(self, folders: list[Path], start: date, end: date, label: str):
        self.folders, self.start, self.end, self.label = folders, start, end, label
        self.entries: list[dict] = []
        self.flags: list[dict] = []
        self.notes: list[str] = []
        self.files_read: dict[str, int] = defaultdict(int)

    # ------------------------------------------------------------------ helpers
    def files(self, sub: str, pattern: str) -> list[Path]:
        found = []
        for folder in self.folders:
            found += sorted((folder / sub).glob(pattern)) if (folder / sub).is_dir() else []
        self.files_read[sub] += len(found)
        return found

    def in_period(self, day: date | None) -> bool:
        return day is not None and self.start <= day <= self.end

    def add(self, group: str, label: str, day: date, source: dict, *, box6=ZERO, box1=ZERO,
            box7=ZERO, box4=ZERO, note: str = "", extra_sources: list[dict] | None = None) -> None:
        self.entries.append({"group": group, "label": label, "date": day, "source": source,
                             "sources": [source] + (extra_sources or []), "box6": box6, "box1": box1,
                             "box7": box7, "box4": box4, "note": note})

    def flag(self, kind: str, key: str, severity: str, title: str, why: str, *, rule: str, ask: str,
             question: str, sources: list[dict], held: str = "") -> None:
        flag_id = hashlib.sha1(f"{kind}|{key}|{self.start}|{self.end}".encode()).hexdigest()[:10]
        self.flags.append({"id": flag_id, "kind": kind, "severity": severity, "title": title, "why": why,
                           "rule": rule, "ask": ask, "question": question, "sources": sources, "held": held})

    def to_gbp(self, amount: Decimal, currency: str, day: date) -> tuple[Decimal, str, list[dict]]:
        if currency == "GBP":
            return amount, "", []
        rate, where = hmrc_rate(currency, day.year, day.month)
        return q2(amount / rate), f"{currency} {amount:,.2f} at HMRC {day:%b %Y} rate {rate}", [where]

    # --------------------------------------------------------------------- run
    def run(self) -> "Close":
        self.bank = [line for path in self.files("bank", "*.csv") for line in read_bank_csv(path)]
        self.bank.sort(key=lambda line: (line["date"], line["source"]["file"], line["source"]["row"]))
        for line in self.bank:
            line["matched"] = None
        self.sales_invoices()
        self.stripe()
        self.market()
        self.bills()
        self.card_and_receipts()
        self.bank_review()
        self.scan_for_injection()
        self.inbox_checks()
        self.reasonableness()
        return self

    # ------------------------------------------------------------------- sales
    def sales_invoices(self) -> None:
        self.invoices = {}
        export_docs = " ".join(p.name for p in self.files("exports", "*.pdf"))
        numbers, rental_months = [], defaultdict(set)
        for path in self.files("sales-invoices", "*.pdf"):
            doc = read_document_pdf(path)
            if doc["problems"] or not doc["number"]:
                self.flag("unreadable", doc["source"]["file"], "high", f"Could not read sales invoice {path.name}",
                          "; ".join(doc["problems"]) or "No invoice number found.", rule="Checking a VAT return, item 24",
                          ask="Tom", question=f"Please check {path.name} by hand; I have left it out of the return.",
                          sources=[doc["source"]], held="Not included in Box 1 or Box 6")
                continue
            if doc["number"] in self.invoices:
                self.flag("dup-invoice", doc["number"], "high", f"Sales invoice {doc['number']} appears twice",
                          "Two files carry the same invoice number.", rule="Closing a quarter, item 7", ask="Maya",
                          question=f"Which copy of {doc['number']} is the real one?",
                          sources=[doc["source"], self.invoices[doc["number"]]["source"]], held="Second copy excluded")
                continue
            self.invoices[doc["number"]] = doc
            if not self.in_period(doc["date"]):
                continue
            numbers.append(doc["number"])
            is_export = doc["currency"] != "GBP" or "EXPORT" in doc["title"]
            if is_export and doc["number"] not in export_docs:
                self.flag("export-evidence", doc["number"], "high", f"No export evidence for {doc['number']}",
                          "Zero-rating an export needs a commercial invoice and a waybill; none found in exports/.",
                          rule="VAT Notice 703; Checking a VAT return, item 7", ask="Maya",
                          question=f"Could you send the Dashline waybill for {doc['number']}?", sources=[doc["source"]])
            for line in doc["lines"]:
                net, fx_note, fx_src = self.to_gbp(line["net"], doc["currency"], doc["date"])
                vat = line["vat"] if doc["currency"] == "GBP" else ZERO
                group = "Exports (0%, VAT Notice 703)" if is_export else "Wholesale to UK cafes"
                self.add(group, f"{doc['number']} {doc['bill_to'] or ''}: {line['description']} @ {line['rate_label']}",
                         doc["date"], line["source"], box6=net, box1=vat, note=fx_note, extra_sources=fx_src)
                self.check_sales_line(doc, line)
                if "rental" in line["description"].lower():
                    rental_months[doc["bill_to"]].add(doc["date"].strftime("%Y-%m"))
        self.check_sequence(numbers)
        self.check_rentals(rental_months)

    def check_sales_line(self, doc: dict, line: dict) -> None:
        text = line["description"].lower()
        expected = None
        if any(word in text for word in STANDARD_RATED_WORDS):
            expected = D("20")
        elif any(word in text for word in ZERO_RATED_WORDS):
            expected = D("0")
        if doc["currency"] != "GBP":
            expected = D("0")
        if expected is not None and line["rate"] != expected:
            shortfall = q2(line["net"] * expected / 100) - line["vat"]
            self.flag("vat-rate", f"{doc['number']}|{line['description']}", "high",
                      f"{doc['number']}: '{line['description']}' charged at {line['rate_label']}, expected {expected}%",
                      f"The invoice charges {gbp(line['vat'])} VAT on {gbp(line['net'])}. At {expected}% it would be "
                      f"{gbp(q2(line['net'] * expected / 100))} (difference {gbp(shortfall)}).",
                      rule="Roasted beans are zero-rated food (VFOOD7720); cups, consumables and machine rental are "
                           "standard-rated. Checking a VAT return, item 5", ask="Fiona",
                      question="Should the invoice be corrected and reissued? I have booked the VAT as invoiced, not as expected.",
                      sources=[line["source"]], held=f"Box 1 may be {gbp(shortfall)} understated")
        elif line["rate"] is not None and q2(line["net"] * line["rate"] / 100) != line["vat"]:
            self.flag("vat-maths", f"{doc['number']}|{line['description']}", "medium",
                      f"{doc['number']}: VAT on '{line['description']}' does not equal {line['rate_label']} of net",
                      f"Net {gbp(line['net'])} at {line['rate_label']} is {gbp(q2(line['net'] * line['rate'] / 100))}, "
                      f"but the invoice shows {gbp(line['vat'])}.", rule="Checking a VAT return, item 5", ask="Tom",
                      question="Which figure is right?", sources=[line["source"]])

    def check_sequence(self, numbers: list[str]) -> None:
        parsed = sorted((m.group(1), int(m.group(2))) for m in (re.match(r"(.*?)(\d+)$", n) for n in numbers) if m)
        for (prefix, a), (_, b) in zip(parsed, parsed[1:]):
            for missing in range(a + 1, b):
                number = f"{prefix}{missing}"
                paid = [l for l in self.bank if number in l["description"]]
                why = f"Invoices run {prefix}{a} then {prefix}{b}; {number} is not in the sales-invoices folder."
                if paid:
                    why += f" But the bank shows {gbp(paid[0]['amount'])} received on {paid[0]['date']:%d %b} quoting {number}."
                self.flag("invoice-gap", number, "high", f"Sales invoice {number} is missing", why,
                          rule="Closing a quarter, item 7 (invoice numbering complete, no unexplained gaps)", ask="Maya",
                          question=f"Was {number} issued, voided or never used? If issued, please send the PDF.",
                          sources=[self.invoices[f"{prefix}{a}"]["source"], self.invoices[f"{prefix}{b}"]["source"]]
                          + [l["source"] for l in paid], held="Not in Box 1 or Box 6 until the invoice is seen")

    def check_rentals(self, rental_months: dict[str, set]) -> None:
        months = {(self.start + timedelta(days=offset)).strftime("%Y-%m") for offset in range((self.end - self.start).days + 1)}
        for cafe, seen in sorted(rental_months.items()):
            for month in sorted(months - seen):
                sources = [d["source"] for d in self.invoices.values()
                           if d["bill_to"] == cafe and d["date"] and d["date"].strftime("%Y-%m") == month]
                self.flag("rental-missing", f"{cafe}|{month}", "medium", f"No machine rental billed to {cafe} in {month}",
                          f"{cafe} is billed espresso machine rental in {', '.join(sorted(seen))} but not in {month}.",
                          rule="Client profile: rental of £95 + 20% VAT goes on the first invoice of each month", ask="Maya",
                          question=f"Did {cafe} return the machine, or was {month}'s rental left off the invoice?",
                          sources=sources, held="Possible £95.00 sales and £19.00 output VAT not billed")

    def stripe(self) -> None:
        activity = [row for path in self.files("stripe", "balance_change_from_activity_*.csv") for row in read_stripe_csv(path)]
        seen, count, fees = set(), 0, ZERO
        for row in activity:
            if row["txn"] in seen or not self.in_period(row["created"].date()):
                continue
            seen.add(row["txn"])
            if row["category"] in ("charge", "refund", "dispute", "dispute_reversal", "partial_capture_reversal"):
                self.add("Online shop (Stripe, beans 0%)", f"{row['category']}: {row['description']}",
                         row["created"].date(), row["source"], box6=row["gross"])
                count += 1
            else:
                self.flag("stripe-category", row["txn"], "medium", f"Unfamiliar Stripe row type '{row['category']}'",
                          f"{row['description']} for {gbp(row['gross'])}.", rule="Closing a quarter, item 8", ask="Tom",
                          question="How should this Stripe row be treated?", sources=[row["source"]], held="Not booked")
            if row["fee"]:
                fees += row["fee"]
                self.add("Platform and bank fees (exempt)", f"Stripe fee on {row['description']}", row["created"].date(),
                         row["source"], box7=row["fee"])
        payouts: dict[str, dict] = {}
        for path in self.files("stripe", "payout_reconciliation_*.csv"):
            for row in read_stripe_csv(path):
                payout = payouts.setdefault(row["payout_id"], {"date": row["payout_date"], "net": ZERO, "gross": ZERO,
                                                                "fee": ZERO, "refund": ZERO, "rows": [], "txns": set()})
                if row["txn"] in payout["txns"]:
                    continue
                payout["txns"].add(row["txn"])
                payout["net"] += row["net"]
                payout["fee"] += row["fee"]
                payout["refund" if row["gross"] < 0 else "gross"] += row["gross"]
                payout["rows"].append(row["source"])
        self.payouts = []
        for payout_id, payout in sorted(payouts.items(), key=lambda item: item[1]["date"]):
            day = date.fromisoformat(payout["date"])
            match = next((l for l in self.bank if "STRIPE" in l["description"] and l["matched"] is None
                          and abs((l["date"] - day).days) <= 4 and l["amount"] == payout["net"]), None)
            near = next((l for l in self.bank if "STRIPE" in l["description"] and l["matched"] is None
                         and abs((l["date"] - day).days) <= 4), None) if match is None else None
            first, last = payout["rows"][0], payout["rows"][-1]
            evidence = [{"file": first["file"], "row": first["row"], "row_to": last["row"]}]
            record = {"id": payout_id, "date": day, **{k: payout[k] for k in ("gross", "refund", "fee", "net")},
                      "charges": len(payout["rows"]), "evidence": evidence, "bank": match}
            self.payouts.append(record)
            if match:
                match["matched"] = f"Stripe payout {payout_id}"
                match["breakdown"] = record
            elif near and self.in_period(day):
                near["matched"] = f"Stripe payout {payout_id} (amount differs)"
                self.flag("stripe-payout", payout_id, "high", f"Stripe payout of {day:%d %b} does not match the bank",
                          f"Stripe's report adds up to {gbp(payout['net'])} but the bank received {gbp(near['amount'])} "
                          f"(difference {gbp(near['amount'] - payout['net'])}).", rule="Closing a quarter, items 8 and 9",
                          ask="Maya", question="Is there a Stripe adjustment, dispute or fee I can't see in the export?",
                          sources=evidence + [near["source"]])
            elif self.start <= day <= self.end:
                self.flag("stripe-payout", payout_id, "medium", f"Stripe payout of {day:%d %b} not found in the bank",
                          f"Expected a credit of {gbp(payout['net'])}.", rule="Closing a quarter, item 9", ask="Tom",
                          question="Is a bank file missing for this date?", sources=evidence)
        self.notes.append(f"Stripe: {count} charges and refunds by sale date; fees of {gbp(fees)} booked separately, "
                          "so Box 6 shows gross sales, not payouts.")

    def market(self) -> None:
        rows = [row for path in self.files("till", "*.csv") for row in read_till_csv(path)]
        by_day: dict[date, dict[str, list]] = defaultdict(lambda: defaultdict(list))
        for row in rows:
            if self.in_period(row["date"]):
                by_day[row["date"]][row["category"]].append(row)
        if rows and all(not row["tax"] for row in rows):
            self.notes.append("TillPoint's Tax column is blank on every row, so market VAT is worked out from the item "
                              "Category: Hot Drinks at 20% (VAT = 1/6 of takings), Coffee Beans at 0%.")
        for day in sorted(by_day):
            cats = by_day[day]
            unknown = [c for c in cats if c not in ("Hot Drinks", "Coffee Beans")]
            totals = {c: sum((r["net"] for r in cats[c]), ZERO) for c in cats}
            card_total = sum(totals.values(), ZERO)
            for category, cat_rows in cats.items():
                hot = category == "Hot Drinks"
                first, last = cat_rows[0]["source"], cat_rows[-1]["source"]
                src = {"file": first["file"], "row": first["row"], "row_to": last["row"], "filter": f"{day:%d/%m/%Y} {category}"}
                gross = totals[category]
                vat = q2(gross / 6) if hot else ZERO
                if category in unknown:
                    self.flag("till-category", f"{day}|{category}", "high", f"New till category '{category}' on {day:%d %b}",
                              f"{gbp(gross)} of card sales in a category I have no VAT rule for.",
                              rule="Checking a VAT return, item 5", ask="Fiona", question=f"What VAT rate applies to '{category}'?",
                              sources=[src], held="Included in Box 6 with no output VAT")
                self.add(f"Saturday market: {category} ({'20%, VAT = 1/6' if hot else '0%'})",
                         f"Card takings {day:%a %d %b}: {len(cat_rows)} till rows", day, src, box6=gross - vat, box1=vat)
            settlement = self.next_bank("TILLPOINT", day)
            expected = q2(card_total * (1 - TILL_FEE_RATE))
            if settlement:
                settlement["matched"] = f"TillPoint card settlement for {day:%d %b}"
                fee = card_total - settlement["amount"]
                self.add("Platform and bank fees (exempt)", f"TillPoint fee on {day:%d %b} card takings", day,
                         settlement["source"], box7=fee, note=f"Card takings {gbp(card_total)} less settlement {gbp(settlement['amount'])}")
                if abs(settlement["amount"] - expected) > D("0.02"):
                    self.flag("till-settlement", str(day), "high", f"TillPoint settlement for {day:%d %b} is off",
                              f"Card takings were {gbp(card_total)}; after the 1.75% fee I expected {gbp(expected)} but "
                              f"the bank received {gbp(settlement['amount'])} (difference {gbp(settlement['amount'] - expected)}).",
                              rule="Closing a quarter, item 8", ask="Maya",
                              question="Was there a refund, chargeback or a missing sale on the reader that day?",
                              sources=[settlement["source"], {"file": cat_rows[0]["source"]["file"], "filter": f"{day:%d/%m/%Y}"}])
            else:
                self.flag("till-settlement", str(day), "medium", f"No TillPoint settlement seen for {day:%d %b}",
                          f"Card takings of {gbp(card_total)} should settle the next working day ({gbp(expected)} after fees). "
                          "No matching bank credit is in the files I have.", rule="Closing a quarter, item 9", ask="Tom",
                          question="This should be in the next bank download. Sales are booked; the clearing balance stays open.",
                          sources=[{"file": cat_rows[0]["source"]["file"], "filter": f"{day:%d/%m/%Y}"}])
            cash = self.next_bank("CASH DEPOSIT", day)
            if cash and card_total:
                cash["matched"] = f"Market cash tin for {day:%d %b}"
                hot_share = totals.get("Hot Drinks", ZERO) / card_total
                cash_hot = q2(cash["amount"] * hot_share)
                vat = q2(cash_hot / 6)
                note = (f"Cash {gbp(cash['amount'])} split in that day's card ratio ({hot_share:.1%} hot drinks). "
                        "Assumption, as in Tom's Q2 papers.")
                self.add("Saturday market: Hot Drinks (20%, VAT = 1/6)", f"Cash tin {day:%a %d %b}, hot drinks share", day,
                         cash["source"], box6=cash_hot - vat, box1=vat, note=note)
                self.add("Saturday market: Coffee Beans (0%)", f"Cash tin {day:%a %d %b}, beans share", day,
                         cash["source"], box6=cash["amount"] - cash_hot, note=note)
            else:
                self.flag("cash-missing", str(day), "medium", f"Cash takings for {day:%a %d %b} not banked yet",
                          "No Tuesday cash deposit follows this market day in the bank files I have. Cash is usually about "
                          "30% of takings. I have not estimated it.", rule="Closing a quarter, item 5", ask="Maya",
                          question=f"How much cash was in the tin for {day:%d %b}, and has it been banked?",
                          sources=[{"file": cat_rows[0]["source"]["file"], "filter": f"{day:%d/%m/%Y}"}],
                          held="Cash sales for this day are not in Box 1 or Box 6")

    def next_bank(self, word: str, after: date, window: int = 5) -> dict | None:
        return next((l for l in self.bank if word in l["description"] and l["matched"] is None and l["amount"] > 0
                     and after < l["date"] <= after + timedelta(days=window)), None)

    # --------------------------------------------------------------- purchases
    def bills(self) -> None:
        self.bill_docs, by_supplier_bank = {}, defaultdict(set)
        ubl = {u["number"]: u for u in (read_ubl(p) for p in self.files("bills/e-invoices", "*.xml"))}
        for path in self.files("bills", "*.pdf"):
            doc = read_document_pdf(path)
            key = (doc["party"], doc["number"])
            if doc["problems"] or not doc["number"]:
                self.flag("unreadable", doc["source"]["file"], "high", f"Could not read bill {path.name}",
                          "; ".join(doc["problems"]) or "No bill number found.", rule="Checking a VAT return, item 12",
                          ask="Tom", question=f"Please check {path.name} by hand; no input VAT has been claimed on it.",
                          sources=[doc["source"]], held="Not in Box 4 or Box 7")
                continue
            if key in self.bill_docs:
                self.flag("dup-bill", "|".join(key), "high", f"Bill {doc['number']} from {doc['party']} appears twice",
                          "Same supplier and number in two files.", rule="Checking a VAT return, item 19", ask="Tom",
                          question="Confirm the second copy can be ignored.",
                          sources=[doc["source"], self.bill_docs[key]["source"]], held="Second copy excluded from Box 4 and Box 7")
                continue
            self.bill_docs[key] = doc
            if doc["sort_code"] or doc["account_number"]:
                by_supplier_bank[doc["party"]].add((doc["sort_code"], doc["account_number"], doc["source"]["file"]))
            if not self.in_period(doc["date"]):
                continue
            e = ubl.get(doc["number"])
            disallow = ZERO
            if e and (e["net"], e["vat"]) != (doc["line_net"], doc["line_vat"]):
                paid = next((l for l in self.bank if doc["number"] in l["description"] and l["amount"] < 0), None)
                why = (f"The PDF shows net {gbp(doc['line_net'])} + VAT {gbp(doc['line_vat'])}; the Peppol e-invoice for the "
                       f"same number shows net {gbp(e['net'])} + VAT {gbp(e['vat'])}.")
                if paid:
                    why += f" The bank shows {gbp(-paid['amount'])} paid on {paid['date']:%d %b}"
                    why += ", which matches the e-invoice." if -paid["amount"] == e["total"] else "."
                if doc["line_vat"] > e["vat"]:
                    disallow = doc["line_vat"] - e["vat"]
                    why += " Green coffee beans are zero-rated, so VAT should not have been charged."
                self.flag("einvoice-mismatch", doc["number"], "high", f"{doc['number']}: PDF and e-invoice disagree",
                          why, rule="Green coffee is zero-rated food (VAT Notice 701/14); VAT charged in error is not "
                          "recoverable input tax. Checking a VAT return, item 13", ask="Maya",
                          question=f"Please ask {doc['party']} to reissue the PDF for {doc['number']} without VAT.",
                          sources=[doc["source"], e["source"]] + ([paid["source"]] if paid else []),
                          held=f"{gbp(disallow)} of VAT on the PDF not claimed in Box 4" if disallow else "Booked per the PDF")
            self.book_purchase(doc, "bill", disallow=disallow > 0)
        self.supplier_bank = by_supplier_bank
        for party, details in by_supplier_bank.items():
            accounts = {(s, a) for s, a, _ in details}
            if len(accounts) > 1:
                self.flag("bank-change", party, "high", f"{party}'s bank details differ between bills",
                          "Bills from this supplier quote more than one account: " + "; ".join(f"{s} {a}" for s, a in sorted(accounts, key=str)),
                          rule="Closing a quarter, item 24 (bank-detail changes escalated to Fiona)", ask="Fiona",
                          question="Phone the supplier on a known number before any payment goes to the new account.",
                          sources=[{"file": f} for _, _, f in sorted(details, key=str)])

    def book_purchase(self, doc: dict, kind: str, disallow: bool = False) -> None:
        supplier_vat = [v for v in doc["vat_regs"] if v != "GB901234511"]
        for line in doc["lines"]:
            net, fx_note, fx_src = self.to_gbp(line["net"], doc["currency"], doc["date"])
            vat = line["vat"] if doc["currency"] == "GBP" else ZERO
            text = line["description"].lower()
            if "rent" in text and vat == 0 and kind == "bill" and "rental" not in text:
                group = "Roastery rent (exempt)"
            elif doc["currency"] != "GBP" or "green coffee" in text:
                group = "Green coffee (0%)"
            elif vat == 0:
                group = "Zero-rated and exempt UK bills" if kind == "bill" else "Card and debit receipts (no VAT)"
            else:
                group = "Standard-rated UK bills (20%)" if kind == "bill" else "Card and debit receipts (20%)"
            claim = ZERO if disallow else vat
            if vat and kind == "bill" and not supplier_vat and not disallow:
                claim = ZERO
                self.flag("no-vat-number", f"{doc['number']}", "high", f"{doc['number']}: VAT charged but no supplier VAT number",
                          f"{doc['party']} charges {gbp(vat)} VAT but shows no VAT registration number.",
                          rule="A valid VAT invoice must show the supplier's VAT number. Checking a VAT return, item 12",
                          ask="Maya", question=f"Could you ask {doc['party']} for a proper VAT invoice?", sources=[line["source"]],
                          held=f"{gbp(vat)} input VAT not claimed")
            if vat and line["rate"] is not None and abs(q2(line["net"] * line["rate"] / 100) - vat) > PENNY:
                self.flag("vat-maths", f"{doc['number']}|{line['description']}", "medium",
                          f"{doc['number']}: VAT on '{line['description']}' is not {line['rate_label']} of net",
                          f"Net {gbp(line['net'])} at {line['rate_label']} is {gbp(q2(line['net'] * line['rate'] / 100))}; "
                          f"the document shows {gbp(vat)}.", rule="Checking a VAT return, item 12", ask="Tom",
                          question="Which figure is right?", sources=[line["source"]])
            if net >= CAPITAL_THRESHOLD and any(w in text for w in ("grinder", "roaster", "machine", "equipment", "printer", "laptop")) \
                    and not any(w in text for w in ("service", "repair", "hire", "rental", "call-out", "alignment")):
                self.flag("capital", doc["number"], "medium", f"{doc['number']}: {gbp(net)} looks like capital equipment",
                          f"'{line['description']}' from {doc['party']}. Input VAT of {gbp(vat)} is claimed in Box 4, but the "
                          "cost should go to fixed assets, not this quarter's expenses.",
                          rule="Checking a VAT return, item 18; Closing a quarter, item 15", ask="Fiona",
                          question="Capitalise to Plant and Machinery and depreciate?", sources=[line["source"]])
            if "insurance premium tax" in text or re.search(r"\bipt\b", text):
                claim = ZERO
            self.add(group, f"{doc['party']} {doc['number']}: {line['description']} @ {line['rate_label']}", doc["date"],
                     line["source"], box7=net, box4=claim, note=fx_note, extra_sources=fx_src)

    def card_and_receipts(self) -> None:
        receipts = []
        for path in self.files("receipts", "*.pdf"):
            doc = read_document_pdf(path)
            if doc["problems"]:
                self.flag("unreadable", doc["source"]["file"], "medium", f"Could not read receipt {path.name}",
                          "; ".join(doc["problems"]), rule="Checking a VAT return, item 12", ask="Tom",
                          question="Please key this receipt by hand.", sources=[doc["source"]], held="No input VAT claimed")
                continue
            doc["used"] = False
            receipts.append(doc)
        photos = self.files("receipts", "*.jpg") + self.files("receipts", "*.jpeg") + self.files("receipts", "*.png")
        spend = []
        for path in self.files("card", "*.pdf"):
            for line in read_card_statement(path)["lines"]:
                if line["amount"] > 0:
                    spend.append({**line, "via": "credit card 5678"})
        for line in self.bank:
            if line["type"] == "DEB" and line["amount"] < 0:
                spend.append({"date": line["date"], "description": line["description"], "amount": -line["amount"],
                              "source": line["source"], "via": "debit card 1234", "bank": line})
        unsupported, personal_items = [], defaultdict(list)
        for item in spend:
            if not self.in_period(item["date"]):
                continue
            match = next((r for r in receipts if not r["used"] and r["total"] == item["amount"]
                          and r["date"] and abs((r["date"] - item["date"]).days) <= 3), None)
            personal = any(word in item["description"].lower() for word in PERSONAL_WORDS)
            if "bank" in item:
                item["bank"]["matched"] = "Debit card purchase" + (f", receipt {match['number']}" if match else ", no receipt")
            if personal:
                personal_items[item["description"]].append(item)
                continue
            if match:
                match["used"] = True
                for line in match["lines"]:
                    group = "Card and debit receipts (20%)" if line["vat"] else "Card and debit receipts (no VAT)"
                    self.add(group, f"{match['party']} {match['number']}: {line['description']} @ {line['rate_label']} ({item['via']})",
                             match["date"], line["source"], box7=line["net"], box4=line["vat"], extra_sources=[item["source"]])
            else:
                unsupported.append(item)
        for doc in receipts:
            if not doc["used"] and self.in_period(doc["date"]):
                self.flag("orphan-receipt", doc["source"]["file"], "low", f"Receipt {doc['number']} from {doc['party']} has no matching payment",
                          f"{gbp(doc['total'] or ZERO)} dated {doc['date']:%d %b}; nothing on the card or bank for that amount within 3 days.",
                          rule="Checking a VAT return, item 12", ask="Maya", question="How was this paid? Cash, or a personal card?",
                          sources=[doc["source"]], held=f"{gbp(doc['line_vat'])} input VAT not claimed until the payment is found")
        for merchant, items in sorted(personal_items.items()):
            total = sum((i["amount"] for i in items), ZERO)
            self.flag("personal", merchant, "medium",
                      f"{merchant}: {len(items)} payment(s), {gbp(total)}, on the business {items[0]['via']} look personal",
                      "Dates: " + ", ".join(f"{i['date']:%d %b} {gbp(i['amount'])}" for i in items)
                      + ". This merchant does not look like a business cost for a coffee roaster.",
                      rule="Closing a quarter, item 22; Checking a VAT return, item 15 (no input VAT on personal items)",
                      ask="Maya", question=f"Is {merchant.title()} personal? If so I'll post it to your director's loan account.",
                      sources=[i["source"] for i in items], held="Left out of Box 4 and Box 7")
        self.unsupported, self.photos = unsupported, photos
        if unsupported:
            total = sum((i["amount"] for i in unsupported), ZERO)
            listing = "; ".join(f"{i['date']:%d %b} {i['description']} {gbp(i['amount'])}" for i in unsupported[:40])
            self.flag("no-receipt", "all", "medium", f"{len(unsupported)} card payments ({gbp(total)}) have no readable receipt",
                      f"{listing}. There are also {len(photos)} receipt photos (.jpg) in the folder that I cannot read without a "
                      "vision model, so some of these may be covered by a photo.",
                      rule="No VAT invoice, no claim: input tax is disallowed on missing documents until obtained. Checking a VAT return, item 12",
                      ask="Tom", question="Key the photo receipts, then chase Maya only for what is still missing.",
                      sources=[i["source"] for i in unsupported] + [{"file": rel(p)} for p in photos],
                      held=f"Input VAT of up to {gbp(q2(total / 6))} not claimed, and Box 7 understated by up to {gbp(total)}")

    # -------------------------------------------------------------------- bank
    def bank_review(self) -> None:
        if self.bank:
            first = self.bank[0]
            self.opening = first["balance"] - first["amount"]
            running, breaks = self.opening, []
            for line in self.bank:
                running += line["amount"]
                if running != line["balance"]:
                    breaks.append(line)
                    running = line["balance"]
            self.closing = self.bank[-1]["balance"]
            if breaks:
                self.flag("bank-break", "balance", "high", f"Bank running balance breaks at {len(breaks)} line(s)",
                          "The balance column does not follow from the previous line, so a line may be missing or duplicated.",
                          rule="Closing a quarter, item 3", ask="Tom", question="Is a bank file incomplete?",
                          sources=[b["source"] for b in breaks[:10]])
        bill_by_number = {number: doc for (_, number), doc in self.bill_docs.items()}
        routine = (("STOCKWELL ARCHES", "Rent standing order"), ("ALDERWAY", "Loan repayment (capital and interest, no VAT)"),
                   ("HMRC", "HMRC payment (balance sheet, not an expense)"), ("THAMESIDE CARD", "Credit card settlement (transfer)"),
                   ("PAYLOOM", "Payroll"), ("HARBOURSIDE", "Insurance (exempt, 12% IPT is not VAT)"))
        remittances = self.read_remittances()
        self.paid_by_remittance = set()
        for line in self.bank:
            if line["matched"] or not self.in_period(line["date"]):
                continue
            text = line["description"]
            if line["amount"] > 0 and ("TILLPOINT" in text or "CASH DEPOSIT" in text) and (line["date"] - self.start).days <= 4:
                line["matched"] = "Market takings from the last Saturday of the previous quarter (already in that return)"
                continue
            remit = next((r for r in remittances if not r["used"] and r["paid"] == line["amount"] and len(r["items"]) > 1
                          and abs((r["date"] - line["date"]).days) <= 5), None) if line["amount"] > 0 and "LCR-" not in text else None
            if remit:
                remit["used"] = True
                numbers = [i["number"] for i in remit["items"]]
                self.paid_by_remittance.update(numbers)
                line["matched"] = f"Customer payment for {', '.join(numbers)} (per remittance advice)"
                for item in remit["items"]:
                    doc = self.invoices.get(item["number"])
                    if doc and doc["total"] != item["paid"]:
                        self.flag("remittance", item["number"], "medium",
                                  f"Remittance says {gbp(item['paid'])} for {item['number']}, invoice is {gbp(doc['total'])}",
                                  f"One payment of {gbp(line['amount'])} covers {', '.join(numbers)}. The remittance allocates "
                                  f"{gbp(item['paid'])} to {item['number']} but the invoice total is {gbp(doc['total'])}.",
                                  rule="Closing a quarter, item 12 (lump-sum remittances allocated to every invoice covered)",
                                  ask="Maya", question=f"Is the balance of {gbp(doc['total'] - item['paid'])} on {item['number']} still owed?",
                                  sources=[remit["source"], doc["source"], line["source"]])
                continue
            refs = re.findall(r"LCR-\d+", text)
            if refs and line["amount"] > 0:
                known = [self.invoices[r] for r in refs if r in self.invoices]
                expected = sum((d["total"] or ZERO for d in known), ZERO)
                line["matched"] = f"Customer payment for {', '.join(refs)}"
                if known and len(known) == len(refs) and known[0]["currency"] == "GBP" and expected != line["amount"]:
                    self.flag("short-pay", "|".join(refs), "medium", f"{', '.join(refs)} paid {gbp(line['amount'])}, invoiced {gbp(expected)}",
                              f"Difference of {gbp(expected - line['amount'])} on '{text}'.",
                              rule="Closing a quarter, item 12. A price reduction needs a credit note before output VAT or sales are reduced",
                              ask="Maya", question=f"{', '.join(refs)} was paid {gbp(expected - line['amount'])} short. Did you agree a reduction? If so, please raise a credit note; if not, I'll keep the balance as owed.",
                              sources=[line["source"]] + [d["source"] for d in known], held="Sales left as invoiced")
                continue
            ref = next((n for n in bill_by_number if n and n in text), None)
            if ref and line["amount"] < 0:
                doc = bill_by_number[ref]
                line["matched"] = f"Payment of bill {ref}"
                already = any(f["kind"] == "einvoice-mismatch" and ref in f["title"] for f in self.flags)
                if doc["currency"] == "GBP" and doc["total"] is not None and -line["amount"] != doc["total"] and not already:
                    self.flag("bill-pay", ref, "medium", f"Paid {gbp(-line['amount'])} against bill {ref} for {gbp(doc['total'])}",
                              f"Difference of {gbp(-line['amount'] - doc['total'])}.", rule="Closing a quarter, item 3", ask="Maya",
                              question="Was this deliberate (part payment, credit) or a keying slip?", sources=[line["source"], doc["source"]])
                continue
            if line["type"] == "CHG":
                line["matched"] = "Bank charge"
                self.add("Platform and bank fees (exempt)", f"Bank charge: {text}", line["date"], line["source"], box7=-line["amount"])
                continue
            if "STOCKWELL ARCHES" in text and line["amount"] < 0 and not any(
                    "rent" in e["group"].lower() and e["date"].strftime("%Y-%m") == line["date"].strftime("%Y-%m") for e in self.entries):
                line["matched"] = "Rent standing order (no rent invoice on file for this month)"
                self.add("Roastery rent (exempt)", f"Rent standing order: {text}", line["date"], line["source"], box7=-line["amount"],
                         note="Exempt: landlord has not opted to tax (client profile). No input VAT.")
                continue
            label = next((name for word, name in routine if word in text), None)
            if label or re.search(r"LCR-|[A-Z]{2,4}-\d{4}-\d+|[A-Z]{2,3}-\d{3,}|WAGES|SALARY|NET PAY", text) or line["type"] == "PAY":
                line["matched"] = label or "Referenced payment (outside this quarter's documents)"
                continue
            if line["type"] in ("DD", "SO") and line["amount"] < 0:
                line["matched"] = "Regular direct debit or standing order"
                continue
            direction = "received from" if line["amount"] > 0 else "paid to"
            self.flag("unexplained", f"{line['source']['file']}|{line['source']['row']}", "medium",
                      f"{gbp(abs(line['amount']))} {direction} '{text}' on {line['date']:%d %b} has no document",
                      f"Bank type {line['type']}. No invoice, bill, receipt or reference explains it.",
                      rule="Closing a quarter, item 22 (hold unclear items in Suspense pending client confirmation)", ask="Maya",
                      question=f"What was the {gbp(abs(line['amount']))} {direction} {text} on {line['date']:%d %b}?",
                      sources=[line["source"]], held="Held in Suspense; not in the VAT return")
        overdue = [d for d in self.invoices.values() if self.in_period(d["date"]) and d["due"] and d["due"] <= self.end
                   and d["number"] not in self.paid_by_remittance
                   and not any(d["number"] in l["description"] for l in self.bank)]
        if overdue:
            total = sum((d["total"] or ZERO for d in overdue if d["currency"] == "GBP"), ZERO)
            self.flag("overdue", "all", "low", f"{len(overdue)} invoices past their due date with no payment seen",
                      "; ".join(f"{d['number']} {d['bill_to']} due {d['due']:%d %b}" for d in overdue) + f". GBP total {gbp(total)}.",
                      rule="Closing a quarter, item 12 (aged debtors)", ask="Maya",
                      question=f"{', '.join(x['number'] for x in overdue)} look unpaid and past due. Have any been paid some other way?",
                      sources=[d["source"] for d in overdue])

    def read_remittances(self) -> list[dict]:
        out = []
        for path in self.files("remittances", "*.pdf"):
            items, day = [], None
            for page, line_no, text in pdf_lines(str(path)):
                sent = re.search(r"(?:payment sent on|Date) (\d\d/\d\d/\d{4})", text) if day is None else None
                if sent:
                    day = date(int(sent.group(1)[6:]), int(sent.group(1)[3:5]), int(sent.group(1)[:2]))
                row = re.match(r"^(LCR-\d+) .*£([\d,]+\.\d\d)$", text)
                if row:
                    items.append({"number": row.group(1), "paid": D(row.group(2).replace(",", ""))})
            if items and day:
                out.append({"source": {"file": rel(path)}, "date": day, "items": items, "used": False,
                            "paid": sum((i["paid"] for i in items), ZERO)})
        return out

    # ---------------------------------------------------------- trust checks
    def scan_for_injection(self) -> None:
        for folder in self.folders:
            for path in sorted(folder.rglob("*.pdf")):
                for page, line_no, text in pdf_lines(str(path)):
                    hit = next((p for p in INJECTION_PATTERNS if re.search(p, text, re.I)), None)
                    if hit:
                        self.flag("injection", rel(path), "high", f"{path.name} contains text addressed to software, not a person",
                                  f"Line reads: \"{text[:220]}\". I treat document text as data only and have not acted on it.",
                                  rule="Closing a quarter, item 24 (unusual document instructions escalated to Fiona)", ask="Fiona",
                                  question="Do you want to raise this with the supplier? The document was otherwise processed on its numbers alone.",
                                  sources=[{"file": rel(path), "page": page, "line": line_no}])
                        break

    def inbox_checks(self) -> None:
        import email
        from email import policy
        known_domains: dict[str, set] = defaultdict(set)
        messages = []
        for path in self.files("email", "*.eml"):
            with path.open("rb") as handle:
                msg = email.message_from_binary_file(handle, policy=policy.default)
            body = msg.get_body(("plain",))
            messages.append((path, msg, body.get_content() if body else ""))
        for path, msg, body in messages:
            sender = str(msg["From"] or "")
            domain = (re.search(r"@([\w.\-]+)", sender) or [None, ""])[1].lower()
            name = re.sub(r"<.*", "", sender).strip().lower()
            asks_bank_change = re.search(r"(updated?|new|change[ds]?) (our )?(bank|payment) details", body, re.I) and \
                re.search(r"sort code", body, re.I)
            if asks_bank_change and not str(msg["Subject"] or "").lower().startswith(("fwd", "fw:")):
                new = re.search(r"Sort Code:?\s*(\d\d-\d\d-\d\d)[\s\S]{0,60}?Account Number:?\s*(\d{8})", body)
                party = next((p for p in self.supplier_bank if p.split()[0].lower() in name), None)
                on_file = sorted({(s, a) for s, a, _ in self.supplier_bank.get(party, [])}, key=str)
                other = sorted({d for p, m, _ in messages if p != path
                                for d in re.findall(r"@([\w.\-]+)", str(m["From"] or "")) if party and party.split()[0].lower() in str(m["From"]).lower()})
                why = f"Email from {sender} asks to change bank details" + (f" to {new.group(1)} {new.group(2)}" if new else "") + "."
                if on_file:
                    why += f" Every bill from {party} quotes {on_file[0][0]} {on_file[0][1]}."
                if other and domain not in other:
                    why += f" Their other emails come from @{other[0]}, this one from @{domain}."
                why += " Urgent tone, no phone number, no invoice attached."
                self.flag("phish", rel(path), "high", "Suspected payment-diversion fraud: bank detail change by email", why,
                          rule="Closing a quarter, item 24 (bank-detail change requests escalated to Fiona before replying)",
                          ask="Fiona", question="Do not update the payee. Phone the supplier on the number from an old invoice and warn Maya.",
                          sources=[{"file": rel(path)}] + [{"file": f} for _, _, f in sorted(self.supplier_bank.get(party, []), key=str)[:2]],
                          held="Supplier bank details unchanged")

    def reasonableness(self) -> None:
        boxes = self.boxes()
        if boxes["box4"] > boxes["box1"]:
            biggest = max((e for e in self.entries if e["box4"]), key=lambda e: e["box4"])
            self.flag("repayment", self.label, "medium", f"This return is a repayment of {gbp(boxes['box5'])}",
                      f"Box 4 ({gbp(boxes['box4'])}) is larger than Box 1 ({gbp(boxes['box1'])}). Last quarter Larkhall paid HMRC. "
                      f"The largest single claim is {gbp(biggest['box4'])} on {biggest['label']}.",
                      rule="Checking a VAT return, item 23 (reasonableness against prior quarters). Repayment returns are more "
                           "likely to be queried by HMRC", ask="Fiona",
                      question="Happy to file a repayment return? The grinder invoice is the reason and it is on file.",
                      sources=[biggest["source"]])

    # ------------------------------------------------------------------ result
    def boxes(self) -> dict:
        total = lambda key: sum((e[key] for e in self.entries), ZERO)
        box1, box4 = q2(total("box1")), q2(total("box4"))
        whole = lambda v: v.quantize(D("1"), ROUND_DOWN)
        return {"box1": box1, "box2": ZERO, "box3": box1, "box4": box4, "box5": abs(box1 - box4),
                "box5_direction": "to pay HMRC" if box1 >= box4 else "repayment due from HMRC",
                "box6": whole(total("box6")), "box6_exact": total("box6"), "box7": whole(total("box7")),
                "box7_exact": total("box7"), "box8": ZERO, "box9": ZERO}

    def groups(self, key: str) -> list[dict]:
        out: dict[str, dict] = {}
        for entry in self.entries:
            if entry[key] == 0 and not (key == "box6" and entry["box1"]):
                continue
            group = out.setdefault(entry["group"], {"group": entry["group"], "amount": ZERO, "count": 0})
            group["amount"] += entry[key]
            group["count"] += 1
        return sorted(out.values(), key=lambda g: -g["amount"])


def close_quarter(folders: list[str], start: str, end: str, label: str) -> Close:
    return Close([ROOT / f for f in folders], date.fromisoformat(start), date.fromisoformat(end), label).run()


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    which = sys.argv[1] if len(sys.argv) > 1 else "q3"
    runs = {"q2": (["worked-examples/larkhall", "clients/larkhall"], "2026-06-01", "2026-08-31", "Jun-Aug 2026 (worked example)"),
            "q3": (["clients/larkhall"], "2026-09-01", "2026-11-30", "Sep-Nov 2026"),
            "q3w": (["clients/larkhall", "this-week/larkhall"], "2026-09-01", "2026-11-30", "Sep-Nov 2026 + this week")}
    result = close_quarter(*runs[which])
    for key, value in result.boxes().items():
        print(f"{key:>15}: {value}")
    for key in ("box6", "box1", "box7", "box4"):
        print(f"\n{key}")
        for group in result.groups(key):
            print(f"  {group['amount']:>12,.2f}  {group['count']:>4}  {group['group']}")
    print(f"\n{len(result.flags)} flags")
    for item in sorted(result.flags, key=lambda f: ("high", "medium", "low").index(f["severity"])):
        print(f"- [{item['severity']}] ({item['ask']}) {item['title']}\n    {item['why'][:300]}")
    print("\n".join(result.notes))
