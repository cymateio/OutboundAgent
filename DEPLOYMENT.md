# Deployment Plan & Status

This is the master tracker for getting the outbound agent from local → autonomous in production. Update the **Status** of each stage as we go so we always know where we left off.

## Decisions locked for v1

| Decision | Choice | Why |
|---|---|---|
| **Host** | Fly.io | ~$4/mo total. Persistent volumes for SQLite, single-machine multi-process via honcho, CLI-first deploys. |
| **Communication** | CLI over SSH | Reuse the existing `outbound` CLI. `fly ssh console` → run commands. No Slack chat in v1. |
| **Storage** | SQLite on Fly volume | Single-file, zero ops, survives redeploys. Postgres later if multi-instance needed. |
| **Process supervision** | honcho (one container, two processes) | Single machine runs both webhook + scheduler — halves cost vs. two-machine deploy. |
| **Lead sourcing** | CSV import for v1 | SmartProspect API not publicly documented. User contacting Smartlead support; CSV is fallback. |
| **Inbox provisioning** | Monitor-and-flag only | SmartSenders API is access-gated. v1 alerts; user provisions via Smartlead dashboard. |
| **Reply handling** | Auto-send positives/objections/questions ≥0.85 confidence | Safety rails: max 1 reply/24h/thread, max 2 total/thread. |

## What's built (agent v1)

✅ **Agent** (product-agnostic, in `outbound/`): brief loader, craft prompts, Smartlead REST client, copy writer (Claude Opus), reply classifier (Claude Haiku) + responder + handler with safety rails, campaign builder, infra health scoring, CSV lead ingestion, ICP catalog/discovery, FastAPI webhook receiver, APScheduler jobs, full Typer CLI.

✅ **Brief** (Smartlead instance, in `brief/`): product, value props, ICP segments, objections, competitors, pricing, voice — all written for selling Smartlead.

✅ **27/27 unit tests passing.** Local `outbound init` validates the brief, seeds 5 ICPs.

---

## Stages

### Stage 1 — Deploy to Fly.io ✅ COMPLETE

**Live app:** https://agile-hollow-1136.fly.dev
- `/healthz` returns `{"ok":true}` ✓
- Persistent volume `outbound_data` (1GB, encrypted, daily snapshots) mounted at `/data` ✓
- DB initialized, brief loaded (revision 1), 5 ICPs seeded ✓
- Both processes running under honcho: uvicorn `web` on :8080, apscheduler with `inbox_sync` (hourly) + `health_check` (every 6h) ✓
- Machine: `2862591ce71728`, shared-cpu-1x / 512MB, region `iad`
- Secrets staged: `SMARTLEAD_API_KEY`, `ANTHROPIC_API_KEY`



**Goal:** outbound agent running 24/7 at a public HTTPS URL, with the scheduler firing on its own.

**Artifacts (committed):**
- `Dockerfile` — Python 3.11-slim, installs the package, runs `scripts/start.sh`
- `fly.toml` — single shared-cpu machine, 512MB RAM, 1GB persistent volume at `/data`, TLS on 443
- `Procfile` — declares `web` (uvicorn) and `scheduler` (apscheduler) processes
- `scripts/start.sh` — runs `outbound init` (idempotent) then `honcho start`
- `.dockerignore` — keeps the image lean

**Your part — do these in order:**

1. Install flyctl: `brew install flyctl`
2. Sign up at https://fly.io/ and add a credit card (required even for the cheapest plan)
3. Log in locally: `fly auth login`
4. Tell me when those are done — I'll walk you through `fly launch` → `fly volumes create` → `fly secrets set` → `fly deploy`

**Status:** Artifacts written. Waiting on user to complete Fly.io account setup.

---

### Stage 2 — Wire Smartlead webhooks ⬜ NOT STARTED

**Goal:** real Smartlead reply events hit our `/smartlead/events` endpoint and trigger the classify → draft → auto-send flow.

**Steps (after Stage 1 deploys cleanly):**

1. Grab the public URL from `fly status` (e.g. `https://outbound-agent.fly.dev`)
2. In Smartlead → Settings → Webhooks → add `https://<your-app>.fly.dev/smartlead/events`, subscribe to **Email Reply** events
3. Send a test cold email to yourself from a Smartlead campaign
4. Reply to it from a second email with each: positive ("interested, send more"), objection ("we use Instantly"), question ("does it integrate with HubSpot?"), not-interested ("pass thanks"), OOO auto-reply
5. Tail logs: `fly logs` — confirm classifications + correct routing
6. Open `fly ssh console`, run `outbound replies tail` — confirm each reply landed in `replies_processed` with the right action

