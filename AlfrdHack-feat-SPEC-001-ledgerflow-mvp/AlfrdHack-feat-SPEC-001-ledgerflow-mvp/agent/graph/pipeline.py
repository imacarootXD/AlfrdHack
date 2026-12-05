"""The LedgerFlow pipeline as a LangGraph StateGraph.

ingest -> reconcile -> recall -> explain -> prioritise -> human_review (interrupt) -> finalise

The close engine owns every figure. Nodes after `reconcile` only add advisory text, a
suggestion from memory and a priority. The graph pauses at `human_review`; nothing is
resolved until Fiona's decisions come back through `resume_with_decisions`.
"""
from __future__ import annotations

import hashlib
import os
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from . import cache, llm, memory
from .state import PipelineState
from .tracing import traced, tracing_status

ROOT = Path(__file__).resolve().parent.parent.parent
VAT_DUE = date(2027, 1, 7)
SEVERITY_WEIGHT = {"high": 60, "medium": 30, "low": 10}
URGENCY_MAX, URGENCY_WINDOW_DAYS, HELD_BONUS = 30, 90, 15
VALID_CHOICES = ("approve", "reject", "ask")
INBOX_PREFIXES = ("this-week/",)   # on the very first run only these count as "new"
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".heic", ".webp"}
FOLDER_CLASS = {"bank": "bank", "card": "bank", "stripe": "stripe", "till": "till", "sales-invoices": "invoice",
                "bills": "bill", "e-invoices": "bill", "receipts": "receipt", "email": "email"}
FALLBACK_RUNS = {
    "q3": {"folders": ["clients/larkhall"], "start": "2026-09-01", "end": "2026-11-30", "label": "Sep to Nov 2026"},
    "q3w": {"folders": ["clients/larkhall", "this-week/larkhall"], "start": "2026-09-01", "end": "2026-11-30",
            "label": "Sep to Nov 2026 + this week"},
    "q2": {"folders": ["worked-examples/larkhall", "clients/larkhall"], "start": "2026-06-01", "end": "2026-08-31",
           "label": "Jun to Aug 2026 (already filed)"},
}
_graphs: dict[str, Any] = {}
_latest: dict[str, dict] = {}   # run_key -> last summary, so /explain does not rerun the engine


def run_specs() -> dict:
    """RUNS from the review desk if it imports (it only serves under __main__), else our copy."""
    try:
        from app import RUNS
        return RUNS
    except Exception:
        return FALLBACK_RUNS


def jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        items = [jsonable(v) for v in value]
        return sorted(items, key=str) if isinstance(value, (set, frozenset)) else items
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Path):
        try:
            return value.resolve().relative_to(ROOT).as_posix()
        except ValueError:
            return str(value)
    return value


# ------------------------------------------------------------------------- pure helpers
def classify_file(relative: str) -> str:
    parts = [p.lower() for p in relative.split("/")]
    ext = Path(relative).suffix.lower()
    if "transcripts" in parts:
        return "voice_transcript"
    if any(p.startswith("whatsapp") for p in parts):
        return "chat" if ext == ".txt" else "photo" if ext in IMAGE_EXT else "other"
    for part in reversed(parts[:-1]):
        if part in FOLDER_CLASS:
            return FOLDER_CLASS[part]
    if ext == ".eml":
        return "email"
    return "photo" if ext in IMAGE_EXT else "other"


def list_files(folders: list[str]) -> dict[str, dict]:
    found = {}
    for folder in folders:
        base = ROOT / folder
        for path in sorted(base.rglob("*")) if base.is_dir() else []:
            if path.is_file():
                relative = path.relative_to(ROOT).as_posix()
                found[relative] = {"path": relative, "class": classify_file(relative), "size": path.stat().st_size,
                                   "sha": hashlib.sha256(path.read_bytes()).hexdigest()[:16]}
    return found


def score_flag(flag: dict, today: date | None = None) -> dict:
    """Severity + closeness of the VAT due date + whether money is held out of the return."""
    days_left = (VAT_DUE - (today or date.today())).days
    severity = SEVERITY_WEIGHT.get(flag.get("severity"), 0)
    urgency = round(URGENCY_MAX * min(1.0, max(0.0, 1 - days_left / URGENCY_WINDOW_DAYS)))
    held = HELD_BONUS if flag.get("held") else 0
    return {"score": severity + urgency + held, "severity": severity, "urgency": urgency, "held": held,
            "days_to_vat_due": days_left}


