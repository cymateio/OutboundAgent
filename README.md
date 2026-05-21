# OutboundAgent

An autonomous AI outbound-sales agent built on top of [Smartlead](https://smartlead.ai/).
The agent owns the **craft** (copywriting, reply handling, scheduling, deliverability hygiene); a plain-text **brief** owns the **product** (what you're selling, to whom, why).

Swap the brief and the same agent sells a different product — no code changes.

> **Status:** v1 complete. Deployed to Fly.io and listening for Smartlead webhooks.
> See [DEPLOYMENT.md](DEPLOYMENT.md) for the live URL, deploy steps, and roadmap.

---

## What it does

1. **Reads a product brief** (markdown + YAML in [`brief/`](brief/)) — product, ICP segments, value props, objections, competitors, pricing, voice.
2. **Seeds ICPs** from the brief and (optionally) discovers more leads via CSV import, Apollo, or AI-Ark / SmartProspect.
3. **Writes cold-email copy** with Claude Opus, grounded in the brief and ICP context.
4. **Builds Smartlead campaigns** and pushes them to the Smartlead API.
5. **Receives reply webhooks** from Smartlead, classifies them with Claude Haiku (positive / objection / question / not-interested / OOO / referral / unsubscribe), drafts a reply with Claude Opus, and auto-sends when confidence ≥ threshold — subject to safety rails (max 1 reply / 24h / thread, max 2 total / thread).
6. **Monitors deliverability** — health scores per inbox, alerts on degradation.
7. **Runs background jobs** under APScheduler (hourly inbox sync, 6-hourly health check).

## Architecture at a glance

```
brief/                     ← product knowledge (markdown + YAML)
outbound/
├── brief/                 ← load + validate brief
├── craft/                 ← agent prompts + copy/ICP/reply principles
├── icp/                   ← seed ICPs from brief, discover more
├── data/                  ← lead sources: CSV, Apollo, AI-Ark, SmartProspect
├── copy/                  ← Claude Opus copywriter
├── campaigns/             ← Smartlead campaign builder
├── smartlead/             ← REST client + Pydantic models
├── replies/               ← classifier (Haiku), responder (Opus), handler w/ safety rails
├── infra/                 ← inbox registry, health scoring, alerts, smart_senders
├── scheduler/             ← APScheduler jobs (inbox sync, health check)
├── webhook/               ← FastAPI receiver for Smartlead events
├── cli.py                 ← Typer CLI (`outbound …`)
├── config.py              ← settings via python-dotenv
└── db.py                  ← SQLite schema + migrations
```

The agent runs as **one container, two processes** (via `honcho`):
- `web` — uvicorn serving `outbound.webhook.app:app` on `:8080`
- `scheduler` — APScheduler firing inbox sync + health checks

State lives in a single SQLite file on a Fly.io persistent volume.

---

## Quickstart (local)

### 1. Prerequisites
- Python 3.9+ (3.11 recommended)
- A [Smartlead](https://smartlead.ai/) account + API key
- An [Anthropic](https://console.anthropic.com/) API key

### 2. Install
```bash
git clone https://github.com/<your-org>/OutboundAgent.git
cd OutboundAgent
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

### 3. Configure
```bash
cp .env.example .env
# Then open .env and fill in:
#   SMARTLEAD_API_KEY=...
#   ANTHROPIC_API_KEY=...
#   SLACK_WEBHOOK_URL=...   (optional)
#   AI_ARK_MCP_URL=...      (optional, only if using AI-Ark for lead discovery)
```

> **Never commit `.env`.** It is already in `.gitignore`. Use [.env.example](.env.example) as the template.

### 4. Author your brief
Edit the files in [`brief/`](brief/) — they're plain markdown / YAML:
- `product.md` — what you sell, in one tight paragraph
- `value_props.md` — the 3–5 things buyers actually care about
- `icp_segments.yaml` — who you're selling to (titles, company size, industries, signals)
- `objections.md` — the pushback you hear most often + how you handle it
- `competitors.md`, `pricing.md`, `voice.md` — tone, positioning, anchor prices

### 5. Initialize
```bash
outbound init
# - creates SQLite DB
# - validates brief
# - seeds ICPs from icp_segments.yaml
```

### 6. Run it
```bash
# Generate copy locally
outbound copy draft --segment <segment-name>

# Import leads from CSV
outbound leads import path/to/leads.csv

# Build + launch a campaign
outbound campaign build --segment <segment-name>

# Webhook receiver (Smartlead replies)
outbound webhook run

# Background jobs
outbound scheduler run

# Inspect reply handling
outbound replies tail
```

Run `outbound --help` to see every command.

---

## Tests

```bash
pytest
```

27/27 unit tests pass. Coverage includes brief loading, ICP seeding from brief, classifier schema, CSV import, safety rails, SmartProspect / Smart Senders clients, and the health endpoint.

---

## Deployment

The agent is designed for **Fly.io** — single shared-cpu machine, ~$4/mo, persistent volume for SQLite.

Full step-by-step deploy guide, current production URL, cost breakdown, and the multi-stage rollout plan (webhooks → observability → Slack reports → safety) are in **[DEPLOYMENT.md](DEPLOYMENT.md)**.

TL;DR:
```bash
brew install flyctl
fly auth login
fly launch              # uses the included fly.toml
fly volumes create outbound_data --size 1
fly secrets set SMARTLEAD_API_KEY=... ANTHROPIC_API_KEY=...
fly deploy
```

---

## Configuration reference

All env vars live in [`.env.example`](.env.example). Key ones:

| Var | Purpose |
|---|---|
| `SMARTLEAD_API_KEY` | Smartlead REST auth |
| `ANTHROPIC_API_KEY` | Claude models (Opus for copy/responses, Haiku for classification) |
| `SLACK_WEBHOOK_URL` | Optional — alerts when inboxes degrade, low-confidence classifications, escalations |
| `AI_ARK_MCP_URL` | Optional — lead discovery via AI-Ark MCP |
| `BRIEF_DIR` | Where to read the brief from (default `./brief`) |
| `OUTBOUND_DB_PATH` | SQLite file path (default `./outbound.db`) |
| `WEBHOOK_HOST` / `WEBHOOK_PORT` | FastAPI bind |
| `SENDER_TIMEZONE` / `SENDER_FROM_HOUR` / `SENDER_TO_HOUR` | Send-window guardrails |
| `MAX_EMAILS_PER_DAY_PER_INBOX` | Per-mailbox throttle |
| `HEALTH_SCORE_THRESHOLD` | Below this → inbox flagged degraded |
| `CLASSIFIER_CONFIDENCE_THRESHOLD` | Auto-send floor for reply responder |

---

## Security

- All secrets live in `.env` (gitignored) or as Fly.io secrets in prod — **never** in the repo.
- `outbound.db` (lead/campaign state) is gitignored.
- `demo_leads.csv` is gitignored — keep real leads out of the repo.
- Webhook receiver should be put behind a shared secret before going broadly live (tracked in DEPLOYMENT.md Stage 5).
- Rotate API keys if you ever paste them into chat or logs.

If you find a security issue, please open a private issue rather than a public one.

---

## License

TBD. Treat as all-rights-reserved until a license is added.
