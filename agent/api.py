"""JSON API over the close engine (FastAPI). Same engine and decisions file as the Flask desk.

Run:  python agent/api.py   (PORT env, default 8000)   docs at /docs
"""
from __future__ import annotations

import csv
import email
import io
import json
import logging
import os
import re
import sys
import threading
from contextlib import asynccontextmanager
from datetime import date, datetime
from decimal import Decimal
from email import policy
from pathlib import Path
from typing import Any, Literal

AGENT_DIR = Path(__file__).resolve().parent
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

from fastapi import FastAPI, HTTPException, Query  # noqa: E402

try:  # keys come from the environment; a git-ignored .env at the repository root is read if present
    from dotenv import load_dotenv  # noqa: E402

    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except ImportError:
    pass


def _alias_keys() -> None:
    """Accept the spellings used in the team's .env and map them to the names the code reads."""
    env = {k.upper(): v for k, v in os.environ.items() if v}
    for wanted, spellings in {"ELEVENLABS_API_KEY": ("ELEVAN_LABS_API", "ELEVEN_LABS_API_KEY", "ELEVENLABS_API"),
                              "LANGSMITH_API_KEY": ("LANGSMITH_API_KEY",)}.items():
        value = next((env[s] for s in spellings if s in env), None)
        if value and not os.environ.get(wanted):
            os.environ[wanted] = value
    # Gemini through its OpenAI-compatible endpoint, when no OpenAI key is set.
    if env.get("GEMINI_API_KEY") and not os.environ.get("OPENAI_API_KEY"):
        os.environ["OPENAI_API_KEY"] = env["GEMINI_API_KEY"]
        os.environ.setdefault("OPENAI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/")
        os.environ.setdefault("OPENAI_API_BASE", os.environ["OPENAI_BASE_URL"])
        os.environ.setdefault("LEDGERFLOW_MODEL", "gemini-flash-latest")


_alias_keys()
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from close import close_quarter  # noqa: E402
from readers import ROOT, pdf_lines  # noqa: E402
from replies import attach_replies, draft_message  # noqa: E402

log = logging.getLogger("ledgerflow.api")

DECISIONS_FILE = Path(os.environ.get("DECISIONS_FILE") or AGENT_DIR / "decisions.json")
HISTORY_FILE = Path(os.environ.get("HISTORY_FILE") or AGENT_DIR / "review_history.jsonl")
DEFAULT_REVIEWER = "Fiona Keane"
NOTE_MAX = 500
WARM_RUNS = [k.strip() for k in os.environ.get("WARM_RUNS", "q3w").split(",") if k.strip()]

RUNS: dict[str, dict] = {
    "q3": {"folders": ["clients/larkhall"], "start": "2026-09-01", "end": "2026-11-30",
           "label": "Sep to Nov 2026", "period": "26A3", "hint": "Files as they stood on 30 November"},
    "q3w": {"folders": ["clients/larkhall", "this-week/larkhall"], "start": "2026-09-01", "end": "2026-11-30",
            "label": "Sep to Nov 2026 + this week", "period": "26A3",
            "hint": "Adds everything that arrived 1 to 4 December"},
    "q2": {"folders": ["worked-examples/larkhall", "clients/larkhall"], "start": "2026-06-01", "end": "2026-08-31",
           "label": "Jun to Aug 2026 (already filed)", "period": "26A2",
           "hint": "Self-test against the return Tom filed"},
}
BOX_NAMES = {"box1": "VAT due on sales", "box2": "VAT due on acquisitions", "box3": "Total VAT due",
             "box4": "VAT reclaimed on purchases", "box5": "Net VAT", "box6": "Sales excluding VAT",
             "box7": "Purchases excluding VAT", "box8": "Supplies to EU", "box9": "Acquisitions from EU"}
DRILL_BOXES = ("box1", "box4", "box6", "box7")
SELFTEST_PAIRS = (("box1", "vatDueSales"), ("box4", "vatReclaimedCurrPeriod"), ("box5", "netVatDue"),
                  ("box6", "totalValueSalesExVAT"), ("box7", "totalValuePurchasesExVAT"))
SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}
# First match wins: prefix of the engine's `matched` text -> short type.
TYPE_RULES = (("stripe payout", "stripe_payout"), ("customer payment", "customer_payment"),
              ("payment of bill", "bill_payment"), ("debit card purchase", "card_purchase"),
              ("tillpoint card settlement", "market_takings"), ("market cash tin", "market_takings"),
              ("market takings", "market_takings"), ("bank charge", "bank_charge"),
              ("rent standing order", "rent"), ("regular direct debit", "direct_debit"))

