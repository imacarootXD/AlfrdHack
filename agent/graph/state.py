"""Typed state for the pipeline. Everything in it is JSON-safe so it can be checkpointed."""
from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict


class PipelineState(TypedDict, total=False):
    run_key: str
    client: str
    label: str
    folders: list[str]
    start: str
    end: str
    files_total: int
    new_files: list[dict[str, Any]]       # {path, class, size, changed}
    boxes: dict[str, Any]
    notes: list[str]
    flags: list[dict[str, Any]]           # engine flags, then enriched by recall/explain
    queue: list[dict[str, Any]]           # flags sorted for review, each with a priority
    decisions: dict[str, dict[str, Any]]  # flag id -> Fiona's decision
    learned: Annotated[list[dict[str, Any]], operator.add]   # facts written this run
    mode: str                             # "llm" or "rules"
    log: Annotated[list[str], operator.add]
    errors: Annotated[list[str], operator.add]
