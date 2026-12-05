# Connecting the Lovable app to the LedgerFlow API

For whoever owns the Lovable frontend ("LedgerFlow AI"). The backend is `agent/api.py` (FastAPI). Interactive docs
are at `<API>/docs`. The two files you need are in `integrations/lovable/`.

## 1. Three steps

1. **Add the two files** under `src/lib/` in the Lovable project:
   `integrations/lovable/ledgerflowApi.ts` (typed client, no dependencies) and
   `integrations/lovable/useLedgerflow.ts` (React hooks returning `{ data, loading, error, reload }`).
2. **Set the API address**: environment variable `VITE_LEDGERFLOW_API`, for example `http://127.0.0.1:8000`.
   No trailing path. If it is unset the client uses `http://127.0.0.1:8000`.
3. **Replace the sample data screen by screen** using the table below. The quickest way is the prompt in section 3.

Run key: use **`q3w`** everywhere (Sep to Nov 2026 plus the files that arrived this week). `q3` is the same quarter
as it stood on 30 November; `q2` is Jun to Aug 2026, already filed, used as a self-test.

## 2. Which endpoint feeds which widget

| Lovable screen / widget | Call | Fields |
|---|---|---|
| Client switcher ("Larkhall Coffee Roasters, Client workspace") | `getClients()` | `name`, `vat_number`, `status` |
| Sidebar: Clients | `getClients()` | `name`, `period_label`, `due`, `open_flags`, `high_flags`, `status`. Only Larkhall has data. |
| Top bar: period chip | `getSummary(run)` | `period.label`, `period.start`, `period.end`, `period.due` |
| Top bar: "Upload documents" | none | No backend endpoint yet. Leave disabled or labelled "coming soon". |
| KPI: Total transactions | `getSummary(run)` | `total_transactions` (bank lines in the period); caption can use `stripe.payouts` |
| KPI: Successfully matched | `getSummary(run)` | `matched`, `matched_pct` |
| KPI: Needs attention | `getSummary(run)` | `needs_attention` (undecided flags); sub-line `unmatched` unmatched, `discrepancies` discrepancies |
| KPI: Total net payouts | `getSummary(run)` | `stripe.net` (= `stripe.gross` + `stripe.refunds` - `stripe.fees`) |
| Chart: Reconciliation activity, Transaction volume | `getActivity(run)` | per week: `week_start`, `transactions`, `matched`, `unmatched` |
| Chart: Reconciliation activity, Payout value | `getActivity(run)` | per week: `week_start`, `payout_value` |
| Donut: Reconciliation status | `getStatus(run)` | `transactions[]` (`label`, `count`: Matched, Unmatched); `flags[]` (High, Medium, Low with `count`, `open`) |
| Workflows: Close, VAT return | `getReturn(run)` | `boxes.box1` to `box9`, `box_names`, `direction`, `due`, `notes`, `open_count` |
| Workflows: Close, box drill-down | `getBox(run, "box1" \| "box4" \| "box6" \| "box7")` | `groups[].entries[]` with `sources[]` |
| Workflows: Close, transactions table | `getTransactions(run)` | `date`, `description`, `amount`, `type`, `status`, `matched_to` |
| Workflows: Close, exceptions | `getFlags(run)` | `title`, `severity`, `why`, `rule`, `question`, `held`, `sources[]`, `replies[]`, `decision` |
| Evidence viewer (click a source) | `getSource(sourceRef)`, `rawUrl(file)` | `kind` plus `rows` (csv), `lines` (pdf, text), `body` (email); `rawUrl` for images and original PDFs |
| Workflows: Close, message to the client | `getMessage(run)` | `message` |
| Workflows: Chase | none | Not backed by the API. Keep as sample data, clearly labelled. |
| Workflows: Advise | none | Not backed by the API. Keep as sample data, clearly labelled. |
| Management: Unified Review Queue | `getQueue()` | `items[]` (a flag plus `client_name`, `status`), `open`, `total`, `clients_with_data` |
| Approve / Reject / Ask buttons | `decideFlag(run, id, "approve" \| "reject" \| "ask", note)` | returns the updated flag; `"reopen"` clears a decision |
| Audit trail | `getHistory(run)` | `title`, `choice`, `note`, `by`, `at` |
| Agent panel (optional) | `getAgentStatus()`, `runAgent(run)`, `getMemory("larkhall")`, `explainFlag(run, id)` | `mode`, `queue`, `facts[]`, `explanation.explanation` |
| Signed-in user (Fiona) | none | No auth. `decideFlag` records `by: "Fiona Keane"` by default. |

Queue items carry `run: "q3w"`, so decide them with `decideFlag(item.run, item.id, ...)`.

## 3. Prompt to paste into Lovable's chat

