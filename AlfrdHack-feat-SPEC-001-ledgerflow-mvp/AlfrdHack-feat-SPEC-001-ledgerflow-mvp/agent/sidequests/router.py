"""Collects whichever side-quest modules are present; a missing or broken one is skipped."""
from __future__ import annotations

import importlib
import logging

from fastapi import APIRouter

log = logging.getLogger("ledgerflow.sidequests")
router = APIRouter(prefix="/api/sidequests")
QUESTS = ("inbox", "deal", "liedetector", "newlayout")
loaded: dict[str, str] = {}

for name in QUESTS:
    try:
        module = importlib.import_module(f"sidequests.{name}")
        router.include_router(module.router)
        loaded[name] = getattr(module, "TITLE", name)
    except Exception as exc:  # a quest that fails to import must not take the API down
        log.warning("side quest %s not loaded: %s", name, exc)


@router.get("")
def list_quests() -> list[dict[str, str]]:
    return [{"id": name, "title": title, "url": f"/api/sidequests/{name}"} for name, title in loaded.items()]
