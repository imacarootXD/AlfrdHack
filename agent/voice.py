"""The Morning Close: a short spoken briefing built from a run (/api/voice/...).

The script is assembled deterministically from the close engine's output: no model writes it and
no figure is invented. Audio comes from ElevenLabs text-to-speech when ELEVENLABS_API_KEY is set;
without a key the routes answer 503 and the browser reads the same transcript itself.

Document text is data. The briefing never reads out a flag's `why` (which can quote a document),
and any quoted span that survives in a title is capped at MAX_QUOTED_WORDS.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

log = logging.getLogger("ledgerflow.voice")
router = APIRouter(prefix="/api/voice", tags=["voice"])

TITLE = "The Morning Close"
CLIENT_SPOKEN_FALLBACK = "the client"
DEFAULT_VOICE_ID = "JBFqnCBsd6RMkjVDRZzb"  # ElevenLabs public voice "George" (British); not checked live
DEFAULT_MODEL = "eleven_turbo_v2_5"  # not checked live; override with ELEVENLABS_MODEL
PROVIDER_URL = "https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
OUTPUT_FORMAT = "mp3_44100_128"
VOICE_SETTINGS = {"stability": 0.4, "similarity_boost": 0.8, "style": 0.35}
PROVIDER_TIMEOUT_SECONDS = 30.0
MAX_CHARS = 1500
MAX_MONEY_FIGURES = 6
MAX_QUOTED_WORDS = 12
TOP_FLAGS = 3
SUSPICIOUS_KINDS = ("injection", "phish")
SEVERITY_RANK = {"high": 0, "medium": 1, "low": 2}
ORDINALS = ("First", "Second", "Third")
NO_KEY_DETAIL = "ElevenLabs key not set; the browser's own speech is used instead"
SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December")
MONTH_ABBREVIATIONS = {m[:3]: m for m in MONTHS if len(m) > 3}
MONEY = re.compile(r"£\d[\d,]*(?:\.\d+)?")
FILE_NAME = re.compile(r"\S+\.(?:pdf|csv|xml|eml|json|md|txt|jpg|jpeg|png)\b", re.IGNORECASE)
PATH = re.compile(r"\S+/\S+")
ISO_DAY = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
ISO_MONTH = re.compile(r"\b(\d{4})-(\d{2})\b")
QUOTED = re.compile(r"(['\"])(.+?)\1(?!\w)")
DOCUMENT_REF = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2,}-\d+(?![A-Za-z0-9])")


def _api() -> Any:
    """The api module that owns the run cache (it is `__main__` under `python api.py`)."""
    main = sys.modules.get("__main__")
    if main is not None and hasattr(main, "get_run") and hasattr(main, "RUNS"):
        return main
    import api  # noqa: PLC0415 - lazy: api imports this module

    return api


# ---------- spoken text ----------

def _spoken_day(match: re.Match) -> str:
    try:
        day = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return match.group(0)
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}"


def _spoken_month(match: re.Match) -> str:
    month = int(match.group(2))
    return MONTHS[month - 1] if 1 <= month <= 12 else match.group(0)


def _cap_quote(match: re.Match) -> str:
    words = match.group(2).split()
    if len(words) <= MAX_QUOTED_WORDS:
        return match.group(0)
    return f"{match.group(1)}{' '.join(words[:MAX_QUOTED_WORDS])}{match.group(1)}"


def speakable(text: str) -> str:
    """Engine text made fit to read aloud: no paths or file names, dates in words, short quotes."""
    out = PATH.sub("", text or "")
    out = FILE_NAME.sub("", out)
    out = ISO_DAY.sub(_spoken_day, out)
    out = ISO_MONTH.sub(_spoken_month, out)
    out = re.sub(r"\b(" + "|".join(MONTH_ABBREVIATIONS) + r")\b", lambda m: MONTH_ABBREVIATIONS[m.group(1)], out)
    out = QUOTED.sub(_cap_quote, out)
    out = out.replace("payment(s)", "payments").replace(" + ", ", plus ")
    out = re.sub(r"\s+", " ", out).strip(" :;,-")
    return out


def _sentence(text: str) -> str:
    text = text.strip()
    if not text:
        return ""
    return text if text[-1] in ".?!" else text + "."


def _waiting_on(flag: dict) -> str:
    who = (flag.get("ask") or "").strip()
    if not who:
        return ""
    return "That one is waiting on you." if who == "Fiona" else f"That one is waiting on {who}."


def _source_list(flag: dict) -> list[dict]:
    return [dict(s) for s in flag.get("sources") or []]


class _MoneyBudget:
    """Keeps the whole script to MAX_MONEY_FIGURES spoken amounts."""

    def __init__(self, limit: int) -> None:
        self.left = limit

    def take(self, text: str) -> bool:
        needed = len(MONEY.findall(text))
        if needed > self.left:
            return False
        self.left -= needed
        return True


# ---------- segments ----------

def _client_name() -> str:
    try:
        from dashboard import CLIENT_NAME  # noqa: PLC0415 - optional sibling module
    except Exception:  # noqa: BLE001 - the briefing still works without the dashboard module
        return CLIENT_SPOKEN_FALLBACK
    return re.sub(r"\s+Ltd\.?$", "", CLIENT_NAME)


def _with_article(direction: str) -> str:
    return f"a {direction}" if direction.startswith(("repayment", "payment")) else direction


def _opening(api: Any, run_key: str, result: Any, budget: _MoneyBudget) -> dict:
    spec = api.RUNS[run_key]
    boxes = result.boxes()
    lines = [line for line in result.bank if result.in_period(line["date"])]
    matched = sum(1 for line in lines if line["matched"])
    net = f"£{boxes['box5']:,.2f}"
    budget.take(net)
    due = api.obligation(spec["period"]).get("due")
    parts = [
        f"Good morning, Fiona. This is {TITLE} for {_client_name()}, {speakable(result.label)}.",
        f"{matched} of {len(lines)} bank lines are matched.",
        f"Net VAT stands at {net}, {_with_article(speakable(str(boxes['box5_direction'])))}.",
    ]
    if due:
        parts.append(f"The return is due on {speakable(due)}.")
    sources = [{"file": "firm/hmrc-api/vat-obligations-larkhall.json"}] if due else []
    return {"id": "opening", "text": " ".join(parts), "flag_id": None, "sources": sources}


def _flag_segment(flag: dict, ordinal: str, budget: _MoneyBudget) -> dict:
    title = speakable(flag.get("title", ""))
    if not budget.take(title):
        title = speakable(MONEY.sub("an amount shown on screen", flag.get("title", "")))
    parts = [f"{ordinal}: {_sentence(title)}"]
    held = speakable(flag.get("held", ""))
    if held and budget.take(held):
        parts.append(_sentence(held))
    parts.append(_waiting_on(flag))
    return {"id": f"flag-{flag['id']}", "text": " ".join(p for p in parts if p), "flag_id": flag["id"],
            "sources": _source_list(flag)}


def _injection_text(flag: dict) -> str:
    """Never the instruction itself: only that one was found, and on which document."""
    files = " ".join(str(s.get("file", "")) for s in flag.get("sources") or [])
    ref = DOCUMENT_REF.search(files) or DOCUMENT_REF.search(flag.get("title", ""))
    which = f"bill {ref.group(0)}" if ref else "one of the bills"
    return (f"A curiosity: {which} contains a note addressed to software rather than to a person. "
            "It was politely ignored and reported to you.")


def _suspicious_segment(flag: dict, budget: _MoneyBudget) -> dict:
    if flag["kind"] == "injection":
        text = _injection_text(flag)
    else:
        title = speakable(MONEY.sub("", flag.get("title", "")))
        held = speakable(flag.get("held", ""))
        parts = [f"And a warning: {_sentence(title)}"]
        if held and budget.take(held):
            parts.append(_sentence(held))
        parts.append(_waiting_on(flag))
        text = " ".join(p for p in parts if p)
    return {"id": f"alert-{flag['id']}", "text": text, "flag_id": flag["id"], "sources": _source_list(flag)}


def _closing(open_count: int) -> dict:
    if open_count == 0:
        left = "There are no decisions left for you."
    elif open_count == 1:
        left = "That leaves one decision with you."
    else:
        left = f"That leaves {open_count} decisions with you."
    text = f"{left} Nothing has been sent, paid or filed."
    return {"id": "closing", "text": text, "flag_id": None, "sources": []}


def _fit(segments: list[dict]) -> list[dict]:
    """Drop the last middle segment until the script is inside the character cap."""
    kept = list(segments)
    while len(kept) > 2 and len(" ".join(s["text"] for s in kept)) > MAX_CHARS:
        kept = kept[:-2] + kept[-1:]
    return kept


def build_briefing(run_key: str) -> dict:
    api = _api()
    result = api.get_run(run_key)  # 404 for an unknown run
    decisions = api.load_decisions()
    open_flags = sorted((f for f in result.flags if f["id"] not in decisions),
                        key=lambda f: SEVERITY_RANK.get(f["severity"], 9))  # stable: engine order within a severity
    budget = _MoneyBudget(MAX_MONEY_FIGURES)
    segments = [_opening(api, run_key, result, budget)]
    ordinary = [f for f in open_flags if f["kind"] not in SUSPICIOUS_KINDS][:TOP_FLAGS]
    segments += [_flag_segment(f, ORDINALS[i], budget) for i, f in enumerate(ordinary)]
    segments += [_suspicious_segment(f, budget) for f in open_flags if f["kind"] in SUSPICIOUS_KINDS]
    segments.append(_closing(len(open_flags)))
    segments = _fit(segments)
    text = " ".join(s["text"] for s in segments)[:MAX_CHARS]
    return {"run": run_key, "title": TITLE, "segments": segments, "text": text, "words": len(text.split())}


def flag_text(run_key: str, flag_id: str) -> str:
    """One card's question, for reading aloud from the queue."""
    if not SAFE_ID.match(flag_id):
        raise HTTPException(404, "Unknown flag")
    result = _api().get_run(run_key)
    flag = next((f for f in result.flags if f["id"] == flag_id), None)
    if flag is None:
        raise HTTPException(404, "Unknown flag")
    if flag["kind"] == "injection":
        lead = _injection_text(flag)
    else:
        lead = _sentence(speakable(flag.get("title", "")))
    return f"{lead} {_sentence(speakable(flag.get('question', '')))}".strip()[:MAX_CHARS]


