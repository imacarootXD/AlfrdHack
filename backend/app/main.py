from __future__ import annotations

import os
import re
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .engine import read_uploaded_file, reconcile_larkhall
from .ledgerflow.api import app as ledgerflow_app


app = FastAPI(title="Larkhall Reconciliation API", version="0.1.0")
REVIEW_UI = Path(__file__).with_name("ledgerflow_web")
PACK_ROOT = Path(
    os.environ.get(
        "ALFRD_PACK_ROOT",
        Path(__file__).resolve().parents[2],  # the data pack at the repository root
    )
)
CLIENTS = {"larkhall"}


@app.get("/", include_in_schema=False)
def dashboard() -> FileResponse:
    return FileResponse(Path(__file__).with_name("index.html"))


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/periods")
def periods() -> dict[str, list[str]]:
    bank_dir = PACK_ROOT / "clients" / "larkhall" / "bank"
    stripe_dir = PACK_ROOT / "clients" / "larkhall" / "stripe"
    available = []
    for bank_file in bank_dir.glob("????-??.csv"):
        period = bank_file.stem
        if (stripe_dir / f"payout_reconciliation_{period}.csv").is_file():
            available.append(period)
    return {"periods": sorted(available, reverse=True)}


@app.post("/ingest")
async def ingest_file(
    request: Request,
    client: str = Query("larkhall"),
    filename: str = Query(..., min_length=1),
) -> dict:
    if client not in CLIENTS:
        raise HTTPException(status_code=422, detail="Only the larkhall client is currently supported.")
    if Path(filename).suffix.lower() not in {".csv", ".xlsx", ".xls"}:
        raise HTTPException(status_code=415, detail="Upload a CSV or Excel file.")
    try:
        records = read_uploaded_file(await request.body(), filename, client)
    except (ValueError, KeyError, OSError, UnicodeDecodeError, pd.errors.ParserError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"client": client, "filename": Path(filename).name, "count": len(records), "records": records}


@app.get("/reconcile")
def reconcile(
    period: str = Query(..., pattern=r"^\d{4}-\d{2}$"),
) -> dict:
    if not re.fullmatch(r"\d{4}-\d{2}", period):
        raise HTTPException(status_code=422, detail="Period must use YYYY-MM format.")
    try:
        return reconcile_larkhall(PACK_ROOT, period)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (KeyError, OSError, UnicodeDecodeError, pd.errors.ParserError) as exc:
        raise HTTPException(status_code=422, detail=f"Could not read the Larkhall source files: {exc}") from exc


app.mount("/ledgerflow", ledgerflow_app, name="ledgerflow")
app.mount("/review", StaticFiles(directory=REVIEW_UI, html=True), name="ledgerflow-review")
