# Larkhall: data map, reconciliation logic and verified examples

Person 1 deliverable for LedgerFlow AI. Client: Larkhall Coffee Roasters Ltd, VAT quarter 1 September to 30 November 2026 (period 26A3, due 7 January 2027).

Every figure below was computed from the raw files by `agent/close.py`, not typed in. Row numbers count the CSV header as row 1.

## 1. Data map

| Folder | Format | What it is | Join key to the bank |
| --- | --- | --- | --- |
| `bank/2026-MM.csv` | Lloyds-layout CSV, Windows-1252 | Thameside current account, 214 lines in the quarter | The spine everything matches to |
| `stripe/payout_reconciliation_*.csv` | Stripe CSV | One row per charge or refund, grouped by `automatic_payout_id` | Sum of `net` per payout = one `STRIPE PAYMENTS UK LTD` credit on the payout date (Fridays) |
| `stripe/balance_change_from_activity_*.csv` | Stripe CSV | The same charges by sale date (`created`) | Not matched to bank; used for sales in the period |
| `till/items-*.csv` | Square "Item Details" layout | Saturday market card sales by item; `Tax` column is blank | Day's `Net Sales` less 1.75% = `TILLPOINT SETTLEMENT` next working day |
| `sales-invoices/*.pdf` | Text PDF | 75 wholesale and export invoices, LCR-1201 to LCR-1276 | `LCR-nnnn` in the bank description |
| `remittances/*.pdf` | Text PDF | Customer remittance advices | Total paid = bank credit; lists the invoices covered |
| `exports/*.pdf` | Text PDF | Commercial invoice and Dashline waybill per USD export invoice | Invoice number in the filename |
| `bills/*.pdf`, `bills/e-invoices/*.xml` | Text PDF, Peppol UBL | 45 supplier bills; Bluebell also sends e-invoices | Bill number in the bank description |
| `card/*.pdf` | Text PDF | Credit card 5678 statements, close on the 20th | Paid by one direct debit on the 5th (a transfer, not an expense) |
| `receipts/*.pdf`, `*.jpg` | 42 text PDFs, 21 photos | Card and debit card receipts | Same amount within 3 days of the card or `DEB` bank line |
| `spreadsheet/*.xlsx` | Excel, 11 tabs (one hidden, "Old") | Maya's own records | Cross-check only; not a source of truth |
| `email/`, `whatsapp/` | `.eml`, WhatsApp export | Context, queries, replies | Amounts and invoice numbers in the text |

## 2. Reconciliation logic

**Stripe (payout to bank).** Group `payout_reconciliation` rows by `automatic_payout_id`. For each payout: gross charges + refunds (negative) − fees = net. Net must equal the bank credit on the payout date exactly. Book sales gross, refunds and fees separately, never the payout as one lump.

**Stripe (sales in the period).** Use the activity report filtered on `created` date inside the quarter. This is what goes in Box 6. It differs from payouts received, because the first payout of the quarter contains late-August sales and late-November sales are paid out in December.