# ---------- provider ----------

def _settings() -> dict:
    key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    voice_id = os.environ.get("ELEVENLABS_VOICE_ID", "").strip() or DEFAULT_VOICE_ID
    model = os.environ.get("ELEVENLABS_MODEL", "").strip() or DEFAULT_MODEL
    if not SAFE_ID.match(voice_id):
        voice_id = DEFAULT_VOICE_ID
    return {"key": key, "voice_id": voice_id, "model": model}


def _cache_dir() -> Path:
    override = os.environ.get("LEDGERFLOW_VOICE_CACHE", "").strip()
    return Path(override) if override else Path(__file__).resolve().parent / ".cache" / "voice"


def _cache_path(voice_id: str, model: str, text: str) -> Path:
    digest = hashlib.sha256(f"{voice_id}|{model}|{text}".encode("utf-8")).hexdigest()
    return _cache_dir() / f"{digest}.mp3"


def synthesise(text: str) -> bytes:
    """MP3 bytes for `text`: from the disk cache, else from ElevenLabs (then cached)."""
    settings = _settings()
    if not settings["key"]:
        raise HTTPException(503, NO_KEY_DETAIL)
    text = text[:MAX_CHARS]
    path = _cache_path(settings["voice_id"], settings["model"], text)
    if path.exists():
        return path.read_bytes()
    try:
        response = httpx.post(
            PROVIDER_URL.format(voice_id=settings["voice_id"]),
            params={"output_format": OUTPUT_FORMAT},
            headers={"xi-api-key": settings["key"], "Accept": "audio/mpeg"},
            json={"text": text, "model_id": settings["model"], "voice_settings": VOICE_SETTINGS},
            timeout=PROVIDER_TIMEOUT_SECONDS,
        )
    except httpx.HTTPError as exc:
        log.warning("voice provider unreachable: %s", type(exc).__name__)
        raise HTTPException(502, "The voice provider could not be reached") from None
    if response.status_code != 200 or not response.content:
        log.warning("voice provider answered %s", response.status_code)
        raise HTTPException(502, f"The voice provider refused the request (status {response.status_code})")
    audio = response.content
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_bytes(audio)
        temporary.replace(path)
    except OSError as exc:
        log.warning("voice cache not written: %s", type(exc).__name__)
    return audio


def _audio(text: str) -> Response:
    return Response(content=synthesise(text), media_type="audio/mpeg", headers={"Cache-Control": "no-store"})


# ---------- routes ----------

@router.get("/status")
def status() -> dict:
    settings = _settings()
    configured = bool(settings["key"])
    return {"provider": "elevenlabs" if configured else "none", "voice_id": settings["voice_id"],
            "model": settings["model"], "configured": configured}


@router.get("/briefing/{run}")
def briefing(run: str) -> dict:
    return build_briefing(run)


@router.get("/briefing/{run}/audio")
def briefing_audio(run: str) -> Response:
    if run not in _api().RUNS:
        raise HTTPException(404, "Unknown run")
    if not _settings()["key"]:
        raise HTTPException(503, NO_KEY_DETAIL)
    return _audio(build_briefing(run)["text"])


@router.get("/flag/{run}/{flag_id}/audio")
def flag_audio(run: str, flag_id: str) -> Response:
    if run not in _api().RUNS:
        raise HTTPException(404, "Unknown run")
    text = flag_text(run, flag_id)
    return _audio(text)
