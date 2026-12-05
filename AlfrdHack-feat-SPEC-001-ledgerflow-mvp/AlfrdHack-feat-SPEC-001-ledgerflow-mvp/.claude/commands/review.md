---
description: Review a change against the spec and the Definition of Done (REVIEW gate)
---

Review: $ARGUMENTS

If no target is given, review the diff between the current branch and its base.

1. Read `CLAUDE.md`, the relevant spec and `docs/THREAT_MODEL.md`.
2. Read the full diff and the surrounding code. Do not edit anything.
3. Check, in this order:
   - Security: secrets, unvalidated input, path traversal on the source viewer, document or model content treated as an instruction, model output reaching a figure or a decision.
   - Correctness: does it meet the acceptance criteria of the FR it claims? Is money in `Decimal`? Does every figure carry a source?
   - Truthfulness: does any document, comment or message claim something the repository does not show?
   - Tests: do they exist, and do they test the behaviour?
   - Quality: naming, function size, error handling, leftover debug output.
4. Run the checks in the Definition of Done and report their real output.
5. Report findings as CRITICAL, HIGH, MEDIUM or LOW, each with file, line, the problem and a suggested fix. End with Approve, Warning or Block.
6. [STOP] Do not fix anything until asked.
