# agent/

The close engine and everything served from the API. The project README at the repository root is the one to read; this file only maps the folder.

| File | What |
| --- | --- |
| `readers.py` | Layout-tolerant readers for bank, Stripe, till, PDF, e-invoice and rate files; every value keeps its source |
| `close.py` | The VAT close: entries, boxes and flags. `python agent/close.py q2` is the self-test against the filed return |
| `replies.py` | Pins this week's client replies to the questions they answer |
| `api.py` | FastAPI JSON API (`python agent/api.py`, port 8000) |
| `dashboard.py` | Read models for dashboards |
| `graph/` | LangGraph review pipeline, three-layer memory, LLM cache, optional tracing |
| `sidequests/` | Phish-proof, Deal or no deal, Lie detector, Never seen it before |
| `voice.py` | The Morning Close spoken briefing (ElevenLabs when a key is set) |
| `reconcile.py` | Serves Person 2's engine from `backend/app/engine.py` |
| `app.py`, `templates/`, `static/` | The first Flask review screen, kept as a fallback (`python agent/app.py`, port 5057) |
| `LARKHALL_DATA_AND_LOGIC.md` | Data map, reconciliation logic and verified figures |
