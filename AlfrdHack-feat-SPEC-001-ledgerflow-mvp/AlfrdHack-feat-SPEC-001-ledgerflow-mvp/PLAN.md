# LedgerFlow AI: team plan for the day

Track: Alfrd x Cognition, Close route, client Larkhall Coffee Roasters. Submit in BuilderBase by **15:00 London time**.

Times below count back from the deadline, because the plan was written mid-day. If you have less than three hours left, skip Phase 2B and go straight from Phase 1 to Phase 3 using the existing screen.

## Where we are

Branch `larkhall-close-engine` in the team repo already has a working engine in `agent/`:

- Reads the raw files (bank, Stripe, TillPoint, invoice/bill/receipt PDFs, e-invoices, emails, WhatsApp, voice-note transcripts).
- Produces the Sep to Nov 2026 VAT return with every line traced to file and row.
- Raises 15 questions for a person (prompt injection, phishing, wrong VAT, missing invoice and others).
- Takes `this-week/larkhall` as an extra input folder with no code change.
- Has a basic review screen (Flask) with approve / reject saved to `agent/decisions.json`.
- Self-test: reproduces Box 1 and Box 6 of the return Tom filed for Jun to Aug.

Gaps: no JSON API, no LLM anywhere, 21 receipt photos unread, no automated tests, one client only.

So the plan is not "build four parts and join them". It is: **one engine exists; each person makes one part of it better, and nobody is blocked.**

## The one rule

The Flask screen works today and is the fallback demo. Nothing merges into the demo branch unless `python agent/close.py q2` still prints Box 1 = 3436.27. If a new piece is not working by the freeze, it is cut and the README says so.

## Phase 0: sync (15 minutes, everyone)

1. Everyone clones the repo, checks out `larkhall-close-engine`, runs `pip install flask pdfplumber` and `python agent/app.py`, and opens http://127.0.0.1:5057.
2. Read `agent/LARKHALL_DATA_AND_LOGIC.md` (10 minutes). It is the shared picture of the data.
3. Agree the API contract below out loud. Person 2 owns it; changes go through Person 2.
4. Each person creates their own branch from `larkhall-close-engine`: `p2-api`, `p3-ai`, `p4-frontend`, `p1-accounting`.
5. Agree who records the video and who submits (suggest Person 4 records, Person 1 narrates and submits).

## API contract (Person 2 builds, Person 4 and 3 consume)

All JSON. `run` is `q3` (files at 30 Nov), `q3w` (plus this week) or `q2` (self-test).

| Endpoint | Returns |
| --- | --- |
| `GET /api/runs` | List of runs with label and hint |
| `GET /api/run/{run}/return` | `{boxes: {box1..box9}, direction, due, notes[], selftest[]}` |
| `GET /api/run/{run}/box/{box}` | `{total, groups: [{group, amount, count, entries[]}]}` |
| `GET /api/run/{run}/transactions` | Bank lines in the team's agreed shape (below) |
| `GET /api/run/{run}/flags` | Flags with decision status and replies |
| `POST /api/run/{run}/flags/{id}/decision` | Body `{choice: approve|reject|ask, note}`; saves and returns the flag |
| `GET /api/source?file=&row=&page=&line=` | The source file's rows or lines with the hit marked |

Transaction shape (the one from the Notion plan, with real fields):

```json
{
  "transaction_id": "lar-bank-202609-0016",
  "date": "2026-09-04",
  "type": "stripe_payout",
  "description": "STRIPE PAYMENTS UK LTD",
  "amount": 1765.80,
  "currency": "GBP",
  "source_file": "clients/larkhall/bank/2026-09.csv",
  "source_row": 16,
  "status": "matched",
  "matched_to": "Stripe payout po_1TmLk20260904a"
}
```

Flag shape:

```json
{
  "id": "a1b2c3d4e5",
  "severity": "high",
  "title": "BCI-5512: PDF and e-invoice disagree",
  "why": "...",
  "rule": "...",
  "ask": "Maya",
  "question": "...",
  "held": "£720.00 of VAT on the PDF not claimed in Box 4",
  "sources": [{"file": "...", "row": 11}],
  "replies": [],
  "decision": null
}
```

Money is sent as numbers with two decimals; the engine keeps Decimal internally. CORS open for the frontend's origin.

## Phase 1: first hour after sync

**Person 1 (Viraj), accounting truth**
1. Open the 16 October Stripe payout rows (`stripe/payout_reconciliation_2026-10.csv` rows 76 to 114) and explain the £70 refund and the higher fee. Add the answer to the notes.
2. Reconcile Maya's input VAT estimate (£3,498.40, spreadsheet VAT tab) to the engine's £3,206.20, line by line. Any difference that is the engine's fault goes to Person 2 as a bug.
3. Find someone from Alfrd or an accountant in the room. Show them the screen for five minutes and write down what they say. This is worth marks ("Would someone pay for it?") only if it changes something we build.

**Person 2, backend**
1. Add `agent/api.py` (FastAPI) that imports `close_quarter` and `attach_replies` and serves the endpoints above. Do not rewrite the engine in Pandas; wrap it.
2. First endpoint to ship: `/flags` and `/return`, so Person 4 can start. Post the URL in the team chat the moment it answers.
3. Add `tests/test_selftest.py`: asserts Q2 Box 1 = 3436.27 and Box 6 = 104679, and that all 13 Q3 Stripe payouts match the bank.

