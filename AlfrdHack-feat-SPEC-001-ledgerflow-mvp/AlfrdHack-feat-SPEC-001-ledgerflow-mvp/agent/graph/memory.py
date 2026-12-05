"""Three-layer memory, file-backed under agent/.memory/ (override: LEDGERFLOW_MEMORY_DIR).

Layer 1  working   the LangGraph state of one run, checkpointed per thread_id
Layer 2  episodic  every review decision, appended to episodes.jsonl
Layer 3  semantic  durable client facts learned from approved/rejected decisions (facts.json)

Memory only ever produces suggestions shown next to a flag. It never resolves one.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from datetime import datetime
from pathlib import Path

AGENT_DIR = Path(__file__).resolve().parent.parent
MAX_SUGGESTIONS = 3
_lock = threading.RLock()
_checkpointers: dict[str, object] = {}


def memory_dir() -> Path:
    path = Path(os.environ.get("LEDGERFLOW_MEMORY_DIR") or AGENT_DIR / ".memory")
    path.mkdir(parents=True, exist_ok=True)
    ignore = path / ".gitignore"
    if not ignore.exists():
        ignore.write_text("*\n", encoding="utf-8")
    return path


def external_dir() -> Path:
    """Where the review desk writes decisions.json / review_history.jsonl."""
    return Path(os.environ.get("LEDGERFLOW_EXTERNAL_DIR") or AGENT_DIR)


def _read_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return default


def _write_json(path: Path, data) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


# ------------------------------------------------------------------ layer 1: working memory
def get_checkpointer():
    """SQLite checkpointer in the memory dir (survives restarts); in-process MemorySaver otherwise."""
    folder = memory_dir()
    key = str(folder)
    with _lock:
        if key in _checkpointers:
            return _checkpointers[key]
        saver = None
        if os.environ.get("LEDGERFLOW_CHECKPOINTER", "sqlite").lower() != "memory":
            try:
                import sqlite3
                from langgraph.checkpoint.sqlite import SqliteSaver
                saver = SqliteSaver(sqlite3.connect(folder / "checkpoints.sqlite", check_same_thread=False))
                saver.setup()
            except Exception:  # package missing or file locked: fall back, still correct in-process
                saver = None
        if saver is None:
            from langgraph.checkpoint.memory import MemorySaver
            saver = MemorySaver()
        _checkpointers[key] = saver
        return saver


def checkpointer_kind() -> str:
    return type(get_checkpointer()).__name__


# ------------------------------------------------------------------ layer 2: episodic memory
def record_episode(episode: dict) -> dict:
    entry = {"flag_id": episode.get("flag_id"), "kind": episode.get("kind"), "title": episode.get("title"),
             "choice": episode.get("choice"), "note": (episode.get("note") or "")[:500],
             "time": episode.get("time") or datetime.now().isoformat(timespec="seconds"),
             "by": episode.get("by") or "Fiona Keane", "client": episode.get("client"),
             "run_key": episode.get("run_key"), "source": "pipeline"}
    with _lock:
        with (memory_dir() / "episodes.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def _normalise_external(row: dict, source: str) -> dict:
    return {"flag_id": row.get("flag_id") or row.get("flag") or row.get("id"), "kind": row.get("kind"),
            "title": row.get("title"), "choice": row.get("choice") or row.get("decision"),
            "note": row.get("note") or "", "time": row.get("time") or row.get("at") or row.get("ts") or "",
            "by": row.get("by") or "Fiona Keane", "client": row.get("client"), "run_key": row.get("run_key")
            or row.get("run"), "source": source}


def read_episodes(client: str | None = None, limit: int | None = None) -> list[dict]:
    """All decisions on record: ours plus the review desk's files, oldest first, de-duplicated."""
    episodes = _read_jsonl(memory_dir() / "episodes.jsonl")
    outside = external_dir()
    episodes += [_normalise_external(r, "review_history.jsonl") for r in _read_jsonl(outside / "review_history.jsonl")]
    decisions = _read_json(outside / "decisions.json", {})
    if isinstance(decisions, dict):
        episodes += [_normalise_external({**value, "flag_id": flag_id}, "decisions.json")
                     for flag_id, value in decisions.items() if isinstance(value, dict)]
    seen, unique = set(), []
    for episode in episodes:
        key = (episode.get("flag_id"), episode.get("choice"), str(episode.get("time")))
        if key in seen or not episode.get("flag_id"):
            continue
        seen.add(key)
        unique.append(episode)
    if client:
        unique = [e for e in unique if e.get("client") in (None, client)]
    unique.sort(key=lambda e: str(e.get("time") or ""))
    return unique[-limit:] if limit else unique


# ------------------------------------------------------------------ layer 3: semantic memory
def flag_subject(flag: dict) -> str:
    """What the flag is about, stable across quarters: a merchant, a payee or a document number."""
    title = flag.get("title") or ""
    quoted = re.search(r"'([^']+)'", title)
    if quoted:
        return quoted.group(1).strip().upper()
    head = title.split(":", 1)[0].strip()
    if ":" in title and head and head == head.upper() and not re.search(r"-\d", head):
        return head
    return ""