_cache: dict[str, Any] = {}
_run_locks: dict[str, threading.Lock] = {key: threading.Lock() for key in RUNS}
_file_lock = threading.Lock()


# ------------------------------------------------------------------ helpers
def to_json(value: Any) -> Any:
    """Engine values -> JSON-safe values: money as 2dp float, dates ISO, paths dropped to text."""
    if isinstance(value, Decimal):
        return round(float(value), 2)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Path):
        return value.as_posix()
    if isinstance(value, dict):
        return {str(k): to_json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [to_json(v) for v in value]
    return value


def get_run(key: str) -> Any:
    if key not in RUNS:
        raise HTTPException(404, f"Unknown run '{key}'. Use one of: {', '.join(RUNS)}")
    with _run_locks[key]:
        if key not in _cache:
            spec = RUNS[key]
            result = close_quarter(spec["folders"], spec["start"], spec["end"], spec["label"])
            attach_replies(result)
            _cache[key] = result
        return _cache[key]


def load_decisions() -> dict:
    if not DECISIONS_FILE.exists():
        return {}
    try:
        return json.loads(DECISIONS_FILE.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        log.error("decisions file %s is not valid JSON: %s", DECISIONS_FILE, exc)
        raise HTTPException(500, "The decisions file is unreadable") from exc


def load_history() -> list[dict]:
    if not HISTORY_FILE.exists():
        return []
    lines = HISTORY_FILE.read_text(encoding="utf-8").splitlines()
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            log.warning("skipping unreadable audit line: %r", line[:80])
    return out


def filed_return(period: str) -> dict | None:
    path = ROOT / "firm" / "hmrc-api" / f"vat-return-{period}-larkhall.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def obligation(period: str) -> dict:
    path = ROOT / "firm" / "hmrc-api" / "vat-obligations-larkhall.json"
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return next((o for o in data["obligations"] if o["periodKey"] == period), {})


def safe_path(relative: str) -> Path:
    """Only real files inside the repo, never dot-folders or dot-files (.git, .env, .idea)."""
    try:
        path = (ROOT / relative).resolve()
    except (OSError, ValueError) as exc:
        raise HTTPException(404, "File not found") from exc
    if not relative or ROOT not in path.parents or not path.is_file():
        raise HTTPException(404, "File not found")
    if any(part.startswith(".") for part in path.relative_to(ROOT).parts):
        raise HTTPException(404, "File not found")
    return path


def reply_json(reply: dict) -> dict:
    return to_json({k: v for k, v in reply.items() if k != "folder"})


def flag_json(flag: dict, decisions: dict) -> dict:
    out = to_json({k: v for k, v in flag.items() if k != "replies"})
    out["replies"] = [reply_json(r) for r in flag.get("replies", [])]
    out["decision"] = decisions.get(flag["id"])
    return out


def transaction_type(matched: str | None) -> str:
    text = (matched or "").lower()
    return next((kind for prefix, kind in TYPE_RULES if text.startswith(prefix)), "other")


def transaction_json(line: dict) -> dict:
    source = line["source"]
    stem = re.sub(r"\D", "", Path(source["file"]).stem)[:6] or f"{line['date']:%Y%m}"
    return {
        "transaction_id": f"lar-bank-{stem}-{source['row']:04d}",
        "date": line["date"].isoformat(),
        "type": transaction_type(line["matched"]),
        "bank_type": line["type"],
        "description": line["description"],
        "amount": to_json(line["amount"]),
        "balance": to_json(line["balance"]),
        "currency": "GBP",
        "source_file": source["file"],
        "source_row": source["row"],
        "status": "matched" if line["matched"] else "unmatched",
        "matched_to": line["matched"],
    }


def warm(keys: list[str]) -> None:
    for key in keys:
        try:
            get_run(key)
            log.info("warmed run %s", key)
        except Exception:  # noqa: BLE001 - warming must never take the server down
            log.exception("warming run %s failed; it will be built on first request", key)


# ---------------------------------------------------------------------- app
@asynccontextmanager
async def lifespan(_: FastAPI):
    keys = [k for k in WARM_RUNS if k in RUNS]
    if keys:
        threading.Thread(target=warm, args=(keys,), name="warm-runs", daemon=True).start()
    yield


app = FastAPI(title="LedgerFlow close engine API", version="1.0.0", lifespan=lifespan)
_origins = [o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "*").split(",") if o.strip()] or ["*"]
app.add_middleware(CORSMiddleware, allow_origins=_origins, allow_methods=["*"], allow_headers=["*"])

BoxKey = Literal["box1", "box4", "box6", "box7"]


class DecisionIn(BaseModel):
    choice: Literal["approve", "reject", "ask", "reopen"]
    note: str = Field(default="", max_length=NOTE_MAX)
    by: str = Field(default=DEFAULT_REVIEWER, min_length=1, max_length=80)


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/api/runs")
def runs() -> list[dict]:
    return [{"run": key, "label": spec["label"], "hint": spec["hint"], "period": spec["period"],
             "start": spec["start"], "end": spec["end"], "ready": key in _cache} for key, spec in RUNS.items()]


@app.get("/api/run/{run}/return")
def vat_return(run: str) -> dict:
    result = get_run(run)
    spec = RUNS[run]
    boxes = result.boxes()
    filed = filed_return(spec["period"])
    selftest = []
    if filed:
        selftest = [{"box": b, "name": BOX_NAMES[b], "mine": to_json(boxes[b]), "filed": round(float(filed[f]), 2),
                     "same": float(boxes[b]) == float(filed[f])} for b, f in SELFTEST_PAIRS]
    due = obligation(spec["period"])
    decisions = load_decisions()
    return {
        "run": run, "label": result.label, "period": spec["period"], "start": spec["start"], "end": spec["end"],
        "boxes": {f"box{n}": to_json(boxes[f"box{n}"]) for n in range(1, 10)},
        "box_names": BOX_NAMES,
        "exact": {"box6": to_json(boxes["box6_exact"]), "box7": to_json(boxes["box7_exact"])},
        "direction": boxes["box5_direction"],
        "due": due.get("due"),
        "obligation": {"due": due.get("due"), "status": due.get("status"), "received": due.get("received")},
        "notes": list(result.notes),
        "selftest": selftest,
        "flag_count": len(result.flags),
        "open_count": sum(1 for f in result.flags if f["id"] not in decisions),
    }


@app.get("/api/run/{run}/box/{box}")
def box_detail(run: str, box: BoxKey) -> dict:
    result = get_run(run)
    boxes = result.boxes()
    groups = []
    for group in result.groups(box):
        entries = [{"date": to_json(e["date"]), "label": e["label"], "amount": to_json(e[box]), "note": e["note"],
                    "sources": to_json(e["sources"])}
                   for e in result.entries if e["group"] == group["group"] and e[box] != 0]
        groups.append({"group": group["group"], "amount": to_json(group["amount"]), "count": group["count"],
                       "entries": entries})
    return {"run": run, "box": box, "name": BOX_NAMES[box], "total": to_json(boxes.get(box + "_exact", boxes[box])),
            "final": to_json(boxes[box]), "groups": groups}


@app.get("/api/run/{run}/transactions")
def transactions(run: str) -> list[dict]:
    result = get_run(run)
    return [transaction_json(line) for line in result.bank if result.in_period(line["date"])]


@app.get("/api/run/{run}/flags")
def flags(run: str) -> list[dict]:
    result = get_run(run)
    decisions = load_decisions()
    ordered = sorted(result.flags, key=lambda f: (f["id"] in decisions, SEVERITY_ORDER.get(f["severity"], 9)))
    return [flag_json(f, decisions) for f in ordered]


@app.post("/api/run/{run}/flags/{flag_id}/decision")
def decide(run: str, flag_id: str, body: DecisionIn) -> dict:
    result = get_run(run)
    flag = next((f for f in result.flags if f["id"] == flag_id), None)
    if flag is None:
        raise HTTPException(404, f"No flag '{flag_id}' in run '{run}'")
    at = datetime.now().isoformat(timespec="seconds")
    note = body.note.strip()
    with _file_lock:
        current = load_decisions()
        if body.choice == "reopen":
            decisions = {k: v for k, v in current.items() if k != flag_id}
        else:
            decisions = {**current, flag_id: {"choice": body.choice, "note": note, "title": flag["title"],
                                              "by": body.by, "at": at}}
        temporary = DECISIONS_FILE.with_suffix(".tmp")
        temporary.write_text(json.dumps(decisions, indent=2), encoding="utf-8")
        os.replace(temporary, DECISIONS_FILE)  # atomic: a reader never sees a half-written file
        audit = {"flag_id": flag_id, "title": flag["title"], "choice": body.choice, "note": note,
                 "by": body.by, "at": at, "run": run}
        with HISTORY_FILE.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(audit, ensure_ascii=False) + "\n")
    return flag_json(flag, decisions)


