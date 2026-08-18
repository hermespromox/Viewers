# OHIF AI Agent Backend MVP

A production-structured FastAPI MVP for a research-only OHIF viewer agent. It manages ephemeral sessions, findings, observation coverage, replayable events, WebSocket updates, and a guarded OpenRouter multimodal tool loop.

> **Research use only.** This service does not diagnose, recommend treatment, or make clinical claims. Agent-created findings are review candidates and require qualified human review. Do not send names, dates of birth, addresses, contact details, MRNs, or other direct patient identifiers.

## Capabilities

- `GET /health`
- `POST /sessions`, `GET /sessions/{id}`, `POST /sessions/{id}/stop`
- `GET|POST /sessions/{id}/findings`
- `POST /sessions/{id}/findings/{finding_id}/confirm`
- `POST /sessions/{id}/findings/{finding_id}/reject`
- `POST /sessions/{id}/findings/{finding_id}/review`
- `GET /sessions/{id}/events?after=<sequence>` for deterministic replay
- `WS /ws/sessions/{id}?after=<sequence>` for replay and live events
- Strict Pydantic contracts and an explicit canonical allowlist for `get_exam`, `list_series`, `open_series`, `goto_slice`, `move`, `observe`, `observe_range`, `set_window`, `set_orientation`, `goto_position`, `zoom_region`, `measure`, `mark_finding`, `update_finding`, `discard_finding`, and `finish_exam`
- `observe_range` is limited to 12 sampled slices and accepts 1–12 validated PNG/JPEG data URLs in the WebSocket tool result's top-level `images` array
- Fixed OpenRouter model `google/gemini-3.7-flash`, multimodal data URLs, validated tool-call parsing, and async tool execution
- Step, image, reported-cost, and identical-call repetition guards
- Configurable explicit CORS origins (wildcards rejected)
- Secret handling through environment injection (`SecretStr`); request bodies and authorization headers are not logged

The MVP store is process-local and in-memory. It tracks observation memory and image/range coverage. Events have monotonically increasing per-session sequence numbers. For multi-process or durable deployment, replace `MemoryStore` with a transactional database/event log and shared pub/sub implementation.

## Setup

```bash
cd ai-agent-backend
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env  # load with your process manager; the app does not read dotenv files
export OPENROUTER_API_KEY='...'
export CORS_ORIGINS='http://localhost:3000,http://localhost:5173'
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

The OpenRouter credential is only needed when constructing actual model requests; API/session tests work without it. Never place a credential in source, URLs, client code, or logs.

## WebSocket protocol

After connection, stored events with `sequence > after` are replayed. Server events use `{sequence, session_id, type, data, created_at}`.

Allowlisted client messages:

```json
{"type":"ping"}
{"type":"coverage.observe","image_id":"opaque-image-id"}
{"type":"coverage.observe_range","start":0,"end":20}
```

Unknown or malformed messages receive a bounded `error` response. Missing sessions are closed with code `4404`.

## Tests

```bash
python -m pytest -q
```

Tests cover schemas and allowlists, direct-identifier screening, all tool contracts, OpenRouter response/multimodal request parsing, loop guards, REST lifecycle/findings/CORS/event replay, and WebSocket replay/coverage behavior. OpenRouter network access is not used by tests.

## Security and deployment notes

- Put authentication/authorization and TLS at the trusted deployment boundary before exposing this service.
- Use opaque de-identified study/series/image identifiers only.
- Configure a finite allowlist in `CORS_ORIGINS`; `*` is intentionally rejected.
- Set resource/time limits at the reverse proxy in addition to application guards.
- Base64 image MIME types and payload size are validated before OpenRouter requests.
- API validation rejects unknown fields and common direct-identifier formats. This is defense-in-depth, not a de-identification service; de-identify upstream.
