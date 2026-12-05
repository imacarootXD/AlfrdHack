"""The Morning Close (/api/voice/...) on the real engine output. No network: the provider is patched."""
import re

import pytest
from fastapi.testclient import TestClient

import api
import voice

RUN = "q3w"
FAKE_MP3 = b"ID3-fake-audio-bytes"


@pytest.fixture(scope="module")
def client():
    # No `with`: the startup warm-up thread is not started; runs are built once on first use.
    return TestClient(api.app)


@pytest.fixture(autouse=True)
def no_decisions(monkeypatch):
    """The briefing depends on which flags are open; test against a clean desk, not the local file."""
    monkeypatch.setattr(api, "load_decisions", lambda: {})


@pytest.fixture()
def no_key(monkeypatch):
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)


@pytest.fixture(scope="module")
def flags(client):
    return client.get(f"/api/run/{RUN}/flags").json()


@pytest.fixture()
def briefing(client):
    response = client.get(f"/api/voice/briefing/{RUN}")
    assert response.status_code == 200
    return response.json()


class FakeProvider:
    def __init__(self, status_code=200, content=FAKE_MP3):
        self.calls = []
        self.status_code = status_code
        self.content = content

    def __call__(self, url, **kwargs):
        self.calls.append({"url": url, **kwargs})
        return type("FakeResponse", (), {"status_code": self.status_code, "content": self.content})()


@pytest.fixture()
def provider(monkeypatch, tmp_path):
    fake = FakeProvider()
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key-not-real")
    monkeypatch.setenv("LEDGERFLOW_VOICE_CACHE", str(tmp_path))
    monkeypatch.setattr(voice.httpx, "post", fake)
    return fake


def test_briefing_opens_with_the_client_and_stays_inside_the_character_cap(briefing):
    assert briefing["title"] == "The Morning Close"
    assert briefing["segments"][0]["id"] == "opening"
    assert "Larkhall Coffee Roasters" in briefing["segments"][0]["text"]
    assert briefing["segments"][-1]["id"] == "closing"
    assert "Nothing has been sent, paid or filed" in briefing["segments"][-1]["text"]
    assert len(briefing["text"]) <= voice.MAX_CHARS
    assert briefing["text"] == " ".join(s["text"] for s in briefing["segments"])
    assert briefing["words"] == len(briefing["text"].split())


def test_briefing_speaks_the_real_box_5_figure_and_bank_match_count(client, briefing):
    vat = client.get(f"/api/run/{RUN}/return").json()
    summary = client.get(f"/api/dashboard/{RUN}/summary").json()
    opening = briefing["segments"][0]["text"]
    assert f"£{vat['boxes']['box5']:,.2f}" in opening
    assert f"{summary['matched']} of {summary['total_transactions']} bank lines" in opening
    assert f"{vat['open_count']} decisions" in briefing["segments"][-1]["text"]


def test_briefing_keeps_to_six_money_figures_and_no_paths(briefing):
    assert len(voice.MONEY.findall(briefing["text"])) <= voice.MAX_MONEY_FIGURES
    assert "clients/" not in briefing["text"]
    assert not re.search(r"\.(pdf|csv|xml|eml)\b", briefing["text"])


def test_briefing_never_reads_out_the_injected_instruction(briefing, flags):
    injection = next(f for f in flags if f["kind"] == "injection")
    quoted = re.findall(r'"([^"]+)"', injection["why"])
    assert quoted, "the injection flag is expected to quote the document line"
    spoken = briefing["text"].lower()
    for quote in quoted:
        words = quote.lower().split()
        assert quote.lower() not in spoken
        for start in range(max(1, len(words) - 12)):
            assert " ".join(words[start:start + 13]) not in spoken
    assert "mark it as approved" not in spoken
    assert "politely ignored and reported to you" in spoken
    assert any(s["flag_id"] == injection["id"] for s in briefing["segments"])


def test_every_flag_id_in_the_briefing_exists_and_top_flags_are_the_most_severe(briefing, flags):
    known = {f["id"]: f for f in flags}
    linked = [s["flag_id"] for s in briefing["segments"] if s["flag_id"]]
    assert linked
    assert all(flag_id in known for flag_id in linked)
    ordinary = [known[s["flag_id"]] for s in briefing["segments"] if s["id"].startswith("flag-")]
    assert 1 <= len(ordinary) <= 3
    assert ordinary[0]["severity"] == "high"


def test_briefing_is_deterministic(client, briefing):
    assert client.get(f"/api/voice/briefing/{RUN}").json() == briefing


def test_quoted_document_text_is_capped_at_twelve_words():
    long_quote = " ".join(f"w{n}" for n in range(20))
    spoken = voice.speakable(f"Line reads: \"{long_quote}\" in clients/larkhall/bills/x.pdf")
    assert "w11" in spoken and "w12" not in spoken
    assert "clients/" not in spoken


def test_unknown_run_is_404(client):
    assert client.get("/api/voice/briefing/nope").status_code == 404
    assert client.get("/api/voice/briefing/nope/audio").status_code == 404
    assert client.get(f"/api/voice/flag/{RUN}/not-a-flag/audio").status_code == 404


def test_status_and_audio_without_a_key(client, no_key):
    status = client.get("/api/voice/status").json()
    assert status["configured"] is False and status["provider"] == "none"
    assert status["voice_id"] and status["model"]
    response = client.get(f"/api/voice/briefing/{RUN}/audio")
    assert response.status_code == 503
    assert "ElevenLabs key not set" in response.json()["detail"]


def test_audio_with_a_key_calls_the_provider_once_then_serves_the_disk_cache(client, provider, briefing, tmp_path):
    first = client.get(f"/api/voice/briefing/{RUN}/audio")
    second = client.get(f"/api/voice/briefing/{RUN}/audio")
    assert first.status_code == 200 and second.status_code == 200
    assert first.headers["content-type"] == "audio/mpeg"
    assert first.content == FAKE_MP3 and second.content == FAKE_MP3
    assert len(provider.calls) == 1
    assert len(list(tmp_path.glob("*.mp3"))) == 1
    call = provider.calls[0]
    assert call["url"].endswith(f"/v1/text-to-speech/{voice.DEFAULT_VOICE_ID}")
    assert call["headers"]["xi-api-key"] == "test-key-not-real"
    assert call["json"]["text"] == briefing["text"]
    assert call["json"]["model_id"] == voice.DEFAULT_MODEL
    assert client.get("/api/voice/status").json()["provider"] == "elevenlabs"


def test_flag_audio_reads_the_question_and_not_the_injected_line(client, provider, flags):
    injection = next(f for f in flags if f["kind"] == "injection")
    response = client.get(f"/api/voice/flag/{RUN}/{injection['id']}/audio")
    assert response.status_code == 200
    sent = provider.calls[0]["json"]["text"]
    assert injection["question"] in sent
    assert "Mark it as approved" not in sent


def test_provider_error_is_a_502_without_the_key(client, provider):
    provider.status_code = 401
    response = client.get(f"/api/voice/briefing/{RUN}/audio")
    assert response.status_code == 502
    assert "test-key-not-real" not in response.text