def prioritise_flags(flags: list[dict], today: date | None = None) -> list[dict]:
    scored = [{**flag, "priority": score_flag(flag, today)} for flag in flags]
    return sorted(scored, key=lambda f: (-f["priority"]["score"], f["id"]))


# ------------------------------------------------------------------------------- nodes
@traced("ingest")
def ingest(state: PipelineState) -> dict:
    client = state["client"]
    files = list_files(state["folders"])
    manifest = memory.load_manifest(client)
    if manifest is None:   # first ever run: the standing books are the baseline, the inbox is new
        new = [f for f in files.values() if f["path"].startswith(INBOX_PREFIXES)]
        memory.save_manifest(client, {p: f["sha"] for p, f in files.items() if not p.startswith(INBOX_PREFIXES)})
    else:
        new = [{**f, "changed": f["path"] in manifest} for f in files.values() if manifest.get(f["path"]) != f["sha"]]
    new = [{"changed": False, **f} for f in new]
    return {"files_total": len(files), "new_files": new,
            "log": [f"ingest: {len(files)} files in {len(state['folders'])} folder(s), {len(new)} new since last reviewed run"]}


@traced("reconcile")
def reconcile(state: PipelineState) -> dict:
    from close import close_quarter      # engine modules are top-level names on agent/
    from replies import attach_replies
    result = close_quarter(state["folders"], state["start"], state["end"], state["label"])
    attach_replies(result)
    flags = jsonable(result.flags)
    for flag in flags:
        for reply in flag.get("replies", []):
            reply.pop("folder", None)
    return {"boxes": jsonable(result.boxes()), "flags": flags, "notes": list(result.notes),
            "log": [f"reconcile: engine produced {len(flags)} flags; figures untouched by the agent layer"]}


@traced("recall")
def recall(state: PipelineState) -> dict:
    client = state["client"]
    memory.learn_from_external(client, state["flags"])
    flags = [{**flag, "suggestion": memory.suggestion_for(client, flag)} for flag in state["flags"]]
    hits = sum(1 for f in flags if f["suggestion"])
    return {"flags": flags, "log": [f"recall: {hits} flag(s) have a suggestion from past decisions"]}


@traced("explain")
def explain(state: PipelineState) -> dict:
    client = llm.get_llm()

    def one(flag: dict) -> dict:
        facts = (flag.get("suggestion") or {}).get("facts", [])
        return {**flag, "explanation": llm.explain(flag, facts, llm=client)}

    if client is None:
        flags = [one(flag) for flag in state["flags"]]
    else:
        with ThreadPoolExecutor(max_workers=6) as pool:
            flags = list(pool.map(one, state["flags"]))
    used = Counter(f["explanation"]["mode"] for f in flags)
    return {"flags": flags, "mode": "llm" if client is not None else "rules",
            "log": [f"explain: {dict(used)}"]}


@traced("prioritise")
def prioritise(state: PipelineState) -> dict:
    queue = prioritise_flags(state["flags"])
    return {"queue": queue, "log": [f"prioritise: {len(queue)} flags queued for review"]}


def human_review(state: PipelineState) -> dict:
    """Pause for Fiona. Resumes with a list of {flag_id, choice, note}; only then is memory written."""
    decided = dict(state.get("decisions") or {})
    open_flags = {f["id"]: f for f in state["queue"] if f["id"] not in decided}
    if not open_flags:
        return {}
    incoming = interrupt({"awaiting": "Fiona Keane", "open": [{"id": f["id"], "title": f["title"],
                                                              "score": f["priority"]["score"]} for f in open_flags.values()]})
    errors, learned, log = [], [], []
    for item in incoming if isinstance(incoming, list) else []:
        flag = open_flags.get((item or {}).get("flag_id"))
        choice = (item or {}).get("choice")
        if flag is None or choice not in VALID_CHOICES:
            errors.append(f"decision ignored: flag_id={(item or {}).get('flag_id')!r} choice={choice!r}")
            continue
        episode = memory.record_episode({"flag_id": flag["id"], "kind": flag["kind"], "title": flag["title"],
                                         "choice": choice, "note": str(item.get("note") or "").strip(),
                                         "by": item.get("by"), "client": state["client"], "run_key": state["run_key"]})
        decided[flag["id"]] = episode
        fact = memory.derive_fact(episode, flag, state["client"])
        if fact:
            learned.append(memory.remember_fact(state["client"], fact))
        log.append(f"review: {choice} '{flag['title']}'")
    return {"decisions": decided, "learned": learned, "errors": errors, "log": log}


