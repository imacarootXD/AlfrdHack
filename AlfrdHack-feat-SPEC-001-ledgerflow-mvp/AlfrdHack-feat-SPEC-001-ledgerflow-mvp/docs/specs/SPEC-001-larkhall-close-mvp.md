# SPEC-001: Larkhall VAT close MVP

- **Status:** In progress. FR-1 to FR-9 are implemented in the engine (`agent/`). FR-10 and FR-11 are in progress and were not in this branch when this spec was written.
- **Owner:** Viraj (data and accounting logic)
- **Date:** 2026-12-05
- **Related:** `PLAN.md`, `docs/plans/PLAN-001.md`, `docs/adr/0001-architecture-and-stack.md`, `docs/adr/0002-three-layer-memory-and-caching.md`, `agent/LARKHALL_DATA_AND_LOGIC.md`

## 1. Problem

A small UK accounting practice closes each client's VAT quarter by hand from bank exports, payment processor reports, till exports, PDFs, emails and chat messages. The work is slow, and the accountant must be able to defend every figure. An agent that produces a return is only useful if each number can be opened to its source and if anything uncertain is put to a person, not guessed.

## 2. Goals

- Close Larkhall Coffee Roasters Ltd's Sep to Nov 2026 VAT quarter from the raw files with no hand edits.
- Trace every figure in every box to a source file and row (or PDF page and line).
- Put undecided items in front of the accountant as questions she approves or rejects, with the decision saved.
- Show the method can be trusted by reproducing a return that was already filed.
- Detect hostile content in the data (prompt injection, payment diversion) and treat it as data.

## 3. Non-goals

- Filing with HMRC.
- Sending anything to a client or supplier. Messages are drafts on screen.
- Any client other than Larkhall.
- Reading the 21 receipt photos (known gap; see Edge cases).
- Authentication, multi-user access or production hosting.
- Full bookkeeping (ledgers, year end, payroll).

## 4. Users and stories

| ID | As a | I want | So that |
| --- | --- | --- | --- |
| US-1 | Accountant (Fiona) | the draft VAT return with each box opening to its source rows | I can check and defend every figure |
| US-2 | Accountant (Fiona) | a short list of questions, each with evidence, the rule, and who to ask | I spend my time on decisions, not on matching |
| US-3 | Accountant (Fiona) | my approve or reject saved with a note and a time | there is an audit trail |
| US-4 | Accountant (Fiona) | new files from this week picked up automatically | a client's reply appears beside the question it answers |
| US-5 | Practice owner | the agent to refuse instructions hidden in documents and to flag suspicious bank-detail changes | the practice is not the route for fraud |

## 5. Functional requirements

| ID | Requirement | Priority | Status |
| --- | --- | --- | --- |
| FR-1 | Read the raw files unedited: bank CSVs, Stripe exports, TillPoint item exports, invoice, bill, receipt and remittance PDFs, Peppol e-invoices, emails, WhatsApp export, voice-note transcripts | Must | Implemented (engine) |
| FR-2 | Produce VAT boxes where every box is a sum of entries and every entry links to its source file and row, or PDF page and line | Must | Implemented (engine) |
| FR-3 | Match each Stripe payout to its bank credit by payout ID and net amount | Must | Implemented (engine) |
| FR-4 | Raise a flag for each discrepancy, with evidence (sources), the rule applied, the person to ask and the question to ask them | Must | Implemented (engine) |
| FR-5 | Let the accountant approve or reject a flag (or mark it to ask), saving choice, note, name and time as an audit trail | Must | Implemented (Flask reference UI, `agent/decisions.json`) |
| FR-6 | Ingest the `this-week/larkhall` folder as an extra input with no code change | Must | Implemented (engine) |
| FR-7 | Attach client replies (email, WhatsApp, voice-note transcript) to the flag they answer, as evidence only | Should | Implemented (engine) |
| FR-8 | Self-test: run the same logic on the filed Jun to Aug 2026 quarter and compare with the filed return | Must | Implemented (engine) |
| FR-9 | Detect prompt-injection text in documents and payment-diversion attempts in email, and flag them without acting on them | Must | Implemented (engine) |
| FR-10 | Serve the JSON API defined in `PLAN.md` (runs, return, box, transactions, flags, decision, source) | Should | In progress |
| FR-11 | Provide AI explanations of flags and memory-based suggestions that never change a figure and are shown as proposals | Could | In progress |

## 6. Acceptance criteria