@app.get("/api/run/{run}/history")
def history(run: str) -> list[dict]:
    if run not in RUNS:
        raise HTTPException(404, f"Unknown run '{run}'")
    return load_history()


@app.get("/api/run/{run}/message")
def message(run: str) -> dict:
    return {"message": draft_message(get_run(run), load_decisions())}


@app.post("/api/rerun/{run}")
def rerun(run: str) -> dict:
    if run not in RUNS:
        raise HTTPException(404, f"Unknown run '{run}'")
    with _run_locks[run]:
        cleared = _cache.pop(run, None) is not None
    return {"run": run, "cleared": cleared}


@app.get("/api/raw")
def raw(file: str = Query(...)) -> FileResponse:
    return FileResponse(safe_path(file))


def _csv_view(path: Path, row: int | None, row_to: int | None, needle: str) -> dict:
    raw_bytes = path.read_bytes()
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw_bytes.decode("cp1252")
    rows = list(csv.reader(io.StringIO(text)))
    last = row_to or row
    parts = needle.split(" ", 1) if needle else []
    return {"kind": "csv", "header": rows[0] if rows else [], "rows": [
        {"n": i, "cells": cells,
         "hit": bool((row and row <= i <= last) or (parts and all(p in ",".join(cells) for p in parts)))}
        for i, cells in enumerate(rows[1:], start=2)]}


