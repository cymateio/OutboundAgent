from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import List, Optional

import typer
from rich.console import Console
from rich.table import Table

from outbound.brief.loader import (
    BriefValidationError,
    get_active_brief,
    reset_brief_cache,
    upsert_brief_revision,
)
from outbound.config import get_settings, reset_settings_cache
from outbound.db import connect, init_db

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

console = Console()
app = typer.Typer(help="Outbound agent CLI.")

brief_app = typer.Typer(help="Inspect/swap the product brief.")
inbox_app = typer.Typer(help="Manage Smartlead inboxes.")
health_app = typer.Typer(help="Deliverability health.")
icp_app = typer.Typer(help="Define and discover ICPs.")
copy_app = typer.Typer(help="Generate cold-email copy.")
leads_app = typer.Typer(help="Import leads.")
campaign_app = typer.Typer(help="Build and launch campaigns.")
webhook_app = typer.Typer(help="Run the webhook receiver.")
scheduler_app = typer.Typer(help="Run periodic background jobs.")
replies_app = typer.Typer(help="Inspect reply handling.")

app.add_typer(brief_app, name="brief")
app.add_typer(inbox_app, name="inbox")
app.add_typer(health_app, name="health")
app.add_typer(icp_app, name="icp")
app.add_typer(copy_app, name="copy")
app.add_typer(leads_app, name="leads")
app.add_typer(campaign_app, name="campaign")
app.add_typer(webhook_app, name="webhook")
app.add_typer(scheduler_app, name="scheduler")
app.add_typer(replies_app, name="replies")


@app.command()
def init() -> None:
    """Initialize DB, validate brief, seed ICPs."""
    settings = get_settings()
    console.print(f"[bold]Brief dir:[/bold] {settings.brief_dir}")
    console.print(f"[bold]DB path:[/bold] {settings.db_path}")
    init_db()
    console.print(":white_check_mark: Database initialized")

    try:
        brief = get_active_brief()
    except BriefValidationError as e:
        console.print(f":x: [red]Brief validation failed:[/red] {e}")
        raise typer.Exit(1)
    rev_id = upsert_brief_revision(brief)
    console.print(f":white_check_mark: Brief loaded (revision id {rev_id})")
    console.print(f"  {brief.short_summary()}")

    from outbound.icp.from_brief import seed_icps_from_brief

    result = seed_icps_from_brief()
    console.print(f":white_check_mark: ICPs seeded: {result['new']} new, {result['skipped']} already existed")


# ---- brief ----

@brief_app.command("show")
def brief_show() -> None:
    settings = get_settings()
    try:
        brief = get_active_brief()
    except BriefValidationError as e:
        console.print(f":x: [red]{e}[/red]")
        raise typer.Exit(1)
    console.print(f"[bold]Source:[/bold] {settings.brief_dir}")
    console.print(f"[bold]Summary:[/bold] {brief.short_summary()}")
    console.print(f"[bold]Hash:[/bold] {brief.dir_hash[:16]}...")
    console.print(f"[bold]Segments:[/bold]")
    for s in brief.icp_segments.segments:
        console.print(f"  - {s.label} ({s.name})")


@brief_app.command("reload")
def brief_reload() -> None:
    reset_brief_cache()
    reset_settings_cache()
    brief = get_active_brief()
    rev_id = upsert_brief_revision(brief)
    console.print(f":white_check_mark: Reloaded brief (revision id {rev_id})")


@brief_app.command("switch")
def brief_switch(directory: str = typer.Argument(..., help="New brief directory")) -> None:
    p = Path(directory).resolve()
    if not p.exists():
        console.print(f":x: [red]Directory not found:[/red] {p}")
        raise typer.Exit(1)
    env_path = Path(".env")
    lines: list[str] = []
    if env_path.exists():
        lines = env_path.read_text().splitlines()
    keep = [ln for ln in lines if not ln.startswith("BRIEF_DIR=")]
    keep.append(f"BRIEF_DIR={p}")
    env_path.write_text("\n".join(keep) + "\n")
    reset_settings_cache()
    reset_brief_cache()
    console.print(f":white_check_mark: BRIEF_DIR set to {p}")