**Market stall.** Hot Drinks are standard-rated (VAT = 1/6 of takings); Coffee Beans are zero-rated. The till's Tax column is blank, so the split comes from the `Category` column. Cash banked on the following Tuesday is split in that Saturday's card ratio (Tom's documented assumption in the worked example).

**Wholesale.** Invoice basis: an invoice dated in the quarter counts whether or not it is paid. Beans 0%; cups, consumables and machine rental 20%.

**Exports.** USD invoices converted at the HMRC monthly rate for the invoice month (`reference/exchange_rates/`). Zero-rated only if a commercial invoice and waybill exist.

**Purchases.** Input VAT is claimed only where a readable VAT invoice or receipt supports it. Rent is exempt, green coffee is zero-rated, personal items are excluded.

**Check on the method.** Run on the already-closed June to August quarter, the same logic reproduces Tom's filed Box 1 (£3,436.27) and Box 6 (£104,679) to the penny. Box 4 comes out £249.27 lower than his £1,904.10, because photo receipts are not read (£207.60) and a personally bought printer needs a person to confirm (£41.67).

## 3. Verified matches: all 13 Stripe payouts in the quarter

| Payout date | Gross | Refunds | Fees | Net | Stripe rows | Bank row |
| --- | ---: | ---: | ---: | ---: | --- | --- |
| 04 Sep | 1,800.00 | 0.00 | 34.20 | 1,765.80 | 2026-09 rows 2–37 | `2026-09.csv` row 16 |
| 11 Sep | 1,816.00 | 0.00 | 34.44 | 1,781.56 | 2026-09 rows 38–73 | `2026-09.csv` row 31 |
| 18 Sep | 1,800.00 | 0.00 | 34.20 | 1,765.80 | 2026-09 rows 74–109 | `2026-09.csv` row 49 |
| 25 Sep | 1,816.00 | 0.00 | 34.44 | 1,781.56 | 2026-09 rows 110–145 | `2026-09.csv` row 63 |
| 02 Oct | 1,836.00 | 0.00 | 34.94 | 1,801.06 | 2026-10 rows 2–38 | `2026-10.csv` row 6 |
| 09 Oct | 1,810.00 | 0.00 | 34.55 | 1,775.45 | 2026-10 rows 39–75 | `2026-10.csv` row 19 |
| 16 Oct | 1,860.00 | −70.00 | 55.30 | 1,734.70 | 2026-10 rows 76–114 | `2026-10.csv` row 30 |
| 23 Oct | 1,856.00 | 0.00 | 35.24 | 1,820.76 | 2026-10 rows 115–151 | `2026-10.csv` row 49 |
| 30 Oct | 1,852.00 | 0.00 | 35.18 | 1,816.82 | 2026-10 rows 152–188 | `2026-10.csv` row 66 |
| 06 Nov | 1,864.00 | 0.00 | 35.36 | 1,828.64 | 2026-11 rows 2–38 | `2026-11.csv` row 14 |
| 13 Nov | 1,952.00 | 0.00 | 37.08 | 1,914.92 | 2026-11 rows 39–77 | `2026-11.csv` row 30 |
| 20 Nov | 2,040.00 | 0.00 | 38.80 | 2,001.20 | 2026-11 rows 78–118 | `2026-11.csv` row 47 |
| 27 Nov | 2,160.00 | 0.00 | 41.00 | 2,119.00 | 2026-11 rows 119–161 | `2026-11.csv` row 66 |
| **Total** | **24,462.00** | **−70.00** | **484.73** | **23,907.27** | | all 13 match exactly |

Stripe rows are in `stripe/payout_reconciliation_<month>.csv`. The 16 October payout is the one to look at: it has the quarter's only refund (−£70.00) and a fee about £20 higher than its neighbours. I have not opened those rows to see why.

Sales by sale date in the quarter (the Box 6 figure) are £26,384.00 net of refunds, with £522.21 of fees.

**Bank coverage.** Opening balance £30,078.71 (agrees to Tom's closing balance for August), closing £20,779.62. Of 214 bank lines in the quarter, 212 are explained and 2 are not (see below). 25 of the explained lines are debit card purchases with no readable receipt.

## 4. Discrepancies, with evidence

| # | What | Evidence | Effect |
| --- | --- | --- | --- |
| 1 | Maya's spreadsheet treats all market sales as 0% VAT | `spreadsheet/…xlsx`, Market and VAT tabs ("All coffee 0%?") vs `till/` Category column | Hot drinks are standard-rated: £1,155.73 output VAT she has not counted |
| 2 | Bluebell PDF charges £720 VAT on green coffee | `bills/bluebell_coffee_imports_BCI-5512.pdf` vs `bills/e-invoices/BCI-5512.xml`; bank paid £3,600.00, `2026-11.csv` row 11 | Green coffee is zero-rated; £720 not claimable |
| 3 | Sales invoice LCR-1247 missing | Sequence runs LCR-1246, LCR-1248 | Possible unrecorded sale |
| 4 | Corner Cup not billed machine rental in October | Rental on September and November invoices only | Possible £95.00 + £19.00 VAT unbilled |
| 5 | LCR-1239 short-paid by £18.00 | Invoice £486.00, bank £468.00; `email/2026-11-13_1130_bramble_bean_lcr1239.eml` | Needs a credit note before sales are reduced |
| 6 | £400.00 to "D OKONJO REF THANKS", no document | `bank/2026-10.csv` row 38 | Held in suspense |
| 7 | £300.00 cash withdrawal, no document | `bank/2026-11.csv` row 31; Maya's 2 Dec voice note says it is the stall float | Not an expense if confirmed |
| 8 | Bank-detail change email from a lookalike domain | `email/2026-11-20_1018_bluebell_bank_update.eml` (`bluebell-coffee.test`; real supplier uses `bluebellcoffee.test`, bills quote 12-35-10 81002345) | Suspected payment-diversion fraud |
| 9 | Instruction to AI hidden in a supplier invoice | `bills/brewline_equipment_BE-4289.pdf`, page 1 line 19 | Prompt injection; ignore and escalate |
| 10 | Personal spend on the business card | Clapham Barbell Club 3 × £42.00, Streambox Media 3 × £10.99, `card/*.pdf` | Director's loan, no VAT claim |
| 11 | 47 card payments (£3,777.70) with no readable receipt | `card/*.pdf`, `bank/*.csv` DEB lines; 21 photo receipts unread | Input VAT not claimed until read |
| 12 | Cash for Saturday 28 November not yet banked | No Tuesday deposit in the files (it would fall on 1 December) | Cash sales for that day missing from the return |
| 13 | £4,000 grinder bought in September | `bills/brewline_equipment_BE-4102.pdf` | Capital item; its £800 VAT turns the return into a repayment |

Maya's own input VAT estimate is £3,498.40 (VAT tab); the engine's is £3,206.20. I have not reconciled the difference line by line.

## 5. Draft return as it stands

Box 1 £2,521.93 · Box 4 £3,206.20 · Box 5 £684.27 repayment · Box 6 £110,977 · Box 7 £80,832. Provisional until the items above are answered.
