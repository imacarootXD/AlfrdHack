# LedgerFlow AI

Route: Close, reached Level 2
Clients: Larkhall Coffee Roasters (side quests also read Jordan Lee, Hughes and the firm inbox)
What it does: closes Larkhall's September to November 2026 VAT quarter from the raw files, opens every figure to the file and row behind it, and puts what it could not decide in front of Fiona to approve, reject or send to the right person.
Already existed before 10:00: the Keane & Keith data pack and its starter (now described in `PACK_README.md`). Everything in `agent/`, `web/`, `tests/`, `integrations/` and `docs/` was written today, with AI coding tools.
Showcase: yes

## Links

- **Lovable prototype (product design, sample data):** https://lovable.dev/preview/0ZXK6YyWWw6eA6cuKlzxg85zkfOqz5xb
- **Working review desk (live data):** `web/`, run locally as below
- **Video script and plan:** `PLAN.md`

User: Fiona Keane, the accountant who signs the return. Buyer: the practice. The task comes up every quarter for every VAT client.

## Run it

```bash
pip install -r requirements.txt
python agent/api.py                                  # JSON API on http://127.0.0.1:8000
python -m http.server 5173 --directory web           # review desk on http://127.0.0.1:5173
python -m pytest tests -q                            # 92 tests (pip install -r requirements-dev.txt)
python agent/close.py q2                             # self-test against the filed Jun to Aug return
cd agent && python -m graph q3w                      # the LangGraph review pipeline on the command line
```

The first run reads about 250 PDFs and takes roughly a minute; text extraction is then cached in `agent/.cache/`.

## Where things are

| Folder | What |
| --- | --- |
| `agent/` | Close engine, JSON API, LangGraph pipeline, side quests, voice briefing |
| `web/` | Review desk (static, no build step; ECharts vendored) |
| `tests/` | 92 tests for `agent/` |
| `backend/` | Person 2's Stripe-to-bank reconciliation and upload service, also served from the main API under `/api/reconcile` |
| `integrations/lovable/` | Client code and a paste-ready prompt to connect the Lovable prototype |
| `docs/` | Spec, plan, ADRs, threat model, test strategy, learnings |
| `clients/`, `this-week/`, `worked-examples/`, `firm/`, `reference/`, `schema/`, `starter/` | The synthetic data pack, read-only |

## What is real

- **Raw files in, no hand edits.** Bank CSVs, Stripe exports, till exports, invoice, bill, receipt and remittance PDFs, Peppol e-invoices, emails, the WhatsApp export and voice-note transcripts are read as they come.
- **Every number is traced.** Each VAT box is a sum of entries; each entry links to its source file and row, or PDF page and line. The source viewer highlights the line.
- **It checks itself against a filed return.** Run on June to August, it reproduces Box 1 (£3,436.27) and Box 6 (£104,679) of the return Tom filed, to the penny. Box 4 is £249.27 lower and Box 7 £2,945.83 lower, for four identified reasons listed under limits.
- **This week's folder with no code change.** The run "Sep to Nov 2026 + this week" adds `this-week/larkhall` as a second input folder. Maya's replies are pinned to the question they answer; nothing is resolved automatically.
- **A person decides.** Approve, reject or ask is saved with the note, name and time, and kept in an append-only history.
- **Agent pipeline (LangGraph).** Ingest, reconcile, recall, explain, prioritise, then an interrupt that waits for a person. Three layers of memory: checkpointed run state, a log of past decisions, and facts learned from them, shown as suggestions only. Model calls are cached by content hash.

## What it catches in the pack

- A supplier invoice carrying a line addressed to AI assistants. Treated as data and flagged to Fiona.
- A bank-detail change email from a lookalike domain, checked against the account on every bill from that supplier.
- VAT charged on zero-rated green coffee on a PDF where the e-invoice and the bank payment show none. The £720 is not claimed.
- Hot drinks at the market stall are standard-rated; the client's own spreadsheet had the stall at 0%.
- A missing invoice number, a missed machine rental, a short payment, personal spending on the business card, unexplained payments, capital equipment, and a repayment return that needs a second look.

## Side quests (screen "Side quests", endpoints under `/api/sidequests`)

All four are computed from the files with no model, and every row cites its file.

- **Phish-proof:** 337 emails scanned, two held: an "HMRC refund" email in the firm inbox and the supplier bank-detail change.
- **Injection-proof:** the Brewline invoice flag in the review queue.
- **Lie detector:** Jordan's assistant says the £3,000 is client income; Jordan says it is his own savings. Both claims are quoted and tested against the bank feed and invoice list. The amount stays in suspense for Fiona.
- **Deal or no deal:** a month-by-month cash model of the Steamline offer, with the peak funding need, the assumptions (roast loss is not in the pack) and what would change the answer.
- **Never seen it before:** a bank file from Sam Hughes in a layout that client has never sent, read by a general layout-sniffing reader that checks its own running balance. The lines are staged, not posted.

## Voice (ElevenLabs side challenge)

"The Morning Close" on the dashboard reads Fiona a one-minute briefing built from the live run: the return position, the top open questions and who each is waiting on. Each line links to its question. With `ELEVENLABS_API_KEY` set, the API fetches the audio from ElevenLabs and caches it; without it the browser's built-in speech is used and the player says so. See `docs/VOICE.md`. No live ElevenLabs call was made while building it.

Charts use Apache ECharts 6.1.0, vendored in `web/vendor/` (Apache-2.0).

## What is not done, mocked or limited

- **Model use is optional.** With `GEMINI_API_KEY` or `OPENAI_API_KEY` in a git-ignored `.env`, the agent asks the model to explain a flag; output is schema-checked, any number not in the flag is rejected, and it falls back to the rule-based text. Without a key everything runs rule-based.
- **Not deployed.** The Dockerfile, `railway.json` and `web/vercel.json` are written; nothing was built or deployed. It runs on localhost.
- **Receipt photos are not read.** The 21 `.jpg` receipts need a vision model. Card payments without a readable receipt sit in one flag and their VAT is left out of Box 4.
- **Box 7 is understated** on the self-test by market pitch fees (£585.00) and bank wire fees (£21.00) that the engine does not book, a printer bought on a personal card (£208.33) and the photo receipts (£2,131.50).
- **Cash for Saturday 28 November is not in the files,** so the September to November return is provisional; a flag says so.
- **Lovable prototype:** https://lovable.dev/preview/0ZXK6YyWWw6eA6cuKlzxg85zkfOqz5xb shows the intended product design on sample data. It was not connected to the API during the event; `integrations/lovable/` and `docs/LOVABLE_INTEGRATION.md` hold the client code and prompt to connect it. The working demo is `web/`.
- **No authentication.** Demo only, on synthetic data. Write endpoints are open.
- **Nothing is sent.** Messages to clients are drafts on screen.
- **One client's VAT rules.** The readers tolerate layout changes, but the rules (beans 0%, hot drinks 20%) are Larkhall's.
- **Not measured:** test coverage, accessibility, browsers other than Chrome.

Data: Keane & Keith synthetic data, Alfrd (CC BY 4.0).

## Stripe-to-bank reconciliation service (Person 2)

`backend/` holds Person 2's reconciliation and upload engine with its own dashboard and 10 tests (`python -m unittest backend.tests.test_engine backend.tests.test_ledgerflow_integration`). It reads the data pack at the repository root. The main API serves the engine under `/api/reconcile`. `backend/app/ledgerflow*` is an earlier copy of `agent/` and `web/` that his service mounts; the current code is in `agent/` and `web/`.
