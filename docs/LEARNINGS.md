# Learnings

Things that surprised us, in a fixed format so they can be searched. Newest last. Add an entry with `/learn`.

---

## L-001: Matching replies by amount linked the wrong flag

- **Date:** 2026-12-05
- **Context:** client replies (email, WhatsApp, voice-note transcripts) are attached to the flag they answer by looking for amounts mentioned in the reply (`agent/replies.py`).
- **What happened:** a 126.00 supplier receipt was linked to the personal-spend flag, whose total was 3 x 42.00 = 126.00.
- **Root cause:** the matcher compared reply amounts with a flag's total as well as its individual items. A sum of several small items can equal an unrelated single amount.
- **Lesson:** match on the amounts a person would actually quote, the itemised ones. Derived totals are coincidence-prone keys.
- **Action taken:** matching now uses itemised amounts only. Replies remain evidence beside a flag and never resolve it.
- **Tags:** reply-matching, false-positive, FR-7

---

## L-002: The last Saturday of a quarter settles in the next quarter's bank file

- **Date:** 2026-12-05
- **Context:** the self-test runs the engine on the filed Jun to Aug 2026 quarter and compares the result with the filed return.
- **What happened:** the self-test did not match the filed figures until the engine was allowed to look in the following period's folder.
- **Root cause:** market card takings settle on the next working day. Because of a bank holiday, the settlement for the quarter's last Saturday fell in the next quarter's bank file, which was not among the inputs.
- **Lesson:** a period's sales and the bank lines that prove them do not share a boundary. Settlement lag and bank holidays push evidence into the next file.
- **Action taken:** the self-test run takes a look-ahead folder (`worked-examples/larkhall` plus `clients/larkhall`) while still filtering sales by date within the quarter.
- **Tags:** period-boundary, settlement, bank-holiday, self-test, FR-8

---

## L-003: PDF text extraction dominated the run time

- **Date:** 2026-12-05
- **Context:** each run reads about 250 PDFs (invoices, bills, receipts, remittances, card statements) with pdfplumber.
- **What happened:** a run took about a minute, almost all of it in text extraction, which made iteration and the demo slow.
- **Root cause:** every PDF was re-extracted on every run, although the files do not change between runs.
- **Lesson:** cache the expensive, pure step, and key the cache on something that changes when the file does, so a stale result cannot be served.
- **Action taken:** extracted text is cached on disk in `agent/.cache/`, keyed by path, file size and modified time (`pdf_lines` in `agent/readers.py`). A changed or new file is always re-read.
- **Tags:** performance, cache, pdf

---

## L-004: A combined remittance used a different table layout

- **Date:** 2026-12-05
- **Context:** customer remittance advices are parsed to find which invoices a bank credit covers.
- **What happened:** a remittance covering several invoices was not parsed by the row pattern that worked for single-invoice remittances.
- **Root cause:** the combined remittance lays out its table differently from the single-invoice ones. The pattern assumed one layout.
- **Lesson:** documents of the same type from the same sender still vary. A reader should match on what a row must contain, not on column positions, and should be tested against every variant in the pack.
- **Action taken:** the row pattern was made layout-tolerant.
- **Tags:** pdf-parsing, remittance, layout, FR-1
