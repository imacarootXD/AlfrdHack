---
description: Implement one requirement from an approved plan (IMPLEMENT and VERIFY gates)
---

Implement: $ARGUMENTS

1. Read `CLAUDE.md`, the spec and the plan. Name the FR ID you are implementing. If there is no approved plan, stop and say so.
2. Write a failing test for the acceptance criterion first, then the smallest change that makes it pass.
3. Follow the coding and security rules in `CLAUDE.md`: `Decimal` for money, raw files read-only, every figure with a source, model output as a schema-validated proposal only.
4. Verify, and report the real output of each command:
   - `python agent/close.py q2` (must still print Box 1 = 3436.27)
   - `python -m pytest tests -q`
   - `python -m ruff check agent`
   If a command cannot be run, say "Not run" and why. Never report a pass you did not see.
5. Update `CHANGELOG.md`, the spec's status and traceability table, and add an ADR or a learning if one arose.
6. Commit with a Conventional Commit message that includes the spec ID, for example `feat: add flags endpoint [SPEC-001]`.
7. [STOP] if any check fails. Report the failure; do not weaken a test to get past it.