def derive_fact(decision: dict, flag: dict, client: str) -> dict | None:
    """Turn an approved/rejected decision into a durable fact. 'ask' and anything else teach nothing."""
    choice = decision.get("choice")
    if choice not in ("approve", "reject"):
        return None
    kind, subject = flag.get("kind") or "", flag_subject(flag)
    note = (decision.get("note") or "").strip()
    verb = "approved" if choice == "approve" else "rejected"
    if kind == "personal" and subject:
        statement = (f"Merchant {subject} is personal" if choice == "approve"
                     else f"Merchant {subject} is a business cost, not personal")
    elif subject:
        statement = f"{subject}: Fiona {verb} the proposed treatment"
    else:
        statement = f"{flag.get('title') or kind}: Fiona {verb} the proposed treatment"
    if note:
        statement += f" (reason: {note})"
    fact_id = hashlib.sha1(f"{client}|{kind}|{subject or flag.get('id')}".encode()).hexdigest()[:12]
    return {"id": fact_id, "client": client, "kind": kind, "subject": subject, "statement": statement,
            "choice": choice, "note": note, "flag_id": flag.get("id"), "title": flag.get("title"),
            "decided_at": decision.get("time") or decision.get("at") or datetime.now().isoformat(timespec="seconds"),
            "by": decision.get("by") or "Fiona Keane"}


def all_facts(client: str) -> list[dict]:
    return list(_read_json(memory_dir() / "facts.json", {}).get(client, []))


def remember_fact(client: str, fact: dict) -> dict:
    """Upsert by fact id: the most recent decision on the same subject wins."""
    with _lock:
        path = memory_dir() / "facts.json"
        store = _read_json(path, {})
        existing = store.get(client, [])
        previous = next((f for f in existing if f["id"] == fact["id"]), None)
        if previous and str(previous.get("decided_at", "")) > str(fact.get("decided_at", "")):
            return previous
        stored = {**fact, "times_decided": (previous or {}).get("times_decided", 0)
                  + (0 if previous and previous.get("decided_at") == fact.get("decided_at") else 1)}
        store[client] = [f for f in existing if f["id"] != fact["id"]] + [stored]
        _write_json(path, store)
        return stored


def recall_facts(client: str, flag: dict) -> list[dict]:
    """Facts relevant to this flag: same subject first, then same kind of flag."""
    kind, subject = flag.get("kind"), flag_subject(flag)
    matches = []
    for fact in all_facts(client):
        if fact.get("kind") != kind:
            continue
        same = fact.get("flag_id") == flag.get("id") or bool(subject and fact.get("subject") == subject)
        matches.append({**fact, "match": "same_subject" if same else "same_kind"})
    matches.sort(key=lambda f: (f["match"] != "same_subject", str(f.get("decided_at", ""))), reverse=False)
    same = [m for m in matches if m["match"] == "same_subject"]
    similar = sorted((m for m in matches if m["match"] == "same_kind"),
                     key=lambda f: str(f.get("decided_at", "")), reverse=True)
    return (same + similar)[:MAX_SUGGESTIONS]


def suggestion_for(client: str, flag: dict) -> dict | None:
    """The line shown next to a flag. Advisory only: auto_resolve is always False."""
    facts = recall_facts(client, flag)
    if not facts:
        return None
    top = facts[0]
    verb = "approved" if top["choice"] == "approve" else "rejected"
    day = str(top.get("decided_at", ""))[:10]
    because = f" because: {top['note']}" if top.get("note") else " (no reason was recorded)"
    if top["match"] == "same_subject":
        text = f"Last time ({day}) Fiona {verb} this{because}."
    else:
        text = f"A similar flag, \"{top.get('title')}\", was {verb} by Fiona on {day}{because}."
    return {"text": text + " Suggestion only; the decision is yours.", "suggested_choice": top["choice"],
            "match": top["match"], "facts": facts, "auto_resolve": False}


def learn_from_external(client: str, flags: list[dict]) -> list[dict]:
    """Decisions made on the review desk (decisions.json etc.) become facts when the flag is known."""
    by_id = {f["id"]: f for f in flags}
    learned = []
    for episode in read_episodes(client):
        if episode.get("source") == "pipeline" or episode.get("flag_id") not in by_id:
            continue
        fact = derive_fact(episode, by_id[episode["flag_id"]], client)
        if fact:
            learned.append(remember_fact(client, fact))
    return learned


# ------------------------------------------------------------------ file manifest (what is new)
def load_manifest(client: str) -> dict | None:
    return _read_json(memory_dir() / "manifest.json", {}).get(client)


def save_manifest(client: str, files: dict[str, str]) -> None:
    with _lock:
        path = memory_dir() / "manifest.json"
        store = _read_json(path, {})
        store[client] = {**store.get(client, {}), **files}
        _write_json(path, store)


def counts(client: str | None = None) -> dict:
    facts = _read_json(memory_dir() / "facts.json", {})
    return {"episodes": len(read_episodes(client)),
            "facts": sum(len(v) for k, v in facts.items() if client in (None, k)),
            "clients": sorted(facts), "checkpointer": checkpointer_kind(), "dir": str(memory_dir())}