# ---- inbox ----

@inbox_app.command("sync")
def inbox_sync() -> None:
    from outbound.infra.inbox_registry import sync_inboxes

    res = asyncio.run(sync_inboxes())
    console.print(f":white_check_mark: Synced inboxes: {res['new']} new, {res['updated']} updated")


@inbox_app.command("list")
def inbox_list() -> None:
    from outbound.infra.inbox_registry import list_local_inboxes

    rows = list_local_inboxes()
    table = Table("id", "email", "domain", "warmup", "status")
    for r in rows:
        table.add_row(
            str(r["id"]), str(r["email"]), str(r["domain"]), str(bool(r["warmup_enabled"])), str(r["status"])
        )
    console.print(table)


@inbox_app.command("provision")
def inbox_provision(
    vendor_id: int = typer.Option(..., "--vendor-id", help="Smartlead SmartSenders vendor id"),
    forwarding_domain: str = typer.Option(..., "--forwarding-domain"),
    domain: List[str] = typer.Option(..., "--domain", help="Domain to provision (repeatable)"),
    mailbox: List[str] = typer.Option(..., "--mailbox", help="Mailbox addr (repeatable, must include @<domain>)"),
    user_name: Optional[str] = typer.Option(None, "--user-name"),
    no_sync: bool = typer.Option(False, "--no-sync", help="Skip the inbox-registry sync after the order"),
) -> None:
    """Order new domains + mailboxes via SmartSenders, then sync the inbox registry."""
    from outbound.infra.smart_senders import place_order

    domain_mailboxes: dict[str, list[str]] = {d: [] for d in domain}
    for m in mailbox:
        if "@" not in m:
            console.print(f":x: mailbox {m!r} missing @<domain>")
            raise typer.Exit(1)
        d = m.split("@", 1)[1].lower()
        if d not in domain_mailboxes:
            console.print(f":x: mailbox {m!r} domain {d!r} not in --domain list")
            raise typer.Exit(1)
        domain_mailboxes[d].append(m)
    empties = [d for d, ms in domain_mailboxes.items() if not ms]
    if empties:
        console.print(f":x: no mailboxes provided for domain(s): {', '.join(empties)}")
        raise typer.Exit(1)

    res = asyncio.run(
        place_order(
            vendor_id=vendor_id,
            domain_mailboxes=domain_mailboxes,
            forwarding_domain=forwarding_domain,
            user_name=user_name,
            sync_after=not no_sync,
        )
    )
    console.print(":white_check_mark: SmartSenders order placed")
    console.print(json.dumps(res, indent=2, default=str))


# ---- health ----

@health_app.command("check")
def health_check() -> None:
    from outbound.infra.health import run_health_check

    results = asyncio.run(run_health_check())
    table = Table("inbox", "score", "warmup", "bounce", "spam", "degraded")
    for r in results:
        table.add_row(
            r.email, f"{r.score:.2f}", f"{r.warmup_inbox_rate:.2f}",
            f"{r.bounce_rate:.2f}", f"{r.spam_rate:.2f}", str(r.degraded),
        )
    console.print(table)


# ---- icp ----

@icp_app.command("list")
def icp_list() -> None:
    from outbound.icp.from_brief import list_icps

    rows = list_icps()
    table = Table("id", "name", "segment", "pain hook")
    for r in rows:
        ph = (r["pain_hook"] or "")[:80]
        table.add_row(str(r["id"]), r["name"], r["segment"], ph + ("…" if len(r["pain_hook"] or "") > 80 else ""))
    console.print(table)


