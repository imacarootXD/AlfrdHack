# Changelog

All notable changes to this project are recorded here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). The project has no released version yet.

## [Unreleased]

### Changed
- Repository tidy-up: removed a duplicated snapshot of the feature branch and a second copy of the data pack; Person 2's service now reads the pack at the repository root.
- Test-only packages moved to `requirements-dev.txt`.
- README: links block with the Lovable prototype, folder map; `agent/README.md` reduced to a folder map; status tables in `CLAUDE.md` brought up to date.

### Added
- ECharts dashboards, ink theme and motion in `web/`; The Morning Close voice briefing (`agent/voice.py`); `/api/reconcile` serving Person 2's engine.


### Added
- FastAPI JSON API (`agent/api.py`), dashboard read models (`agent/dashboard.py`), LangGraph review pipeline (`agent/graph/`), static review desk (`web/`), four side quests (`agent/sidequests/`), Lovable client code (`integrations/lovable/`), 80 tests.

### Fixed
- Flag ids are scoped to the period, so a decision in one quarter cannot mark a flag in another.
- The draft message to the client keeps a question until a person decides it.
- The decisions file is written atomically.


### Added

- Close engine for Larkhall Coffee Roasters Ltd (`agent/readers.py`, `agent/close.py`): reads bank, Stripe and TillPoint CSVs, invoice, bill, receipt, remittance and card statement PDFs, Peppol e-invoices, emails, the WhatsApp export and voice-note transcripts, unedited. [SPEC-001 FR-1]
- Draft VAT return for Sep to Nov 2026 with every entry traced to a source file and row, or PDF page and line. [FR-2]
- Stripe payout to bank matching. [FR-3]
- Discrepancy flags, each with evidence, the rule, the person to ask and the question. [FR-4]
- Flask reference UI (`agent/app.py`) with return, box drill-down, source viewer and approve / reject / ask saved to `agent/decisions.json`. [FR-5]
- "Sep to Nov 2026 + this week" run that adds `this-week/larkhall` as an input folder with no code change. [FR-6]
- Client replies attached to the flag they answer, as evidence (`agent/replies.py`). [FR-7]
- Self-test run against the filed Jun to Aug 2026 return. [FR-8]
- Flags for a prompt-injection line in a supplier PDF and a bank-detail-change email from a lookalike domain. [FR-9]
- On-disk cache of extracted PDF text, keyed by file size and modified time.
- Data and logic notes (`agent/LARKHALL_DATA_AND_LOGIC.md`), build notes (`agent/README.md`), team plan and API contract (`PLAN.md`).
- Documentation kit: `CLAUDE.md`, SPEC-001 and spec template, PLAN-001, ADR-0001, ADR-0002 and ADR template, threat model, test strategy, learnings, `SECURITY.md`, pull request template, pre-commit configuration, and Claude command files.

### Fixed

- Reply matching no longer links a reply to a flag through the flag's total; itemised amounts only.
- Remittance row pattern now tolerates the combined-remittance table layout.
- Self-test allows a look-ahead folder so a settlement that falls in the next quarter's bank file is found.

### In progress (not in the branch when this entry was written)

- FastAPI JSON API (`agent/api.py`). [FR-10]
- LangGraph review pipeline with three-layer memory, LLM response cache and optional LangSmith tracing (`agent/graph/`). [FR-11]
- Static frontend (`web/`).
- Automated tests (`tests/`), `requirements.txt`, Dockerfile.

### Known limitations

- 21 receipt photos are not read; their VAT is left out of Box 4.
- One client only.
- Nothing is sent to clients; messages are drafts on screen.
- No authentication. Demo-only on synthetic data.
- The linter reports style warnings on `agent/`.
