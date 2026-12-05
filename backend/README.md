# Larkhall Reconciliation

Local reconciliation engine for normalising Larkhall bank and Stripe exports, preserving source evidence, and matching Stripe payouts to bank credits. Includes a small browser dashboard for reviewing results and previewing uploaded files.

## Setup

Python 3.10+ is required. Install dependencies:

```powershell
python -m pip install -r requirements.txt
```

Start the app from the repository root:

```powershell
python -m uvicorn app.main:app --app-dir backend --reload --port 8765
```

Open `http://127.0.0.1:8765` to view the dashboard. The bundled local data pack is detected automatically. To use a different pack, set `ALFRD_PACK_ROOT` to its root folder (the folder containing `clients/`) before starting the server.

## API

- `GET /health` checks that the service is running.
- `GET /periods` lists periods with both bank and Stripe source files.
- `GET /reconcile?period=2026-09` calculates Stripe gross sales, refunds, disputes, fees and net payouts, matches each payout to the same-day Larkhall bank credit, and reports unmatched or inconsistent records.
- `POST /ingest?client=larkhall&filename=bank.xlsx` accepts raw CSV or Excel bytes. Excel records include the worksheet name as well as file and row provenance. CSV/Excel exports must contain a supported bank, Stripe, or generic date/description/amount column layout.
- `GET /docs` opens the interactive API documentation.

Uploads are processed in memory and are not written to disk. The dashboard displays normalized records without persisting the uploaded file.

The normalised transaction shape follows the pack's `schema/transaction.schema.json` fields, with `source.sheet` added for Excel provenance and Stripe gross/fee/net/payout details retained. Foreign-currency values are not converted without an exchange rate; `amount_gbp` is therefore `null` for non-GBP uploads.

## Tests

```powershell
python -m unittest discover -s tests -v
```
