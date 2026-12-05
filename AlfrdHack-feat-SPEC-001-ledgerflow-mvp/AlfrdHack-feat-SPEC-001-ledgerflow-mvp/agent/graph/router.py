"""HTTP surface of the agent layer. `from graph.router import router` then include it.

Importing this module is cheap: no engine run, no model client, no key needed.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from . import llm, memory, pipeline

router = APIRouter(prefix="/api/agent", tags=["agent"])


class Decision(BaseModel):
    flag_id: str = Field(min_length=1, max_length=64)
    choice: str = Field(pattern="^(approve|reject|ask)$")
    note: str = Field(default="", max_length=500)


class ResumeBody(BaseModel):
    decisions: list[Decision] = Field(min_length=1, max_length=200)


def _client_name(client: str) -> str:
    if not client.replace("-", "").replace("_", "").isalnum():
        raise HTTPException(status_code=400, detail="invalid client name")
    return client


@router.get("/status")
def status() -> dict:
    return {**pipeline.env_summary(), "memory": memory.counts(), "runs": sorted(pipeline.run_specs())}


@router.post("/run/{run_key}")
def run(run_key: str) -> dict:
    if run_key not in pipeline.run_specs():
        raise HTTPException(status_code=404, detail=f"unknown run '{run_key}'")
    return pipeline.run_pipeline(run_key)


@router.post("/resume/{thread_id}")
def resume(thread_id: str, body: ResumeBody) -> dict:
    try:
        return pipeline.resume_with_decisions(thread_id, [d.model_dump() for d in body.decisions])
    except KeyError:
        raise HTTPException(status_code=404, detail=f"no run found for thread '{thread_id}'") from None


@router.get("/memory/{client}")
def client_memory(client: str) -> dict:
    client = _client_name(client)
    return {"client": client, "facts": memory.all_facts(client),
            "episodes": memory.read_episodes(client, limit=50), "counts": memory.counts(client)}


@router.post("/explain/{run_key}/{flag_id}")
def explain(run_key: str, flag_id: str) -> dict:
    if run_key not in pipeline.run_specs():
        raise HTTPException(status_code=404, detail=f"unknown run '{run_key}'")
    flag = pipeline.find_flag(run_key, flag_id)
    if flag is None:
        raise HTTPException(status_code=404, detail=f"no flag '{flag_id}' in run '{run_key}'")
    client = pipeline.run_specs()[run_key]["folders"][0].rsplit("/", 1)[-1]
    suggestion = memory.suggestion_for(client, flag)
    facts = (suggestion or {}).get("facts", [])
    return {"flag_id": flag_id, "title": flag["title"], "explanation": llm.explain(flag, facts),
            "suggestion": suggestion}
