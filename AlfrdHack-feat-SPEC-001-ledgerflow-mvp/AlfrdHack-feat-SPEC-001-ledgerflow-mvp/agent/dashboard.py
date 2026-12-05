"""Dashboard read models for the hosted frontend (/api/dashboard/...).

Every figure is computed from the close engine's output for a run; nothing here is sample data.
`from dashboard import router` then include it on the FastAPI app.
"""
from __future__ import annotations

import re
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from fastapi import APIRouter

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])

CLIENT_ID = "larkhall"
CLIENT_NAME = "Larkhall Coffee Roasters Ltd"
CLIENT_PROFILE = "clients/larkhall/PROFILE.md"
QUEUE_RUN = "q3w"  # the most complete view of the open quarter
SEVERITIES = ("high", "medium", "low")
ZERO = Decimal("0")


def _api() -> Any:
    """The api module that owns the run cache (it is `__main__` under `python api.py`)."""
    main = sys.modules.get("__main__")
    if main is not None and hasattr(main, "get_run") and hasattr(main, "RUNS"):
        return main
    import api  # noqa: PLC0415 - lazy: api imports this module

    return api


def _money(value: Any) -> float:
    return round(float(value), 2)


def _vat_number() -> str | None:
    """Read from the client's profile in the pack; None if the file or the line is missing."""
    path = Path(_api().ROOT) / CLIENT_PROFILE
    if not path.exists():
        return None
    found = re.search(r"VAT registration:\W*(GB\d{9})", path.read_text(encoding="utf-8", errors="replace"))
    return found.group(1) if found else None


def _bank_lines(result: Any) -> list[dict]:
    return [line for line in result.bank if result.in_period(line["date"])]


def _payouts(result: Any) -> list[dict]:
    return [p for p in result.payouts if result.in_period(p["date"])]


def _flag_counts(result: Any, decisions: dict) -> dict:
    open_flags = [f for f in result.flags if f["id"] not in decisions]
    return {"total": len(result.flags), "open": len(open_flags),
            "high_open": sum(1 for f in open_flags if f["severity"] == "high")}


def _week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


@router.get("/clients")
def clients() -> list[dict]:
    api = _api()
    spec = api.RUNS[QUEUE_RUN]
    counts = _flag_counts(api.get_run(QUEUE_RUN), api.load_decisions())
    due = api.obligation(spec["period"])
    if due.get("status") == "F":
        status = "filed"
    else:
        status = "in_review" if counts["open"] else "ready_to_file"
    return [{"id": CLIENT_ID, "name": CLIENT_NAME, "vat_number": _vat_number(), "run": QUEUE_RUN,
             "period": spec["period"], "period_label": api.RUNS["q3"]["label"], "due": due.get("due"),
             "flags": counts["total"], "open_flags": counts["open"], "high_flags": counts["high_open"],
             "status": status}]


@router.get("/queue")
def queue() -> dict:
    api = _api()
    result = api.get_run(QUEUE_RUN)
    decisions = api.load_decisions()
    ordered = sorted(result.flags, key=lambda f: (f["id"] in decisions, api.SEVERITY_ORDER.get(f["severity"], 9)))
    items = [{**api.flag_json(f, decisions), "client_id": CLIENT_ID, "client_name": CLIENT_NAME, "run": QUEUE_RUN,
              "status": decisions[f["id"]]["choice"] if f["id"] in decisions else "open"} for f in ordered]
    return {"run": QUEUE_RUN, "clients_with_data": [CLIENT_ID], "total": len(items),
            "open": sum(1 for i in items if i["status"] == "open"), "items": items}


@router.get("/{run}/summary")
def summary(run: str) -> dict:
    api = _api()
    result = api.get_run(run)  # 404 on an unknown run
    spec = api.RUNS[run]
    lines = _bank_lines(result)
    matched = sum(1 for line in lines if line["matched"])
    payouts = _payouts(result)
    counts = _flag_counts(result, api.load_decisions())
    boxes = result.boxes()
    return {
        "run": run,
        "client": {"id": CLIENT_ID, "name": CLIENT_NAME},
        "total_transactions": len(lines),
        "matched": matched,
        "unmatched": len(lines) - matched,
        "matched_pct": round(100 * matched / len(lines), 1) if lines else 0.0,
        "needs_attention": counts["open"],
        "discrepancies": counts["total"],
        "high_risk": counts["high_open"],
        "stripe": {"payouts": len(payouts), "payouts_matched": sum(1 for p in payouts if p["bank"]),
                   "gross": _money(sum((p["gross"] for p in payouts), ZERO)),
                   "refunds": _money(sum((p["refund"] for p in payouts), ZERO)),
                   "fees": _money(sum((p["fee"] for p in payouts), ZERO)),
                   "net": _money(sum((p["net"] for p in payouts), ZERO))},
        "bank": {"opening": api.to_json(getattr(result, "opening", None)),
                 "closing": api.to_json(getattr(result, "closing", None))},
        "vat": {"box1": _money(boxes["box1"]), "box4": _money(boxes["box4"]), "box5": _money(boxes["box5"]),
                "direction": boxes["box5_direction"]},
        "period": {"key": spec["period"], "start": spec["start"], "end": spec["end"], "label": spec["label"],
                   "due": api.obligation(spec["period"]).get("due")},
    }


@router.get("/{run}/activity")
def activity(run: str) -> list[dict]:
    """One row per calendar week (Monday start) that falls in the period, in date order."""
    result = _api().get_run(run)
    weeks: dict[date, dict] = {}
    day = _week_start(result.start)
    while day <= result.end:
        weeks[day] = {"transactions": 0, "matched": 0, "payouts": 0, "payout_value": ZERO}
        day += timedelta(days=7)
    for line in _bank_lines(result):
        week = weeks[_week_start(line["date"])]
        week["transactions"] += 1
        week["matched"] += 1 if line["matched"] else 0
    for payout in _payouts(result):
        week = weeks[_week_start(payout["date"])]
        week["payouts"] += 1
        week["payout_value"] += payout["net"]
    return [{"week_start": start.isoformat(), "transactions": w["transactions"], "matched": w["matched"],
             "unmatched": w["transactions"] - w["matched"], "payouts": w["payouts"],
             "payout_value": _money(w["payout_value"])} for start, w in weeks.items()]


@router.get("/{run}/status")
def status(run: str) -> dict:
    api = _api()
    result = api.get_run(run)
    decisions = api.load_decisions()
    lines = _bank_lines(result)
    matched = sum(1 for line in lines if line["matched"])
    flags = [{"label": severity.capitalize(), "severity": severity,
              "count": sum(1 for f in result.flags if f["severity"] == severity),
              "open": sum(1 for f in result.flags if f["severity"] == severity and f["id"] not in decisions)}
             for severity in SEVERITIES]
    return {"run": run,
            "transactions": [{"label": "Matched", "count": matched},
                             {"label": "Unmatched", "count": len(lines) - matched}],
            "flags": flags}
