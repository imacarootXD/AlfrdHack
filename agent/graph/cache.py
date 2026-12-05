"""Content-hash cache for model calls: SHA-256(model + prompt) -> JSON file on disk.

The same explanation is never paid for twice, across runs and restarts.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from pathlib import Path

AGENT_DIR = Path(__file__).resolve().parent.parent
_lock = threading.Lock()
_stats = {"hits": 0, "misses": 0}


def cache_dir() -> Path:
    path = Path(os.environ.get("LEDGERFLOW_CACHE_DIR") or AGENT_DIR / ".cache" / "llm")
    path.mkdir(parents=True, exist_ok=True)
    ignore = path / ".gitignore"
    if not ignore.exists():
        ignore.write_text("*\n", encoding="utf-8")
    return path


def cache_key(model: str, prompt: str) -> str:
    return hashlib.sha256(f"{model}\n{prompt}".encode("utf-8")).hexdigest()


def get(model: str, prompt: str):
    path = cache_dir() / f"{cache_key(model, prompt)}.json"
    value = None
    if path.exists():
        try:
            value = json.loads(path.read_text(encoding="utf-8"))["value"]
        except (ValueError, KeyError, OSError):
            value = None  # a corrupt entry is a miss and gets overwritten
    with _lock:
        _stats["hits" if value is not None else "misses"] += 1
    return value


def put(model: str, prompt: str, value) -> None:
    path = cache_dir() / f"{cache_key(model, prompt)}.json"
    tmp = path.with_suffix(f".{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps({"model": model, "value": value}, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def cached_call(model: str, prompt: str, compute):
    """Return (value, was_cached). `compute()` runs only on a miss; its result is stored."""
    value = get(model, prompt)
    if value is not None:
        return value, True
    value = compute()
    put(model, prompt, value)
    return value, False


def stats() -> dict:
    with _lock:
        entries = sum(1 for _ in cache_dir().glob("*.json"))
        return {**_stats, "entries": entries}


def reset_stats() -> None:
    with _lock:
        _stats.update(hits=0, misses=0)