Paste the prompt, then paste the full contents of `ledgerflowApi.ts` and `useLedgerflow.ts` where marked.

```text
Connect this app to our real backend. Do not change the visual design.

1. Create src/lib/ledgerflowApi.ts with EXACTLY the code under "FILE 1" at the end of this message, and
   src/lib/useLedgerflow.ts with EXACTLY the code under "FILE 2". Do not rewrite, rename or "improve" them, and do
   not add react-query or any other dependency. The API address comes from VITE_LEDGERFLOW_API.

2. Add one shared constant RUN = "q3w" and use it for every call that takes a run.

3. Wire these screens to the hooks, replacing the sample data:
   - Client switcher and Clients page: useClients() (name, vat_number, period_label, due, open_flags, high_flags, status).
   - Period chip in the top bar: useSummary(RUN).data.period (label, start, end). Show the real label; do not
     hardcode "Q3 2026 Jul-Sep".
   - Overview KPI tiles from useSummary(RUN): Total transactions = total_transactions; Successfully matched =
     matched with matched_pct as the percentage; Needs attention = needs_attention with the sub-line
     "{unmatched} unmatched · {discrepancies} discrepancies"; Total net payouts = stripe.net formatted as GBP.
   - "Reconciliation activity" chart from useActivity(RUN): x axis week_start; the "Transaction volume" toggle plots
     matched and unmatched per week; the "Payout value" toggle plots payout_value in GBP.
   - "Reconciliation status" donut from useStatus(RUN).data.transactions (label, count).
   - Close workflow: useReturn(RUN) for the nine VAT boxes (boxes, box_names, direction, due), useTransactions(RUN)
     for the transactions table, useFlags(RUN) for the exceptions list, useMessage(RUN) for the client message.
   - Unified Review Queue: useQueue().data.items. Show client_name, severity, title, why, question and status.

4. Approve and Reject buttons (in the Close exceptions list and in the Unified Review Queue) must call
   decideFlag via useDecideFlag: decide(flag.id, "approve") and decide(flag.id, "reject"), with an optional note.
   For queue items use the item's own run. Disable the buttons while saving, show the error if it fails, and call
   reload() on the list afterwards. A flag whose decision is not null shows as decided with decision.choice,
   decision.by and decision.at, and offers "Reopen" (decide(flag.id, "reopen")).

5. Every wired screen needs a loading state (skeletons) and an error state that shows the hook's error text with a
   Retry button that calls reload(). Never fall back to sample numbers when a call fails.

6. Remove the "sample data" banner ONLY on screens that now show live data. Chase and Advise are not backed by the
   API: leave their sample data in place and keep it clearly labelled "Sample data". The "Upload documents" button
   has no backend yet: keep it visible but disabled with a "Coming soon" tooltip.

7. All money is GBP. Format with Intl.NumberFormat("en-GB", { style: "currency", currency: "GBP" }). Dates arrive
   as ISO strings.

FILE 1: src/lib/ledgerflowApi.ts
<paste the contents of integrations/lovable/ledgerflowApi.ts here>

FILE 2: src/lib/useLedgerflow.ts
<paste the contents of integrations/lovable/useLedgerflow.ts here>
```

## 4. Notes and limits

- **No authentication.** The API is demo-only and serves synthetic data. Do not put it in front of real client data.
  Anyone who can reach the URL can read everything and record decisions.
- **CORS is open by default** (`ALLOWED_ORIGINS=*`). To restrict it, set `ALLOWED_ORIGINS` to a comma-separated
  list of origins on the API.
- **https page, http API.** The Lovable preview is served over https. A browser lets an https page call an http API
  only when that API is on the viewer's own machine (`http://127.0.0.1:8000` or `http://localhost:8000`). So it works
  for whoever is running the API locally, and for nobody else. Some browsers (Safari, Brave) also block or prompt
  for this localhost case; Chrome is the one to demo in. For a shared demo the API needs a public https URL: the
  Railway deploy is prepared (`Dockerfile`, `railway.json`, `Procfile`) but has not been done yet. Once it exists,
  set `VITE_LEDGERFLOW_API` to it.
- **"Upload documents" has no endpoint yet.** The engine reads files from the repo folders.
- **Decisions are shared.** `decideFlag` writes to one decisions file on the server, used by every run and every
  viewer. Use `"reopen"` to undo a test click.
- **First call can be slow.** A run is built on first request (reading PDFs) and cached after that; `q3w` is warmed
  at startup. Show the loading state rather than a timeout.
- **Only Larkhall is real.** `getClients()` returns one client and `getQueue()` reports
  `clients_with_data: ["larkhall"]`. Any other client shown in the UI is sample data and should say so.
- **Start the API locally:** `python agent/api.py` (port 8000; set `PORT` to change it).