@icp_app.command("discover")
def icp_discover(nudge: Optional[str] = typer.Argument(None)) -> None:
    from outbound.icp.discover import discover_icps

    proposals = discover_icps(nudge=nudge)
    for i, p in enumerate(proposals.proposals, start=1):
        console.print(f"\n[bold]{i}. {p.name}[/bold] ({p.segment})")
        console.print(f"   Rationale: {p.rationale}")
        console.print(f"   Filters: {json.dumps(p.filters)}")
        console.print(f"   Pain hook: {p.pain_hook}")
    console.print(
        "\nTo persist a proposal, use `outbound icp create --name ... --segment ...` "
        "or edit brief/icp_segments.yaml and run `outbound brief reload && outbound init`."
    )


@icp_app.command("create")
def icp_create(
    name: str = typer.Option(..., "--name"),
    segment: str = typer.Option(..., "--segment"),
    filters_json: str = typer.Option("{}", "--filters"),
    pain_hook: str = typer.Option("", "--pain-hook"),
) -> None:
    from outbound.icp.from_brief import create_icp

    try:
        filters = json.loads(filters_json)
    except json.JSONDecodeError as e:
        console.print(f":x: [red]Invalid --filters JSON:[/red] {e}")
        raise typer.Exit(1)
    icp_id = create_icp(name, segment, filters, pain_hook)
    console.print(f":white_check_mark: ICP created id={icp_id}")


# ---- copy ----

@copy_app.command("generate")
def copy_generate(icp_id: int) -> None:
    from outbound.copy.writer import generate_sequence

    draft = generate_sequence(icp_id)
    console.print(f"[bold]Sequence for ICP {draft.icp_name}:[/bold]\n")
    for step in draft.steps:
        console.print(f"[bold cyan]Step {step.step_number}[/bold cyan] (day {step.delay_days})")
        console.print(f"Subject: {step.subject}")
        console.print(f"{step.body}\n")


# ---- leads ----

@leads_app.command("import")
def leads_import(icp_id: int, path: str) -> None:
    from outbound.data.csv_source import import_csv

    res = import_csv(Path(path), icp_id)
    console.print(
        f":white_check_mark: Import {res['import_id']}: "
        f"{res['count_inserted']} new, {res['count_deduped']} duplicates skipped, {res['count_total']} total"
    )


@leads_app.command("find")
def leads_find(
    icp_id: int,
    description: str = typer.Argument(..., help="Natural-language ICP, e.g. 'CEOs at lead-gen agencies in NYC'"),
    max_leads: int = typer.Option(15, "--max", help="Maximum leads to return"),
) -> None:
    """Find leads via AI Ark MCP and import into the agent's DB."""
    from outbound.data.ai_ark import find_leads
    from outbound.data.csv_source import persist_leads
    from outbound.icp.from_brief import list_icps

    # Pull ICP context to enrich the AI Ark prompt
    icp_row = next((r for r in list_icps() if r["id"] == icp_id), None)
    if icp_row is None:
        console.print(f":x: ICP id {icp_id} not found")
        raise typer.Exit(1)

    from outbound.data.base import ICPCriteria

    icp = ICPCriteria(
        name=icp_row["name"],
        segment=icp_row["segment"],
        filters=icp_row["filters"],
        pain_hook=icp_row["pain_hook"] or "",
    )

    console.print(f"[bold]Searching AI Ark[/bold] for: {description}")
    leads, notes = find_leads(description, max_leads=max_leads, icp=icp)

    if not leads:
        console.print(":warning: AI Ark returned 0 leads.")
        if notes:
            console.print(f"Notes: {notes}")
        return

    console.print(f"[bold]Found {len(leads)} leads:[/bold]")
    table = Table("email", "name", "company", "title")
    for ld in leads[:25]:
        table.add_row(
            ld.email,
            f"{ld.first_name or ''} {ld.last_name or ''}".strip(),
            ld.company or "",
            ld.title or "",
        )
    console.print(table)

    res = persist_leads(leads, icp_id, source="ai_ark", source_label=description)
    console.print(
        f":white_check_mark: Import {res['import_id']}: "
        f"{res['count_inserted']} new, {res['count_deduped']} duplicates skipped, {res['count_total']} total"
    )
    if notes:
        console.print(f"[dim]Agent notes: {notes}[/dim]")


