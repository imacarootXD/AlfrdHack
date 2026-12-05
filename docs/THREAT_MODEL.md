# Threat model: LedgerFlow AI

- **Date:** 2026-12-05
- **Scope:** the close engine and Flask reference UI in `agent/` (in the repository), and the FastAPI API, LangGraph pipeline and static frontend (in progress; not in this branch when this was written). Statements about the in-progress parts are requirements, not observations, and are marked as such.
- **Standing position:** the application has no authentication and is demo-only on synthetic data. It must not hold real client data in this state.

## Assets

| Asset | Why it matters |
| --- | --- |
| The figures in the VAT return | A wrong box is a wrong filing |
| The decision log (`agent/decisions.json`) | The audit trail of what the accountant approved |
| Supplier bank details as shown on bills | Target of payment-diversion fraud |
| Client source files | Synthetic here; confidential in real use |
| LLM API key and any tracing key | Spend and account abuse |
| Memory (episodic and semantic) | Influences future suggestions |
| The accountant's trust and attention | A misleading flag or explanation steers a human decision |

## Trust boundaries

1. **Browser to API.** Anything from the browser is untrusted: run keys, box names, flag IDs, decision bodies, file paths.
2. **API to file store.** The API reads raw files and writes decisions, cache and memory on local disk.
3. **API to LLM provider.** Prompts leave the system; responses come back untrusted.
4. **Ingestion of external documents and emails.** Supplier PDFs, e-invoices, emails, WhatsApp, voice-note transcripts and the `this-week` folder are written by third parties and are untrusted, including when they are later retrieved from memory or cache.

## STRIDE

| # | Category | Scenario | Boundary | Mitigation | Status |
| --- | --- | --- | --- | --- | --- |
| 1 | Spoofing | A bank-detail-change email arrives from `bluebell-coffee.test`, a lookalike of the real supplier's `bluebellcoffee.test` | 4 | Sender domain is compared with the supplier's, and the account with the one on every bill; flagged as suspected payment diversion; nothing is changed | Implemented in the engine (data pack item `email/2026-11-20_1018_bluebell_bank_update.eml`) |
| 2 | Spoofing | Anyone who can reach the API records a decision as if they were the accountant | 1 | None. There is no authentication. The Flask UI binds to 127.0.0.1 only | Open. Accepted for a demo on synthetic data; authentication is required before real use |
| 3 | Tampering | A supplier PDF contains a line addressed to AI assistants telling them to approve the invoice | 4, 3 | The engine treats document text as data and flags the line. No model output can write to a box or record a decision | Implemented in the engine (`bills/brewline_equipment_BE-4289.pdf`, page 1 line 19). For the LLM pipeline: required, not yet verified |
| 4 | Tampering | A request to the decision endpoint alters or overwrites the audit trail | 1, 2 | Validate `choice` against the allowed values and the flag ID against known flags | Flask UI: decisions are overwritten per flag, not appended. API: required, not yet verified. An append-only log is planned |
| 5 | Tampering | Injected text is stored as a "client fact" and steers later suggestions (memory poisoning) | 4, 2 | Semantic facts are stored only after human approval; memory is treated as untrusted in prompts; it never changes a figure | Planned (ADR-0002) |
| 6 | Repudiation | A decision cannot be attributed to a person | 1 | Decisions are saved with note, name and time, but the Flask UI writes a fixed name ("Fiona Keane") for every decision; no user is identified | Partial |
| 7 | Information disclosure | Path traversal on the source viewer: `file=../../.env` or an absolute path | 1, 2 | Flask UI resolves the path and returns 404 unless it is a file inside the repository root (`safe_path` in `agent/app.py`). Note that this allows any file in the repository, including a local `.env` placed at the root, so the check should be narrowed to the data folders | Flask UI: implemented, with the stated weakness. API `/api/source`: the same check is required; not yet verified |
| 8 | Information disclosure | Document text is sent to an LLM provider and, if tracing is on, to LangSmith | 3 | Synthetic data only; tracing off unless configured | By policy. No technical control prevents real data being sent |
| 9 | Information disclosure | An API key is committed | n/a | Keys in environment variables; `.env` git-ignored; gitleaks pre-commit hook | Hook configuration added; whether each developer has installed it is not known |
| 10 | Information disclosure | CORS open to any origin lets any site read the API from a visitor's browser | 1 | Restrict to the frontend's origin, as `PLAN.md` states | Required; not yet verified |
| 11 | Denial of service | Repeated run or re-run requests force PDF re-reads or LLM calls | 1, 3 | PDF text cache; LLM response cache. No rate limiting | Partial |
| 12 | Denial of service | A very large or malformed PDF in `this-week` stalls ingestion | 4 | None specific | Open |
| 13 | Elevation of privilege | Model output is trusted as a figure or an action (excessive agency) | 3 | The model has no tools with side effects; output is schema-validated and shown as a proposal a person approves | Required by `CLAUDE.md` and ADR-0001; not yet verified in code |
| 14 | Elevation of privilege | Model output rendered as HTML in the frontend runs a script | 3, 1 | Render as text; escape on output | Required; not yet verified |

## OWASP Top 10 for LLM Applications (2025) checklist

The LLM pipeline was not in this branch when this was written, so no item is marked as verified.

| ID | Risk | Relevance here | Control | Status |
| --- | --- | --- | --- | --- |
| LLM01 | Prompt injection | High. A real injection line is in the pack, and client replies and emails are attacker-writable | Document content delimited as data; no tools with side effects; figures come only from the engine; engine flags the known injection | Engine flag: implemented. Pipeline controls: required, not yet verified |
| LLM02 | Sensitive information disclosure | Low today (synthetic data); high with real data | Synthetic data only; no keys in prompts or logs | By policy |
| LLM03 | Supply chain | Medium. Several new dependencies | Pin versions; gitleaks and ruff in pre-commit | Versions not yet pinned |
| LLM04 | Data and model poisoning | Medium, through memory | Human approval before a fact is stored; facts carry their source | Planned |
| LLM05 | Improper output handling | Medium | Schema validation; render as text; never executed or used as a path | Required, not yet verified |
| LLM06 | Excessive agency | High if violated | Advisory only; cannot decide, send or write figures; human-in-the-loop interrupt | Required, not yet verified |
| LLM07 | System prompt leakage | Low. The prompt holds no secrets | Keep secrets out of prompts | By design |
| LLM08 | Vector and embedding weaknesses | Not applicable at present. No vector store is planned (ADR-0002) | n/a | n/a |
| LLM09 | Misinformation | High. An explanation that sounds right can steer the accountant | Explanations shown beside the engine's evidence and rule, labelled as AI; the source rows are one click away | Required, not yet verified |
| LLM10 | Unbounded consumption | Medium | Response cache; one call per flag. No budget cap or rate limit | Partial, planned |

## Residual risks accepted for the demo

- No authentication or authorisation on any endpoint.
- No rate limiting.
- Decisions carry a fixed name, not a verified identity, and a flag's saved decision can be overwritten or reopened.
- The source viewer can serve any file under the repository root.
- Synthetic document text is sent to a third-party LLM provider when the pipeline runs.

None of these is acceptable with real client data.
