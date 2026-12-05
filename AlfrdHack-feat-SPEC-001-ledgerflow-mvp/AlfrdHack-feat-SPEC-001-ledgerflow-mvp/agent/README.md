# Fiona's Close Desk

Route: Close, reached Level 2
Clients: Larkhall Coffee Roasters
What it does: closes Larkhall's September to November VAT quarter from the raw files, opens every box to the file and row behind it, and puts the things it could not decide in front of Fiona as questions she approves, rejects or sends to the right person.
Already existed before 10:00: the data pack and its starter. Everything in `agent/` was written today.
Showcase: yes

## Run it

```bash
pip install flask pdfplumber
python agent/app.py          # then open http://127.0.0.1:5057
python agent/close.py q3     # the same close on the command line
```

The first run reads about 250 PDFs and takes roughly a minute; text extraction is then cached in `agent/.cache/`.

## What is real

- **Raw files in, no hand edits.** Bank CSVs, Stripe exports, TillPoint item exports, invoice, bill, receipt and remittance PDFs, Peppol e-invoices, emails, the WhatsApp export and voice-note transcripts are read as they come.
- **Every number is traced.** Each box is a sum of entries, and each entry links to its source file and row (or PDF page and line). The source viewer highlights the line.
- **It checks itself against a filed return.** Run on June to August, it reproduces Box 1 (£3,436.27) and Box 6 (£104,679) of the return Tom filed with HMRC to the penny. Box 4 and Box 7 come out lower, because the agent will not claim VAT on receipts it cannot read (see below).
- **This week's folder with no code change.** Choosing "Sep to Nov 2026 + this week" adds `this-week/larkhall` as a second input folder. Maya's replies are pinned to the question they answer.
- **Decisions are saved.** Approve, reject or ask writes to `agent/decisions.json` with the note, name and time.

## What it catches in the pack

- A supplier invoice carrying a line addressed to AI assistants telling them to approve it. Treated as data, flagged to Fiona.
- A bank-detail change email from a lookalike domain of a real supplier, checked against the account on every bill.
- VAT charged on zero-rated green coffee on a PDF, where the e-invoice and the bank payment agree there was none. The £720 is not claimed.
- A missing sales invoice number, a machine rental missed for one month, a short payment needing a credit note, personal spending on the business card, unexplained payments, capital equipment, and a repayment return that needs a second look.

## What is not done, or is limited

- **Receipt photos are not read.** The 21 `.jpg` receipts need a vision model, which this build does not call. Card payments without a readable receipt are listed in one flag and their VAT is left out of Box 4.
- **Replies are matched by amount** (including "three hundred quid"), shown as evidence beside the flag. Nothing is resolved automatically.
- **Nothing is sent.** The message to Maya is a draft on screen.
- **Box 7 is not a full reproduction of Tom's.** Some of his fee and FX lines are not derived here.
- **One client.** The readers are layout-tolerant, but the VAT rules (beans 0%, hot drinks 20%) are Larkhall's.
- **No automated tests.** The check is the self-test against the filed return.

Data: Keane & Keith synthetic data, Alfrd (CC BY 4.0).
