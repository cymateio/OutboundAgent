from __future__ import annotations

import logging
from dataclasses import dataclass

from outbound.config import get_settings
from outbound.db import connect
from outbound.infra.alerts import send_slack_alert
from outbound.smartlead.client import SmartleadClient

log = logging.getLogger(__name__)


@dataclass
class HealthResult:
    inbox_id: int
    email: str
    score: float
    warmup_inbox_rate: float
    bounce_rate: float
    spam_rate: float
    degraded: bool


def _safe_div(num: float, denom: float) -> float:
    return num / denom if denom > 0 else 0.0


def compute_score(warmup_inbox_rate: float, bounce_rate: float, spam_rate: float) -> float:
    """Weighted health score in [0, 1].

    - 50% warmup inbox rate (inbox_count / inbox+spam from warmup peers)
    - 30% (1 - bounce_rate)
    - 20% (1 - spam_rate)
    """
    s = (
        0.5 * warmup_inbox_rate
        + 0.3 * (1.0 - bounce_rate)
        + 0.2 * (1.0 - spam_rate)
    )
    return max(0.0, min(1.0, s))


async def check_inbox(inbox_id: int, sl: SmartleadClient) -> HealthResult:
    with connect() as conn:
        row = conn.execute(
            "SELECT id, smartlead_email_account_id, email FROM inboxes WHERE id = ?",
            (inbox_id,),
        ).fetchone()
    if not row:
        raise ValueError(f"Inbox {inbox_id} not found")

    sl_id = int(row["smartlead_email_account_id"])
    email = row["email"]

    # Warmup stats
    try:
        warmup = await sl.get_warmup_stats(sl_id)
    except Exception as e:
        log.warning("Warmup stats failed for inbox %s: %s", sl_id, e)
        warmup = {}

    inbox_count = float(warmup.get("inbox_count", 0) or 0)
    spam_count_warmup = float(warmup.get("spam_count", 0) or 0)
    warmup_inbox_rate = _safe_div(inbox_count, inbox_count + spam_count_warmup) if (inbox_count + spam_count_warmup) > 0 else 1.0

    # Campaign-level bounce/spam — aggregate across campaigns using this inbox
    bounce_rate, spam_rate = await _aggregate_campaign_rates(sl_id, sl)

    score = compute_score(warmup_inbox_rate, bounce_rate, spam_rate)
    settings = get_settings()
    degraded = score < settings.health_score_threshold

    with connect() as conn:
        conn.execute(
            "INSERT INTO health_events (inbox_id, score, warmup_inbox_rate, bounce_rate, spam_rate, degraded) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (inbox_id, score, warmup_inbox_rate, bounce_rate, spam_rate, int(degraded)),
        )

    return HealthResult(
        inbox_id=inbox_id,
        email=email,
        score=score,
        warmup_inbox_rate=warmup_inbox_rate,
        bounce_rate=bounce_rate,
        spam_rate=spam_rate,
        degraded=degraded,
    )


async def _aggregate_campaign_rates(sl_inbox_id: int, sl: SmartleadClient) -> tuple[float, float]:
    """Rough estimate: aggregate bounce/spam across all campaigns we know about.

    v1 keeps it simple — no per-inbox filtering since SL's analytics endpoint is campaign-level.
    """
    with connect() as conn:
        rows = conn.execute("SELECT smartlead_campaign_id FROM campaigns").fetchall()
    campaign_ids = [int(r["smartlead_campaign_id"]) for r in rows]

    total_sent = 0
    total_bounce = 0
    total_unsub = 0
    for cid in campaign_ids:
        try:
            stats = await sl.get_campaign_analytics(cid)
        except Exception as e:
            log.warning("Analytics failed for campaign %s: %s", cid, e)
            continue
        total_sent += int(stats.get("sent_count", 0) or 0)
        total_bounce += int(stats.get("bounce_count", 0) or 0)
        total_unsub += int(stats.get("unsubscribed_count", 0) or 0)

    bounce_rate = _safe_div(total_bounce, total_sent) if total_sent else 0.0
    spam_rate = _safe_div(total_unsub, total_sent) if total_sent else 0.0  # proxy
    return bounce_rate, spam_rate


async def run_health_check() -> list[HealthResult]:
    """Check every inbox in the local registry; alert on degraded ones."""
    with connect() as conn:
        ids = [int(r["id"]) for r in conn.execute("SELECT id FROM inboxes ORDER BY id").fetchall()]

    results: list[HealthResult] = []
    async with SmartleadClient() as sl:
        for inbox_id in ids:
            try:
                res = await check_inbox(inbox_id, sl)
            except Exception as e:
                log.error("Health check failed for inbox %s: %s", inbox_id, e)
                continue
            results.append(res)
            if res.degraded:
                send_slack_alert(
                    f":warning: Inbox `{res.email}` health score {res.score:.2f} below threshold. "
                    f"Warmup inbox rate {res.warmup_inbox_rate:.2f}, bounce {res.bounce_rate:.2f}, "
                    f"spam-proxy {res.spam_rate:.2f}.\n"
                    f"Recommendation: pause this inbox and provision a replacement domain "
                    f"in the Smartlead dashboard. New inbox will auto-sync on next `outbound inbox sync`."
                )
    return results
