---
description: Write an implementation plan for an approved spec (PLAN gate)
---

Write an implementation plan for: $ARGUMENTS

1. Read `CLAUDE.md` and the named spec in `docs/specs/`. If the spec does not exist or is not approved, stop and say so.
2. Read the code the change touches before proposing anything.
3. Create `docs/plans/PLAN-<spec number>.md` with: affected modules, ordered tasks with an owner, dependencies (one-line justification each), risks with mitigations, rollback, and a test plan mapped to FR IDs.
4. Prefer wrapping the existing engine to rewriting it (ADR-0001). If the plan needs an architectural decision, say that an ADR is required.
5. Do not write code.
6. [STOP] Present the plan and wait for approval before implementing.
