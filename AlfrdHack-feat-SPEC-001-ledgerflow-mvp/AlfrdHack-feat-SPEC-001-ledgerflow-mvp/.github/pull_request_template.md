## What and why

<!-- One or two sentences. Link the spec and requirement: SPEC-001 FR-x -->

- Spec / requirement:
- Plan:

## Changes

-

## How it was verified

State what you actually ran and what it printed. Write "Not run" where that is the truth.

- [ ] `python agent/close.py q2` prints Box 1 = 3436.27
- [ ] `python -m pytest tests -q` (result: )
- [ ] `python -m ruff check agent` (new warnings: )
- [ ] Manual check (describe):

## Checklist

- [ ] Maps to a functional requirement and meets its acceptance criteria
- [ ] Every new figure traces to a source file and row
- [ ] No raw data file edited
- [ ] No secrets, no real data
- [ ] Any LLM output is schema-validated and shown as a proposal; it changes no figure
- [ ] Input from the browser is validated (run, box, flag ID, choice, file path)
- [ ] CHANGELOG updated; spec status and traceability updated
- [ ] ADR added for any architectural decision; learning added for any surprise

## Not done, mocked or cut

<!-- Be specific. "Nothing" is a valid answer only if true. -->

## Risk and rollback

<!-- What could break, and how to undo it. The Flask reference UI is the fallback demo. -->