**Person 3, AI**
1. Get an API key working with a vision-capable model. Keep the key in an environment variable, never in the repo.
2. Write `agent/vision.py`: one function that takes a receipt photo and returns `{merchant, date, net, vat, total, confidence}` plus the raw model text. Test it on three photos in `clients/larkhall/receipts/`.
3. Do not wire it into the return yet.

**Person 4, frontend**
1. In Lovable, build four screens against clearly labelled placeholder data that matches the contract: return (five boxes), review queue, box drill-down, source viewer.
2. Copy the questions and wording from the Flask screen; it is already what Fiona needs to read.
3. As soon as Person 2's URL is up, switch the review queue to live data first.

## Phase 2A: second hour

**Person 1**
1. Check five flags by opening the source files yourself. Confirm each is real. Report any false positive to Person 2.
2. Start the README (format in `agent/README.md`): what was built today, what was reused, what is mocked.

**Person 2**
1. Finish the remaining endpoints, including the decision POST.
2. Fix bugs Person 1 reports. Re-run the tests after each.

**Person 3**
1. Wire vision into the engine as a *proposal*, not a fact: a photo receipt the model reads becomes a flag "Photo receipt read as £x net, £y VAT. Confirm?" with the photo as evidence. VAT is claimed only after Fiona approves. This keeps the "never invents a figure" rule.
2. Low confidence or a total that does not match any card line means no proposal, just the existing "unread receipt" flag.

**Person 4**
1. Wire the return, box drill-down and source viewer to live data.
2. Make approve / reject call the POST and show the saved state after a page reload.

## Phase 2B: only if more than three hours remain

Pick **one**, not all:

- **Unfamiliar layout (Person 3 + 2):** when a reader fails its own checks, send the document text to the model for field extraction and show the result as a proposal with the source lines. Aimed at the "never seen it before" side quest.
- **Second client for Level 3 (Person 2 + 1):** Marram & Moth has a worked example too. Only attempt if Person 1 has finished Phase 1 and 2A early. A shared queue across two clients ranked by deadline and risk is Level 3.
- **Voice (Person 3):** ElevenLabs reads Fiona the three highest-risk questions. Counts for the ElevenLabs side challenge only if it does useful work on screen.

## Phase 3: integrate (starts 90 minutes before the deadline at the latest)

1. Person 2 merges `p2-api`, then `p3-ai`, into `larkhall-close-engine`. Run the tests after each merge.
2. Person 4 points the frontend at the merged backend and clicks through the full journey once.
3. Person 1 runs the journey as Fiona, start to finish, without help. Anything confusing gets fixed or cut.
4. Decide the demo surface: Lovable frontend if the full journey works end to end, otherwise the Flask screen. Decide once; do not switch again.

## Phase 4: freeze (60 minutes before the deadline)

No new features. Only fixes to things that will be on screen.

1. Person 1 finishes the README. Label anything mocked.
2. Person 2 makes the repo public and checks a fresh clone runs.
3. Person 3 removes any key from code and history, and documents the environment variable.
4. Person 4 rehearses the click path twice.

## Phase 5: record (45 minutes before the deadline)

Two minutes maximum; judges stop at 2:00. A person narrates; AI narration is not allowed.

| Seconds | On screen | Say |
| --- | --- | --- |
| 0 to 15 | The return for Larkhall | Fiona has 60 clients; this closes one quarter from the raw files and leaves her only the decisions |
| 15 to 40 | Click Box 1, open a market line, land on the highlighted till rows | Every number opens to the file and row. Hot drinks are 20%, beans 0%; Maya's own spreadsheet had the stall at 0% |
| 40 to 65 | Review queue: the Brewline injection, the Bluebell bank-change email | It treats document text as data, and it checks the sender against every bill on file |
| 65 to 85 | BCI-5512: PDF vs e-invoice vs bank | The right UK rule: green coffee is zero-rated, so the £720 is not claimed |
| 85 to 100 | Switch to "this week"; Maya's voice note appears on the £300 flag; approve it | New files, no code change, and the decision is saved |
| 100 to 120 | Self-test screen | It reproduces the return Tom filed last quarter. What an accountant told us, and what is next |

## Phase 6: submit (15 minutes before the deadline)

1. One person submits in BuilderBase: video link, public repo link, README.
2. A second person opens both links in a private window to confirm they work.
3. A link submitted by 15:00 counts even if the video is still processing.

## What each person owns at the end

| Person | Owns | Done when |
| --- | --- | --- |
| 1 | Accounting correctness, README, narration, accountant feedback | Five flags hand-checked, two open questions answered, README complete |
| 2 | API, tests, merges, public repo | Endpoints live, tests green, fresh clone runs |
| 3 | Vision proposals for photo receipts, key hygiene | At least some photo receipts proposed with evidence, none claimed without approval |
| 4 | Frontend, demo click path, recording | Full journey works against live data, or the fallback is chosen |

## Risks

- **Frontend cannot reach a laptop backend.** Lovable runs in the cloud; a backend on localhost is not reachable from it. Either run the Lovable app locally, or expose the API with a tunnel. Settle this in Phase 0, not Phase 3.
- **Rebuilding what exists.** The engine is checked against a filed return. Wrap it; do not rewrite it.
- **LLM invents a number.** Every model output is a proposal with its source, approved by a person.
- **Team size.** The site handbook says at least three, and that teams above four can be at a scoring disadvantage. Four is fine.