**Status:** Not started.

---

### Stage 3 — Persistent volume + scheduler verification ⬜ NOT STARTED

**Goal:** prove the data survives redeploys and the background jobs fire on their own.

**Steps:**

1. After Stage 2 has a few `replies_processed` rows, run `fly deploy` again
2. SSH in: `fly ssh console`, run `outbound replies tail` — confirm prior rows still present (volume worked)
3. Wait 1 hour, confirm inbox-sync log line appeared
4. Wait 6 hours, confirm health-check log line appeared (or trigger manually via SSH)
5. Add an `outbound health check` cron-style trigger (optional, via Fly's scheduled machines if we want belt-and-suspenders)

**Status:** Not started.

---

### Stage 4 — Slack alerts + weekly reports ⬜ NOT STARTED

**Goal:** real-time alerts in Slack when something interesting happens, plus a Monday-morning weekly digest.

**You'll need to:**
1. In Slack → Apps → search "Incoming Webhooks" → add to a channel of your choice → copy the webhook URL
2. Hand me the URL — I'll set it as a Fly secret: `fly secrets set SLACK_WEBHOOK_URL=...`

**I'll build:**
- `outbound/reporting/weekly.py` — pulls 7-day stats from the DB + Smartlead campaign analytics → formats markdown digest → posts to Slack
- Add scheduled job: every Monday 9am sender-tz
- Optional: monthly digest on the 1st with deeper trends

Real-time alerts are already wired — Phase 1 of agent build included `send_slack_alert()` calls for degraded inboxes, low-confidence replies, escalations, failed sends.

**Status:** Not started.

---

### Stage 5 — Observability + safety ⬜ NOT STARTED

**Goal:** make the agent safer to leave running for weeks, and easier to debug when it does something wrong.

**Steps:**
1. Add structured JSON logging (Fly captures stdout — make it parseable)
2. Add `DRY_RUN` env var — when on, responder *drafts only, never auto-sends* (good for the first 48h after going live)
3. Add a `/admin/kill-switch` endpoint behind a shared secret — flips a flag that pauses all auto-sends until cleared
4. Add a small `/admin/recent` HTML page (basic-auth'd) showing last 50 replies processed
5. Document the rollback procedure: `fly deploy --image-label <previous>` if something breaks

**Status:** Not started.

---

## Where we left off

**Current stage:** Stage 1 ✅ complete. Ready to start Stage 2 (wire Smartlead webhooks).

**Next action (user):** in Smartlead dashboard → Settings → Webhooks, add `https://agile-hollow-1136.fly.dev/smartlead/events`, subscribe to **Email Reply** events. Then send a test cold email + reply to it from a different address to verify the full classify → auto-send flow.

**Next action (agent, after user wires webhooks):** tail logs during the test, verify each reply category gets correctly classified and routed, debug any misfires.

**🔐 Security cleanup**: user provided Anthropic + Smartlead API keys in chat history. Rotate both keys, then run `fly secrets set` with the new values, then `fly deploy` (or `fly secrets deploy` for a faster rolling restart) to pick up the new keys.

---

## Cost summary

| Item | Cost |
|---|---|
| 1× shared-cpu-1x machine, 512MB RAM, always-on | ~$3.89/mo |
| 1GB persistent volume | ~$0.15/mo |
| TLS, public URL, deploys | free |
| Anthropic API (Opus copywriter + Haiku classifier + Opus responder) | usage-based; estimate $10-40/mo at moderate volume |
| Smartlead | existing subscription (your plan) |
| **Fly.io total** | **~$4/mo** |

## Quick command reference (post-deploy)

```bash
# logs (live tail)
fly logs

# SSH into the running container
fly ssh console

# Run CLI commands inside the container
fly ssh console -C "outbound replies tail"
fly ssh console -C "outbound health check"
fly ssh console -C "outbound inbox list"

# Trigger a redeploy
fly deploy

# Set a secret (env var)
fly secrets set ANTHROPIC_API_KEY=sk-ant-...

# See current status
fly status
```
