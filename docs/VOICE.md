# The Morning Close: spoken briefing

## What it does

A short spoken briefing for the accountant, built from the live run: the client and period, how many bank lines are matched, the net VAT position and its due date, the three most severe open questions and who each is waiting on, anything suspicious (a document that addressed text to software, a bank-detail change by email), and how many decisions are left. It ends by saying that nothing has been sent, paid or filed.

The same text is always on screen as a transcript. Each line about a question links to that question in the queue, so the briefing works with the sound off.

The script is assembled by `agent/voice.py` from the close engine's output. No model writes it, so it is the same for the same run and the same decisions, and it contains no figure the engine did not produce. It changes as questions are decided.

## Endpoints

| Route | Answer |
| --- | --- |
| `GET /api/voice/status` | `{"provider": "elevenlabs" or "none", "voice_id", "model", "configured"}` |
| `GET /api/voice/briefing/{run}` | `{"run", "title", "segments": [{"id", "text", "flag_id", "sources"}], "text", "words"}`; 404 for an unknown run |
| `GET /api/voice/briefing/{run}/audio` | `audio/mpeg` when a key is set; 503 with a JSON `detail` when it is not; 502 on a provider error |
| `GET /api/voice/flag/{run}/{flag_id}/audio` | The same, for one question (its title and the question asked) |

## How to enable ElevenLabs

1. Set `ELEVENLABS_API_KEY` in the environment of the API process. Do not put it in a file that is committed.
2. Restart the API (`python agent/api.py`).
3. `GET /api/voice/status` should now show `"configured": true`, and the player label reads "Voice: ElevenLabs".

Optional settings:

| Variable | Default | Note |
| --- | --- | --- |
| `ELEVENLABS_VOICE_ID` | `JBFqnCBsd6RMkjVDRZzb` | Intended to be the public British voice "George". Not checked against the live API. |
| `ELEVENLABS_MODEL` | `eleven_turbo_v2_5` | Not checked against the live API. |
| `LEDGERFLOW_VOICE_CACHE` | `agent/.cache/voice/` | Where generated audio is kept. |

Without a key the feature still works: the browser reads the transcript with its own speech synthesis (an en-GB voice when one is installed).

## Cost control

- Audio is cached on disk under a name derived from sha256 of voice, model and text. The same briefing is requested from the provider once; later plays are served from the cache. A decision that changes the briefing changes the text, so new audio is generated once for the new text.
- Text sent to the provider is capped at 1,500 characters. The current briefing for `q3w` is about 1,000.
- The provider call has a 30 second timeout. A failure returns 502 with a short message and the player falls back to the browser's voice.

`agent/.cache/` should be git-ignored; this change did not edit `.gitignore`, so check before committing.

## Safety

- Only text built from the synthetic pack is sent to the provider.
- Document text is data. The briefing never reads a flag's explanation field, which can quote a document. For the document that carried an instruction to software, the briefing says that such a note was found and on which bill; it does not repeat the note. Any quoted span that does reach the script is cut at 12 words.
- The key is read from the environment, sent only in the `xi-api-key` header, and never logged or returned in an error.
- The voice routes are read-only. They record no decision and send nothing to a client or supplier.

## What was tested

Run on 2026-12-05: `python -m pytest tests/test_voice.py -q` gave 12 passed. The tests cover the briefing's structure and character cap, that the spoken Box 5 figure and bank-match count equal those from `/api/run/q3w/return` and `/api/dashboard/q3w/summary`, the cap on money figures, that the injected instruction is absent from the briefing and from the per-question text, that every linked question exists, 404 for unknown runs and questions, 503 without a key, the disk cache (provider called once for two requests, with `httpx.post` replaced by a fake), and 502 on a provider error.

Also run by hand against a local API on port 8002 without a key: `/api/voice/status`, `/api/voice/briefing/q3w`, and the audio route (503 as designed). `node --check web/js/voice.js` passed.

## What was not tested

- **No live ElevenLabs call was made.** No key was available. The request shape, the default voice id and the default model name follow the task brief and have not been confirmed against the live service. If the first real call returns 502, check those two settings first.
- **Browser playback was not exercised**, with either voice. `web/js/voice.js` was syntax-checked only.
- ElevenLabs audio is played through Web Audio (fetch, decode, play) and not an `<audio>` element, because the page's Content-Security-Policy has no `media-src` and so would block audio from the API origin or a `blob:` URL. This path is untested in a browser.
- The highlight during ElevenLabs playback is an estimate: each line's start is in proportion to its length in characters. With the browser's voice it follows the real start of each line.
- The briefing is about 170 words; the real spoken length depends on the voice and has not been measured.

## Note for the demo video

The hackathon rules require the demo video's narration to be a human. This feature is audio inside the product, not narration. Show it briefly (press Play, let one or two lines be heard, show the highlight moving and a link to a question), and talk over or around it yourself.