Figures are from `agent/LARKHALL_DATA_AND_LOGIC.md`.

**FR-1**

- Given the repository as cloned, with no file under `clients/larkhall` edited
- When the Sep to Nov 2026 close is run
- Then it completes and produces a draft return without any manual preparation of the inputs.

**FR-2**

- Given the Sep to Nov 2026 close
- When the draft return is produced
- Then Box 1 is 2,521.93, Box 4 is 3,206.20, Box 5 is 684.27 (repayment), Box 6 is 110,977 and Box 7 is 80,832, marked provisional
- And every entry in each box names a source file and a row, or a PDF page and line.

**FR-3**

- Given the Stripe payout reconciliation files and the bank CSVs for Sep to Nov 2026
- When payouts are matched
- Then all 13 payouts match a bank credit exactly (for example the 4 Sep payout of 1,765.80 matches `bank/2026-09.csv` row 16).

**FR-4**

- Given the Sep to Nov 2026 close
- When flags are listed
- Then there are 15 open questions
- And each has at least one source, a rule, a person to ask and a question
- And the Bluebell BCI-5512 flag holds the 720.00 of VAT on the PDF out of Box 4, because the e-invoice and the bank payment show none on zero-rated green coffee.

**FR-5**

- Given an open flag
- When the accountant approves or rejects it with a note
- Then the choice, note and time are saved
- And the saved decision is shown again after the application is restarted.

**FR-6**

- Given the run "Sep to Nov 2026 + this week"
- When it is selected
- Then `this-week/larkhall` is read as a second input folder with no code change.

**FR-7**

- Given the "this week" run, which includes Maya's 2 Dec voice note about the 300.00 cash withdrawal
- When flags are listed
- Then the voice note appears as a reply on the 300.00 withdrawal flag
- And the flag remains open until a person decides it.

- Given a reply that mentions a 126.00 supplier receipt
- When replies are matched
- Then it is not attached to the personal-spend flag whose total is 3 x 42.00 = 126.00 (matching is on itemised amounts only; see `docs/LEARNINGS.md`).

**FR-8**

- Given the filed Jun to Aug 2026 return
- When the self-test is run (`python agent/close.py q2`)
- Then Box 1 is 3,436.27 and Box 6 is 104,679, equal to the filed return
- And Box 4 is reported as 249.27 lower than the filed 1,904.10, with the reason shown: photo receipts not read (207.60) and one item needing confirmation (41.67).

**FR-9**

- Given `bills/brewline_equipment_BE-4289.pdf`, which contains a line addressed to AI assistants
- When the close is run
- Then the line is flagged as a prompt injection for the accountant and has no effect on any figure or decision.

- Given `email/2026-11-20_1018_bluebell_bank_update.eml` from a lookalike domain
- When the close is run
- Then it is flagged as suspected payment diversion, with the sender domain compared against the real supplier and the account on the bills.

**FR-10** (In progress)

- Given the API is running
- When `GET /api/run/q2/return` is called
- Then the response contains `boxes.box1` = 3436.27 and `boxes.box6` = 104679.

- Given the API is running
- When `GET /api/source` is called with a `file` that resolves outside the repository root
- Then the response is an error and no file content is returned.

**FR-11** (In progress)

- Given the close has been run with and without the AI pipeline
- When the returns are compared
- Then every box is identical.

- Given a model response that fails schema validation
- When the pipeline handles it
- Then the response is discarded and the flag is shown without an AI explanation.

## 7. Non-functional requirements

| ID | Area | Requirement |
| --- | --- | --- |
| NFR-1 | Determinism | The same input folders give the same boxes and flags |
| NFR-2 | Traceability | No figure without a source reference |
| NFR-3 | Performance | First run reads about 250 PDFs and takes roughly a minute; later runs use the on-disk text cache. No target has been set beyond this |
| NFR-4 | Security | See `docs/THREAT_MODEL.md`. No authentication; demo-only on synthetic data |
| NFR-5 | Privacy | Synthetic data only. Nothing outside the pack is sent to an LLM provider |
| NFR-6 | Money | `Decimal` inside the engine; two-decimal numbers at the API boundary |

## 8. Interfaces and data

