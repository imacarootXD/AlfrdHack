# PLAN-001: Larkhall VAT close MVP

- **Spec:** `docs/specs/SPEC-001-larkhall-close-mvp.md`
- **Date:** 2026-12-05
- **Source:** the team plan in `PLAN.md`. This file is the short, spec-linked version.

## Affected modules

| Module | Change | Status |
| --- | --- | --- |
| `agent/readers.py`, `agent/close.py`, `agent/replies.py` | Existing engine. Bug fixes only | Implemented |
| `agent/app.py` | Existing Flask reference UI. Kept as fallback | Implemented |
| `agent/api.py` | New FastAPI wrapper around `close_quarter` and `attach_replies` | In progress |
| `agent/graph/` | New LangGraph review pipeline, memory, LLM cache, optional tracing | In progress |
| `web/` | New static frontend | In progress |
| `tests/` | New automated tests | In progress |
| `requirements.txt`, `Dockerfile` | New | In progress |

## Tasks per person

Taken from `PLAN.md`. Only one team member is named in the repository; the others are listed by role.

| Person | Role | Tasks |
| --- | --- | --- |
| 1 (Viraj) | Data and accounting logic | Explain the 16 Oct Stripe payout (70.00 refund, higher fee). Reconcile Maya's input VAT estimate (3,498.40) to the engine's (3,206.20). Hand-check five flags against the source files. Write the README. Seek feedback from an accountant |
| 2 | Backend | `agent/api.py` serving the contract in `PLAN.md`, `/flags` and `/return` first. `tests/test_selftest.py`. Merges. Fresh-clone check |
| 3 | AI agent | Key handling through environment variables. AI output as proposals only, with evidence, approved by a person. `PLAN.md` describes this as vision proposals for photo receipts; the work under way in this branch is described as a LangGraph review pipeline with memory, cache and optional tracing (see ADR-0002). Which of these ships is not yet decided |
| 4 | Frontend | Four screens: return, review queue, box drill-down, source viewer. Approve and reject wired to the decision endpoint. Demo click path and recording. `PLAN.md` names Lovable; the work under way is described as a static frontend in `web/` |

## Dependencies

| Package | Why |
| --- | --- |
| `pdfplumber` | Text extraction from invoice, bill, receipt, remittance and card statement PDFs. Already used by the engine |
| `flask` | The existing reference UI and fallback demo |
| `fastapi` | JSON API with request validation, wrapping the engine without rewriting it |
| `uvicorn` | ASGI server to run FastAPI |
| `langgraph` | Review pipeline as a graph with checkpointed state and a human-in-the-loop interrupt |
| `langchain-openai` | Chat model client for the pipeline. Provider and model are not yet decided |
| `langsmith` | Optional tracing of pipeline runs, off unless configured |
| `pytest` | Test runner |

Versions are not pinned in this branch (no `requirements.txt` yet).

## Risks

| Risk | Mitigation |
| --- | --- |
| A new piece breaks the working engine | The one rule in `PLAN.md`: nothing merges unless `python agent/close.py q2` still prints Box 1 = 3436.27 |
| Rebuilding what exists | Wrap the engine; do not rewrite it (ADR-0001) |
| The LLM invents a number | Model output is a schema-validated proposal a person approves; it never writes to a box |
| Hosted frontend cannot reach a laptop backend | Host the API, use a tunnel, or run the frontend locally. Not yet decided |
| A key is committed | Environment variables only; gitleaks in pre-commit; history check before the repository is made public |
| Unauthenticated API on a public URL | Synthetic data only; stated in `SECURITY.md`; take the deployment down after judging |
| Time | Freeze 60 minutes before the deadline; anything unfinished is cut and labelled |

## Rollback

The Flask reference UI (`python agent/app.py`) works without the API, the pipeline or the frontend and is the fallback demo. Rolling back means demonstrating on it and reverting or not merging the new branches. The engine has no migrations and no persistent state other than `agent/decisions.json` and the text cache in `agent/.cache/`, both of which can be deleted.

## Test plan

All test files are Planned unless present in the branch.

| FR | Test | Level |
| --- | --- | --- |
| FR-1 | Each reader parses a known file from the pack and returns the expected row count or totals | Unit |
| FR-2 | Q3 boxes equal 2,521.93 / 3,206.20 / 684.27 / 110,977 / 80,832; every entry has a source | Integration |
| FR-3 | All 13 Q3 Stripe payouts match the bank | Integration |
| FR-4 | 15 flags on Q3; each has sources, rule, ask and question; BCI-5512 holds 720.00 | Integration |
| FR-5 | Decision POST saves and is returned on the next GET | API |
| FR-6 | `q3w` reads `this-week/larkhall` and differs from `q3` only by the added inputs | Integration |
| FR-7 | The 2 Dec voice note attaches to the 300.00 flag; a 126.00 receipt does not attach to the 3 x 42.00 flag | Unit |
| FR-8 | Q2 Box 1 = 3,436.27 and Box 6 = 104,679; Box 4 is 249.27 below the filed figure | Integration (golden) |
| FR-9 | BE-4289 injection line and the Bluebell bank-change email are both flagged and change no figure | Red team |
| FR-10 | Each endpoint returns the contract shape; path traversal on `/api/source` is refused | API |
| FR-11 | Boxes are identical with the pipeline on and off; invalid model output is discarded | Integration, with the model stubbed |
