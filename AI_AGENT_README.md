# OHIF AI Review Agent (research MVP)

This fork adds a research-only autonomous visual review workflow to OHIF 3.11. The viewer remains human-controlled; the model operates through an explicit, validated tool bridge and every action is replayable.

> **Not a medical device. Not for diagnosis or treatment.** Use only properly de-identified data for development and evaluation. All AI findings require review by a qualified clinician.

## What is included

- OHIF `extensions/ai-agent` right-side **AI Review** panel.
- Python/FastAPI backend in `ai-agent-backend`.
- OpenRouter multimodal tool loop fixed to `google/gemini-3.7-flash`.
- Canonical tools: exam/series inspection, series opening, slice navigation, range observation, windowing, orientation, position, zoom, measurement, finding lifecycle, and exam completion.
- Bounded image payloads, maximum 12 images per range observation, cost/step/image/repetition guards, explicit CORS, and server-side-only credentials.
- Replayable WebSocket events and human confirm/reject controls.
- Docker Compose deployment with same-origin REST/WebSocket proxying.

## Quick start with Docker Compose

Prerequisites: Docker Engine with the Compose plugin and an OpenRouter API key.

This Compose deployment is an **isolated, single-user research default**. Both
published ports bind only to the host loopback interface (`127.0.0.1`), so the
viewer and backend are not reachable directly from the LAN or internet. Keep
this localhost-only boundary in place unless you have supplied the production
security controls described below.

```bash
cp ai-agent-backend/.env.example ai-agent-backend/.env
chmod 600 ai-agent-backend/.env
```

Edit `ai-agent-backend/.env` and set only the server-side secret:

```dotenv
OPENROUTER_API_KEY=your_key_here
CORS_ORIGINS=http://localhost:3000
ENVIRONMENT=production
AGENT_MAX_STEPS=24
AGENT_MAX_IMAGES=32
AGENT_MAX_COST_USD=0.25
AGENT_MAX_REPETITIONS=3
```

Start the complete stack:

```bash
docker compose -f docker-compose.ai-agent.yml up --build -d
```

Verify it:

```bash
curl http://localhost:3000/ai-api/health
docker compose -f docker-compose.ai-agent.yml ps
```

Open local DICOM import:

```text
http://localhost:3000/local
```

The viewer is bound to `127.0.0.1:3000`. The backend is also bound to
`127.0.0.1:8000` for local diagnostics only. The browser normally reaches the
backend through `/ai-api`, including WebSocket upgrades. `localhost` here means
the Docker host itself; remote access and multi-user operation are intentionally
outside this default deployment.

The Compose file also drops Linux capabilities, enables `no-new-privileges`,
uses read-only root filesystems with bounded temporary filesystems, and applies
CPU, memory, and process limits. These are defense-in-depth controls, not an
authentication or tenant-isolation boundary.

Stop the stack:

```bash
docker compose -f docker-compose.ai-agent.yml down
```

## Using the agent

1. Open `/local` and import a de-identified DICOM study.
2. Open the study in the standard longitudinal/basic viewer.
3. Open the **AI Review** panel on the right.
4. Click **Start review**.
5. The backend creates a bounded session and the model requests viewer tools over WebSocket.
6. Review each candidate finding with **Open**, **Confirm**, or **Reject**.
7. Use **Stop** at any time. Session state and action events remain available for replay while the backend process is running.

The MVP store is in memory. Restarting the backend clears sessions. Add a durable event store before multi-user or long-running deployment.

## Local development

Backend:

```bash
cd ai-agent-backend
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
set -a; . ./.env; set +a
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Viewer, from the repository root:

```bash
corepack yarn install --frozen-lockfile
corepack yarn dev:fast
```

For local development without the Compose reverse proxy, set `window.config.aiAgent.baseUrl` to `http://localhost:8000` in the chosen OHIF config.

## Verification

```bash
cd ai-agent-backend && .venv/bin/python -m pytest -q
cd ..
corepack yarn jest extensions/ai-agent/src/__tests__ --runInBand --coverage=false
corepack yarn workspace @ohif/extension-ai-agent build
corepack yarn build
```

## Security boundaries

- The OpenRouter key is read only by the backend and `.env` files are excluded from Git and Docker build contexts.
- The supplied deployment is for one trusted local user on an isolated workstation. It does not provide user authentication, per-session authorization, or tenant isolation.
- Use de-identified studies. Pattern checks in the API are defense in depth, not a de-identification service.
- Burned-in identifiers in pixels must be removed before import.
- **Do not change the loopback port bindings or expose this MVP publicly as supplied.** Public, shared-host, or reverse-proxied deployment requires TLS, user authentication, explicit authorization for every REST and WebSocket session, rate limits, durable audit retention, and an approved data-processing arrangement. Authentication, TLS termination, and session authorization are not supplied by this project.
- The configured general-purpose VLM is not clinically validated for radiology.
- Rotate any credential that was pasted into a chat, ticket, log, or other durable communication channel.
