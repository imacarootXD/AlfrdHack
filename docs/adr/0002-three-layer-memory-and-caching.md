# ADR-0002: Three-layer memory and caching for the review pipeline

- **Status:** Accepted (implementation in progress)
- **Date:** 2026-12-05
- **Deciders:** the team of four
- **Spec:** SPEC-001, FR-11
- **Depends on:** ADR-0001

## Context

The review pipeline (ADR-0001) adds AI explanations and suggestions to the engine's flags. To be useful across a review session and across quarters it needs to remember three different kinds of thing, each with a different lifetime and a different level of trust. It also calls a model, which costs time and money and makes a live demo depend on a network.

The engine already has one cache: PDF text extraction is stored on disk, keyed by file path, size and modified time (`agent/readers.py`, `agent/.cache/`).

## Decision

### Memory, in three layers

| Layer | Holds | Lifetime | Written by | May influence |
| --- | --- | --- | --- | --- |
| Working | The state of one pipeline run: the run key, the flag in hand, draft explanation, whether it is waiting for a person. Checkpointed so an interrupted review resumes | One run | The pipeline | The pipeline's next step |
| Episodic | The decision log: which flag, what was decided, the note, when | Permanent, append-only | Only a human decision | Suggestions ("last quarter this was approved as stall float") |
| Semantic | Facts about the client that hold across quarters, for example that the market cash float is 300.00 | Until changed | Proposed by the pipeline; stored only after a person approves | Suggestions and explanations |

Rules that apply to all three:

- Memory never changes a figure. Figures come from the engine only.
- Memory content is untrusted when it is placed in a prompt. It originated in documents and messages and may carry injected text.
- A suggestion drawn from memory is shown with where it came from, and a person approves or rejects it.
- The model cannot write to the episodic log. Only the decision endpoint does.

### Caching

- **LLM response cache:** keyed by a hash of the model name, the prompt and the parameters. A repeated run with unchanged inputs returns the stored response. This makes demo runs repeatable and avoids paying twice.
- **PDF text cache:** unchanged (see above).
- Caches hold derived data only and can be deleted at any time.

### Tracing

LangSmith tracing is optional and off unless its environment variables are set. When on, prompts and responses (which contain synthetic document text) are sent to LangSmith.

## Alternatives considered

### No memory: each run is stateless

- For: simplest; nothing to poison; nothing to store.
- Against: the accountant answers the same question every quarter, and a paused review cannot resume.
- Outcome: this remains the fallback if the pipeline is cut.

### One store for everything (a single vector index or one JSON file)

- For: one mechanism to build.
- Against: mixes a human's decisions with model-proposed facts and scratch state, so trust and retention cannot differ by kind; retrieval by similarity is unnecessary at this size (one client, 15 flags) and adds an embedding dependency and its own attack surface.
- Outcome: rejected.

### Provider-side prompt caching only

- For: nothing to build.
- Against: reduces cost but does not make runs repeatable or work offline; depends on the provider, which is not yet decided.
- Outcome: not relied on.

## Consequences

- Positive: clear rule for who may write what; decisions are auditable; demo runs are repeatable.
- Negative: a cached response is stale if the prompt template or model changes without the key changing, so both must be part of the key. A wrong semantic fact, once approved, will keep producing wrong suggestions until removed, so facts need a visible source and a way to delete them. Three stores are more to build than one.
- Not yet decided: the storage backend for each layer (file, SQLite or other); whether the episodic log is `agent/decisions.json` or a separate store; retention; where the cache lives on a hosted deployment.

## Implementation status

In progress. `agent/graph/` was not in this branch when this ADR was written. The decision store used by the Flask reference UI (`agent/decisions.json`) and the PDF text cache exist.
