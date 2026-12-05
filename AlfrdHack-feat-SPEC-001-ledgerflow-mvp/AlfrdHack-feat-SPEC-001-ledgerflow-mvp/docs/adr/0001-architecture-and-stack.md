# ADR-0001: Deterministic engine, advisory LLM, and the stack around them

- **Status:** Accepted
- **Date:** 2026-12-05
- **Deciders:** the team of four
- **Spec:** SPEC-001

## Context

The product produces a VAT return that an accountant must be able to defend. The judging criteria weight "Does it work?" and "Can you trust it?" at 30% each, and ask that numbers trace back and that the agent asks instead of guessing. The pack contains hostile content: a supplier PDF with an instruction addressed to AI assistants and a bank-detail-change email from a lookalike domain.

By mid-day a rule-based engine already existed in `agent/` and reproduced Box 1 and Box 6 of a filed return. The team had a few hours, four people, and no JSON API, no LLM and no tests.

## Decision

1. **A deterministic, rule-based engine computes every figure.** Readers parse the raw files; rules in `agent/close.py` produce box entries, each with a source reference, and flags.
2. **The LLM is advisory only.** It may explain a flag or suggest how a similar item was decided before. Its output is validated against a schema and shown as a proposal for a person to approve. It never writes to a VAT box and has no tools with side effects.
3. **Wrap the engine with FastAPI; do not rewrite it in Pandas.** `agent/api.py` imports `close_quarter` and `attach_replies` and serves the contract in `PLAN.md`.
4. **LangGraph for the review pipeline**, with a human-in-the-loop interrupt at the point where a decision is needed, and checkpointed state so a paused review can resume.
5. **Static frontend on Vercel, API on Railway** via a Dockerfile.
6. **The Flask reference UI stays** as the fallback demo.

## Alternatives considered

### LLM-first extraction

Send each document to a model and have it return the fields, or the return itself.

- For: handles unfamiliar layouts without writing a reader; could read the 21 receipt photos; less parsing code.
- Against: output is not reproducible run to run, so the self-test against the filed return would not be a stable check. A figure's source becomes "the model said so" unless every extraction is also verified by code. Document text enters the prompt, so the injection line in BE-4289 becomes a live attack on the figures, not just a string to flag. Cost and latency scale with about 250 PDFs per run.
- Outcome: rejected for figures. Kept as a possible later use for layouts a reader cannot parse and for photo receipts, as proposals a person approves.

### Rewrite the engine on Pandas

Load everything into DataFrames and express the matching as joins.

- For: joins and group-bys are concise; familiar to more of the team; convenient for the transaction list.
- Against: the engine already works and is checked against a filed return; a rewrite puts that at risk for no change in output. Money would need care to stay in `Decimal` (the default float dtype is wrong for VAT to the penny). Most of the difficulty is in PDF and email parsing and in the rules, which DataFrames do not help with. It adds a dependency the engine does not need.
- Outcome: rejected. Wrap, do not rewrite.

### Extend the Flask app with JSON routes

- For: no new framework; one process.
- Against: no built-in request and response validation; the team wanted typed schemas at the boundary and generated API documentation for the frontend to work against.
- Outcome: not chosen. Flask stays as the fallback UI only. This leaves two web frameworks in the repository, which is a cost.

### A plain function pipeline for the AI step

- For: fewer dependencies; easier to read.
- Against: pause-for-human and resume would have to be built by hand, along with state persistence.
- Outcome: not chosen. If LangGraph is not working by the freeze, this is the fallback: the engine's flags without AI explanations.

## Consequences

- Positive: figures are reproducible and traceable; the self-test is a meaningful regression check; prompt injection cannot alter a figure because no model output reaches a box; the fallback demo does not depend on any new piece.
- Negative: every new document layout needs reader work; photo receipts stay unread until a vision step is added; the rules are Larkhall-specific, so a second client needs new rules; two web frameworks and several LLM-related dependencies to maintain; hosting an unauthenticated API publicly is acceptable only because the data is synthetic.
- Follow-up: authentication before any real data; pin dependency versions; decide the LLM provider and model.

## Implementation status

- Engine and Flask reference UI: in the repository.
- FastAPI wrapper, LangGraph pipeline, static frontend, Dockerfile: in progress; not in this branch when this ADR was written.
- Vercel and Railway deployments: planned; none is recorded in the repository.
