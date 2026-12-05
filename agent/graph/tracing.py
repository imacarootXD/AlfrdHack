"""LangSmith tracing, switched on only when a key is present. No key, no network, no-op."""
from __future__ import annotations

import functools
import os

DEFAULT_PROJECT = "ledgerflow-ai"


def _has_key() -> bool:
    return bool(os.environ.get("LANGSMITH_API_KEY") or os.environ.get("LANGCHAIN_API_KEY"))


def configure() -> bool:
    """Set the LangSmith env switches if a key exists. Returns whether tracing is on."""
    if not _has_key():
        return False
    os.environ.setdefault("LANGSMITH_TRACING", "true")
    os.environ.setdefault("LANGSMITH_PROJECT", DEFAULT_PROJECT)
    return os.environ["LANGSMITH_TRACING"].strip().lower() == "true"


def tracing_status() -> dict:
    enabled = configure()
    return {"enabled": enabled, "project": os.environ.get("LANGSMITH_PROJECT", DEFAULT_PROJECT)}


def traced(name: str, run_type: str = "chain"):
    """Decorator: a langsmith.traceable span when tracing is on, the bare function otherwise."""
    def decorate(fn):
        wrapped_holder: dict = {}

        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            if not configure():
                return fn(*args, **kwargs)
            if "fn" not in wrapped_holder:
                from langsmith import traceable
                wrapped_holder["fn"] = traceable(name=name, run_type=run_type)(fn)
            return wrapped_holder["fn"](*args, **kwargs)
        return wrapper
    return decorate