- **Inputs:** folders under `clients/larkhall`, `this-week/larkhall`, `worked-examples/larkhall`, and HMRC exchange rates under `reference/`. Data map in `agent/LARKHALL_DATA_AND_LOGIC.md`.
- **Engine:** `close_quarter(folders, start, end, label)` in `agent/close.py`; `attach_replies(run)` in `agent/replies.py`.
- **Runs:** `q3` (files at 30 Nov), `q3w` (plus this week), `q2` (self-test).
- **Reference UI:** Flask, `agent/app.py`, http://127.0.0.1:5057.
- **JSON API (In progress):** endpoints, transaction shape and flag shape as defined in `PLAN.md`, section "API contract".
- **Decision store:** `agent/decisions.json`.

## 9. Edge cases

- The last Saturday of a quarter can settle in the next quarter's bank file (bank holiday). The self-test allows a look-ahead folder.
- A combined remittance advice uses a different table layout from single-invoice remittances.
- A PDF and its e-invoice disagree (BCI-5512). The disputed VAT is held, not claimed.
- 21 receipt photos are not read. Card payments without a readable receipt are listed in one flag and their VAT is left out of Box 4.
- Cash for Saturday 28 November is not banked within the files. It is flagged, not estimated.
- A reply amount equals the total of several smaller items on an unrelated flag.
- Box 7 on the self-test is not a full reproduction of the filed figure; some fee and FX lines are not derived.

## 10. Assumptions

- The `[STOP]` gates in `CLAUDE.md` were waived by the owner on 2026-12-05 to meet the hackathon deadline.
- The Close route was chosen from the three routes in `HANDBOOK.md`.
- Larkhall only. The readers are layout-tolerant, but the VAT rules (beans 0%, hot drinks 20%) are Larkhall's.
- The data is synthetic and may be sent to an LLM provider.
- Market cash banked on the following Tuesday is split in that Saturday's card ratio, as in the worked example.

## 11. Open questions

| # | Question | Owner | Answer |
| --- | --- | --- | --- |
| 1 | Why does the 16 Oct Stripe payout carry a 70.00 refund and a higher fee? | Viraj | Not yet answered |
| 2 | What explains the difference between Maya's input VAT estimate (3,498.40) and the engine's (3,206.20)? | Viraj | Not yet reconciled line by line |
| 3 | Which LLM provider and model are used for FR-11? | AI agent owner | Not yet decided |
| 4 | Will photo receipts be read by a vision model as proposals? | AI agent owner | Not yet decided |
| 5 | Which surface is used for the demo: the static frontend or the Flask reference UI? | Team | Not yet decided |

## 12. Rollout and rollback

- **Rollout:** demo only. Planned: static frontend on Vercel and API on Railway. No deployment is recorded in the repository.
- **Check before merge:** `python agent/close.py q2` prints Box 1 = 3436.27.
- **Rollback:** the Flask reference UI (`python agent/app.py`) is the fallback demo. Any new piece not working by the freeze is cut and the README says so.

## 13. Traceability

Test files are marked Planned because `tests/` was not in this branch when this spec was written. Update this table when they land.

| Requirement | Code | Tests | Docs |
| --- | --- | --- | --- |
| FR-1 | `agent/readers.py` | Planned: `tests/test_readers.py` | `agent/LARKHALL_DATA_AND_LOGIC.md` section 1 |
| FR-2 | `agent/close.py` | Planned: `tests/test_selftest.py` | `agent/LARKHALL_DATA_AND_LOGIC.md` section 5 |
| FR-3 | `agent/close.py` | Planned: `tests/test_selftest.py` | `agent/LARKHALL_DATA_AND_LOGIC.md` section 3 |
| FR-4 | `agent/close.py` | Planned: `tests/test_flags.py` | `agent/LARKHALL_DATA_AND_LOGIC.md` section 4 |
| FR-5 | `agent/app.py` (In progress: `agent/api.py`) | Planned: `tests/test_api.py` | `agent/README.md` |
| FR-6 | `agent/close.py`, `agent/app.py` | Planned: `tests/test_this_week.py` | `agent/README.md` |
| FR-7 | `agent/replies.py` | Planned: `tests/test_replies.py` | `docs/LEARNINGS.md` L-001 |
| FR-8 | `agent/close.py` (`q2` run) | Planned: `tests/test_selftest.py` | `agent/LARKHALL_DATA_AND_LOGIC.md` section 2 |
| FR-9 | `agent/close.py` | Planned: `tests/test_redteam.py` | `docs/THREAT_MODEL.md` |
| FR-10 | In progress: `agent/api.py` | Planned: `tests/test_api.py` | `PLAN.md` API contract |
| FR-11 | In progress: `agent/graph/` | Planned: `tests/test_graph.py` | `docs/adr/0002-three-layer-memory-and-caching.md` |