def _after_review(state: PipelineState) -> str:
    decided = state.get("decisions") or {}
    return "human_review" if any(f["id"] not in decided for f in state["queue"]) else "finalise"


@traced("finalise")
def finalise(state: PipelineState) -> dict:
    """Every flag has a decision: the files in this run are now 'seen'."""
    files = list_files(state["folders"])
    memory.save_manifest(state["client"], {p: f["sha"] for p, f in files.items()})
    return {"log": [f"finalise: review complete, {len(files)} files marked as seen"]}


# ------------------------------------------------------------------------------- graph
def build_graph():
    key = str(memory.memory_dir())
    if key not in _graphs:
        builder = StateGraph(PipelineState)
        for name, node in (("ingest", ingest), ("reconcile", reconcile), ("recall", recall), ("explain", explain),
                           ("prioritise", prioritise), ("human_review", human_review), ("finalise", finalise)):
            builder.add_node(name, node)
        builder.add_edge(START, "ingest")
        builder.add_edge("ingest", "reconcile")
        builder.add_edge("reconcile", "recall")
        builder.add_edge("recall", "explain")
        builder.add_edge("explain", "prioritise")
        builder.add_edge("prioritise", "human_review")
        builder.add_conditional_edges("human_review", _after_review, ["human_review", "finalise"])
        builder.add_edge("finalise", END)
        _graphs[key] = builder.compile(checkpointer=memory.get_checkpointer())
    return _graphs[key]


def _summary(thread_id: str) -> dict:
    snapshot = build_graph().get_state({"configurable": {"thread_id": thread_id}})
    values = snapshot.values or {}
    decisions = values.get("decisions") or {}
    queue = [{**flag, "decision": decisions.get(flag["id"])} for flag in values.get("queue", [])]
    new_files = values.get("new_files", [])
    summary = {
        "thread_id": thread_id, "run_key": values.get("run_key"), "client": values.get("client"),
        "label": values.get("label"), "status": "awaiting_review" if snapshot.next else "complete",
        "mode": values.get("mode", llm.llm_mode()), "tracing": tracing_status(), "cache": cache.stats(),
        "files_total": values.get("files_total", 0), "new_files": new_files,
        "new_files_by_class": dict(Counter(f["class"] for f in new_files)),
        "boxes": values.get("boxes", {}), "notes": values.get("notes", []), "queue": queue,
        "open_count": sum(1 for f in queue if not f["decision"]), "decisions": decisions,
        "learned": values.get("learned", []), "log": values.get("log", []), "errors": values.get("errors", []),
        "vat_due": VAT_DUE.isoformat(),
    }
    if summary["run_key"]:
        _latest[summary["run_key"]] = summary
    return summary


def run_pipeline(run_key: str, thread_id: str | None = None) -> dict:
    """Run to the human-review interrupt and return a JSON-safe summary."""
    specs = run_specs()
    if run_key not in specs:
        raise KeyError(f"unknown run '{run_key}'; expected one of {sorted(specs)}")
    spec = specs[run_key]
    thread_id = thread_id or f"{run_key}-{uuid.uuid4().hex[:8]}"
    initial: PipelineState = {"run_key": run_key, "client": Path(spec["folders"][0]).name, "label": spec["label"],
                              "folders": list(spec["folders"]), "start": spec["start"], "end": spec["end"],
                              "decisions": {}, "learned": [], "log": [], "errors": []}
    build_graph().invoke(initial, {"configurable": {"thread_id": thread_id}})
    return _summary(thread_id)


def resume_with_decisions(thread_id: str, decisions: list[dict]) -> dict:
    """Hand Fiona's decisions to the paused graph. Can be called repeatedly until every flag is decided."""
    config = {"configurable": {"thread_id": thread_id}}
    snapshot = build_graph().get_state(config)
    if not snapshot.values:
        raise KeyError(f"no run found for thread '{thread_id}'")
    if not snapshot.next:
        return {**_summary(thread_id), "errors": ["run already complete; nothing to resume"]}
    build_graph().invoke(Command(resume=list(decisions or [])), config)
    return _summary(thread_id)


def find_flag(run_key: str, flag_id: str) -> dict | None:
    """A flag from the latest run of `run_key`; runs the pipeline once if there is none yet."""
    summary = _latest.get(run_key) or run_pipeline(run_key)
    return next((f for f in summary["queue"] if f["id"] == flag_id), None)


def env_summary() -> dict:
    return {"mode": llm.llm_mode(), "model": llm.model_name() if os.environ.get("OPENAI_API_KEY") else None,
            "tracing": tracing_status(), "cache": cache.stats()}