def _eml_view(path: Path) -> dict:
    with path.open("rb") as handle:
        msg = email.message_from_binary_file(handle, policy=policy.default)
    body = msg.get_body(("plain",))
    return {"kind": "eml", "body": body.get_content() if body else "",
            "headers": {h: str(msg[h] or "") for h in ("From", "To", "Date", "Subject", "Reply-To")}}


@app.get("/api/source")
def source(file: str = Query(...), row: int | None = None, row_to: int | None = None, page: int | None = None,
           line: int | None = None, filter: str = "") -> dict:  # noqa: A002 - query name is part of the contract
    path = safe_path(file)
    suffix = path.suffix.lower()
    view: dict = {"file": file, "name": path.name, "kind": "other", "needle": filter,
                  "raw_url": f"/api/raw?file={file}"}
    if suffix == ".csv":
        view.update(_csv_view(path, row, row_to, filter))
    elif suffix == ".pdf":
        view.update(kind="pdf", lines=[{"page": p, "n": n, "text": t, "hit": p == (page or 1) and n == line}
                                       for p, n, t in pdf_lines(str(path))])
    elif suffix == ".eml":
        view.update(_eml_view(path))
    elif suffix in (".jpg", ".jpeg", ".png"):
        view.update(kind="image")
    elif suffix in (".txt", ".md", ".xml", ".json"):
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        view.update(kind="text", lines=[{"n": i, "text": t, "hit": i == line} for i, t in enumerate(lines, start=1)])
    return view


try:
    from graph.router import router as agent_router  # optional: the AI agent endpoints (/api/agent/...)
    app.include_router(agent_router)
except Exception as exc:  # noqa: BLE001 - the API must work with or without the agent router
    log.warning("agent router not loaded: %s", exc)

try:
    from dashboard import router as dashboard_router  # optional: read models for the hosted frontend
    app.include_router(dashboard_router)
except Exception as exc:  # noqa: BLE001 - the API must work with or without the dashboard router
    log.warning("dashboard router not loaded: %s", exc)

try:
    from sidequests.router import router as sidequests_router  # optional: the pack's side-quest scenarios
    app.include_router(sidequests_router)
except Exception as exc:  # noqa: BLE001 - the API must work with or without the side quests
    log.warning("side quests router not loaded: %s", exc)

try:
    from voice import router as voice_router  # optional: spoken briefing (ElevenLabs when a key is set)
    app.include_router(voice_router)
except Exception as exc:  # noqa: BLE001 - the API must work with or without the voice router
    log.warning("voice router not loaded: %s", exc)

try:
    from reconcile import router as reconcile_router  # optional: Person 2's reconciliation and upload engine
    app.include_router(reconcile_router)
except Exception as exc:  # noqa: BLE001 - the API must work with or without it
    log.warning("reconcile router not loaded: %s", exc)


if __name__ == "__main__":
    import uvicorn

    logging.basicConfig(level=logging.INFO)
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))  # noqa: S104
