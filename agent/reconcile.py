"""Person 2's reconciliation and upload engine (backend/app/engine.py), served from the main API.

The engine is loaded from its own file and left unchanged. It reads the same raw pack as the
close engine, so its Stripe-to-bank result can be compared with ours on one screen.
Uploads are parsed in memory and returned; nothing is written to disk or posted to the books.
"""
from __future__ import annotations

import importlib.util
import re
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Request

ROOT = Path(__file__).resolve().parent.parent
ENGINE_FILE = ROOT / "backend" / "app" / "engine.py"
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
UPLOAD_TYPES = {".csv", ".xlsx", ".xls"}
PERIOD = re.compile(r"^\d{4}-\d{2}$")

router = APIRouter(prefix="/api/reconcile")
_engine = None


def engine():
    global _engine
    if _engine is None:
        spec = importlib.util.spec_from_file_location("reconciliation_engine", ENGINE_FILE)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _engine = module
    return _engine


@router.get("/periods")
def periods() -> dict[str, list[str]]:
    bank = ROOT / "clients" / "larkhall" / "bank"
    stripe = ROOT / "clients" / "larkhall" / "stripe"
    found = [f.stem for f in bank.glob("????-??.csv") if (stripe / f"payout_reconciliation_{f.stem}.csv").is_file()]
    return {"periods": sorted(found, reverse=True)}


@router.get("/month/{period}")
def reconcile_month(period: str) -> dict:
    if not PERIOD.fullmatch(period):
        raise HTTPException(422, "Period must use YYYY-MM format.")
    try:
        return engine().reconcile_larkhall(ROOT, period)
    except FileNotFoundError as exc:
        raise HTTPException(404, f"No bank and Stripe files for {period}") from exc
    except Exception as exc:  # noqa: BLE001 - the engine raises several parser errors; none may leak a path
        raise HTTPException(422, f"Could not reconcile {period}: {type(exc).__name__}") from exc


@router.post("/ingest")
async def ingest(request: Request, filename: str = Query(..., min_length=1, max_length=200)) -> dict:
    name = Path(filename).name
    if Path(name).suffix.lower() not in UPLOAD_TYPES:
        raise HTTPException(415, "Upload a CSV or Excel file.")
    body = await request.body()
    if len(body) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File is larger than 5 MB.")
    try:
        records = engine().read_uploaded_file(body, name, "larkhall")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(422, f"Could not read {name}: {exc}") from exc
    return {"client": "larkhall", "filename": name, "count": len(records), "records": records,
            "staged": True, "note": "Parsed in memory only. Nothing was saved or posted to the books."}
