from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from outbound.infra.health import run_health_check
from outbound.infra.inbox_registry import sync_inboxes

log = logging.getLogger(__name__)


async def _run_health_check_job() -> None:
    log.info("Running scheduled health check...")
    results = await run_health_check()
    degraded = [r for r in results if r.degraded]
    log.info("Health check complete: %d inboxes, %d degraded", len(results), len(degraded))


async def _run_inbox_sync_job() -> None:
    log.info("Running scheduled inbox sync...")
    res = await sync_inboxes()
    log.info("Inbox sync complete: %d new, %d updated", res["new"], res["updated"])


def build_scheduler() -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler(timezone="UTC")
    # Inbox sync: every hour
    scheduler.add_job(_run_inbox_sync_job, "interval", hours=1, id="inbox_sync")
    # Health check: every 6 hours
    scheduler.add_job(_run_health_check_job, "interval", hours=6, id="health_check")
    return scheduler


async def run_forever() -> None:
    scheduler = build_scheduler()
    scheduler.start()
    log.info("Scheduler started — Ctrl+C to stop")
    try:
        while True:
            await asyncio.sleep(3600)
    except (KeyboardInterrupt, asyncio.CancelledError):
        log.info("Scheduler stopping...")
        scheduler.shutdown(wait=False)