@leads_app.command("smartprospect")
def leads_smartprospect(
    icp_id: int,
    max_leads: int = typer.Option(25, "--max", help="Maximum leads to return"),
    no_enrich: bool = typer.Option(
        False, "--no-enrich", help="Skip find-emails enrichment for rows without an email"
    ),
) -> None:
    """Find leads via Smartlead SmartProspect using the ICP's structured filters."""
    from outbound.data.csv_source import persist_leads
    from outbound.data.smartprospect import find_leads as smartprospect_find_leads
    from outbound.icp.from_brief import list_icps

    icp_row = next((r for r in list_icps() if r["id"] == icp_id), None)
    if icp_row is None:
        console.print(f":x: ICP id {icp_id} not found")
        raise typer.Exit(1)

    from outbound.data.base import ICPCriteria

    icp = ICPCriteria(
        name=icp_row["name"],
        segment=icp_row["segment"],
        filters=icp_row["filters"],
        pain_hook=icp_row["pain_hook"] or "",
    )

    console.print(f"[bold]Searching SmartProspect[/bold] for ICP: {icp.name}")
    leads, notes = smartprospect_find_leads(
        icp, max_leads=max_leads, enrich_missing_emails=not no_enrich
    )

    if not leads:
        console.print(":warning: SmartProspect returned 0 leads.")
        if notes:
            console.print(f"Notes: {notes}")
        return

    table = Table("email", "name", "company", "title")
    for ld in leads[:25]:
        table.add_row(
            ld.email,
            f"{ld.first_name or ''} {ld.last_name or ''}".strip(),
            ld.company or "",
            ld.title or "",
        )
    console.print(table)

    res = persist_leads(
        leads, icp_id, source="smartprospect", source_label=icp.name
    )
    console.print(
        f":white_check_mark: Import {res['import_id']}: "
        f"{res['count_inserted']} new, {res['count_deduped']} duplicates skipped, {res['count_total']} total"
    )
    if notes:
        console.print(f"[dim]{notes}[/dim]")


# ---- campaign ----

@campaign_app.command("launch")
def campaign_launch(
    icp_id: int,
    inbox: List[int] = typer.Option(..., "--inbox", help="Local inbox id (repeatable)"),
    name: Optional[str] = typer.Option(None, "--name"),
    regenerate_copy: bool = typer.Option(False, "--regenerate-copy"),
    no_start: bool = typer.Option(False, "--no-start", help="Build the campaign in Smartlead but leave it in DRAFT — operator launches manually"),
) -> None:
    from outbound.campaigns.builder import launch_campaign

    res = asyncio.run(
        launch_campaign(
            icp_id=icp_id,
            inbox_ids=inbox,
            campaign_name=name,
            regenerate_copy=regenerate_copy,
            start=not no_start,
        )
    )
    icon = ":rocket:" if not no_start else ":memo:"
    verb = "launched" if not no_start else "staged (DRAFT — not started)"
    console.print(f"{icon} Campaign {verb}")
    console.print(json.dumps({k: v for k, v in res.items() if k != "sequence_steps"}, indent=2))


# ---- webhook ----

@webhook_app.command("serve")
def webhook_serve() -> None:
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        "outbound.webhook.app:app",
        host=settings.webhook_host,
        port=settings.webhook_port,
        log_level="info",
    )


# ---- scheduler ----

@scheduler_app.command("run")
def scheduler_run() -> None:
    from outbound.scheduler.jobs import run_forever

    asyncio.run(run_forever())


# ---- replies ----

@replies_app.command("tail")
def replies_tail(limit: int = 20) -> None:
    with connect() as conn:
        rows = conn.execute(
            "SELECT created_at, smartlead_lead_id, category, confidence, action FROM replies_processed "
            "ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    table = Table("when", "lead", "category", "conf", "action")
    for r in rows:
        table.add_row(
            r["created_at"], str(r["smartlead_lead_id"]),
            r["category"], f"{r['confidence']:.2f}" if r["confidence"] else "-",
            r["action"],
        )
    console.print(table)


if __name__ == "__main__":
    app()
