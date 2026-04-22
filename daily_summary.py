"""
daily_summary.py
================
Generate a daily activity summary for the AI Employee.
Reads all Logs/ files and produces a markdown report in
AI_Employee_Vault/Reports/YYYY-MM-DD_summary.md.
Also updates the Dashboard.md with yesterday's headline stats.

Usage:
  python daily_summary.py              # summarise yesterday
  python daily_summary.py --today      # summarise today so far
  python daily_summary.py --date 2026-02-18
"""

import os
import sys
import re
import json
import argparse
import logging
import logging.handlers
from pathlib import Path
from datetime import datetime, timedelta, timezone
from collections import Counter
from dotenv import load_dotenv

load_dotenv()

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
BASE_DIR   = Path(os.getenv("BASE_DIR",  "D:/Digital_FTEs/Silver Tier"))
VAULT_PATH = Path(os.getenv("VAULT_PATH", "D:/Digital_FTEs/Silver Tier/AI_Employee_Vault"))
LOGS_DIR   = VAULT_PATH / "Logs"
REPORTS_DIR = VAULT_PATH / "Reports"
DASHBOARD   = VAULT_PATH / "Dashboard.md"

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
LOGS_DIR.mkdir(parents=True, exist_ok=True)
REPORTS_DIR.mkdir(parents=True, exist_ok=True)

_stdout = (
    open(sys.stdout.fileno(), "w", encoding="utf-8", closefd=False, errors="replace")
    if sys.platform == "win32" else sys.stdout
)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | daily_summary | %(message)s",
    handlers=[
        logging.StreamHandler(_stdout),
        logging.handlers.RotatingFileHandler(
            LOGS_DIR / "daily_summary.log",
            maxBytes=500_000, backupCount=5, encoding="utf-8"
        ),
    ],
)
log = logging.getLogger("daily_summary")

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _load_json(path: Path) -> list | dict:
    if not path.exists():
        return []
    try:
        return json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except Exception as e:
        log.warning(f"Could not read {path.name}: {e}")
        return []

def _in_window(ts_str: str, start: datetime, end: datetime) -> bool:
    """Return True if the ISO timestamp string falls within [start, end)."""
    if not ts_str:
        return False
    try:
        ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return start <= ts < end
    except ValueError:
        return False

# ---------------------------------------------------------------------------
# Data collectors
# ---------------------------------------------------------------------------
def collect_emails(start: datetime, end: datetime) -> dict:
    """Stats from Logs/processed_emails.json."""
    raw = _load_json(LOGS_DIR / "processed_emails.json")
    if isinstance(raw, dict):
        raw = list(raw.values())
    items = [e for e in raw if isinstance(e, dict) and _in_window(e.get("timestamp", e.get("date", "")), start, end)]
    priorities = Counter(e.get("priority", "normal") for e in items)
    return {
        "total":    len(items),
        "high":     priorities.get("high", 0),
        "normal":   priorities.get("normal", 0) + priorities.get("low", 0),
    }

def collect_approvals(start: datetime, end: datetime) -> dict:
    """Stats from Logs/approvals.json."""
    raw = _load_json(LOGS_DIR / "approvals.json")
    items = [e for e in raw if isinstance(e, dict) and _in_window(e.get("timestamp", ""), start, end)]
    by_status = Counter(e.get("status", "?") for e in items)
    by_action = Counter(e.get("action_type", "?") for e in items)
    return {
        "total":    len(items),
        "executed": by_status.get("executed", 0),
        "rejected": by_status.get("rejected", 0),
        "expired":  by_status.get("expired",  0),
        "pending":  by_status.get("pending",  0),
        "by_action": dict(by_action),
    }

def collect_linkedin(start: datetime, end: datetime) -> dict:
    """Stats from Logs/linkedin_posts.json."""
    raw = _load_json(LOGS_DIR / "linkedin_posts.json")
    items = [e for e in raw if isinstance(e, dict) and _in_window(e.get("timestamp", ""), start, end)]
    live    = sum(1 for e in items if not e.get("dry_run"))
    dry_run = sum(1 for e in items if e.get("dry_run"))
    success = sum(1 for e in items if e.get("status") in ("posted", "success", "live"))
    return {"total": len(items), "live": live, "dry_run": dry_run, "success": success}

def collect_whatsapp(start: datetime, end: datetime) -> dict:
    """Stats from Logs/processed_whatsapp.json."""
    raw = _load_json(LOGS_DIR / "processed_whatsapp.json")
    if isinstance(raw, dict):
        raw = list(raw.values())
    items = [e for e in raw if isinstance(e, dict) and _in_window(e.get("timestamp", ""), start, end)]
    return {"total": len(items)}

def collect_health(start: datetime, end: datetime) -> dict:
    """Latest health check result within window."""
    raw = _load_json(LOGS_DIR / "health.json")
    window_entries = [
        e for e in raw if isinstance(e, dict) and _in_window(e.get("timestamp", ""), start, end)
    ]
    if not window_entries:
        return {"checks": 0, "failures": 0}
    failures = sum(1 for e in window_entries if e.get("summary") != "all_ok")
    return {"checks": len(window_entries), "failures": failures}

def collect_emails_sent(start: datetime, end: datetime) -> dict:
    """Stats from Logs/emails_sent.json."""
    raw = _load_json(LOGS_DIR / "emails_sent.json")
    items = [e for e in raw if isinstance(e, dict) and _in_window(e.get("timestamp", ""), start, end)]
    return {"total": len(items)}

# ---------------------------------------------------------------------------
# Report builder
# ---------------------------------------------------------------------------
def build_report(target_date: datetime.date, today_mode: bool = False) -> str:
    """Return full markdown report as string."""
    tz = timezone.utc
    if today_mode:
        start = datetime.combine(target_date, datetime.min.time()).replace(tzinfo=tz)
        end   = datetime.now(tz)
        period_label = f"Today so far ({target_date})"
    else:
        start = datetime.combine(target_date, datetime.min.time()).replace(tzinfo=tz)
        end   = start + timedelta(days=1)
        period_label = str(target_date)

    log.info(f"Collecting data for {start.isoformat()} -> {end.isoformat()}")

    emails       = collect_emails(start, end)
    approvals    = collect_approvals(start, end)
    linkedin     = collect_linkedin(start, end)
    whatsapp     = collect_whatsapp(start, end)
    health       = collect_health(start, end)
    emails_sent  = collect_emails_sent(start, end)

    generated_at = datetime.now(tz).strftime("%Y-%m-%d %H:%M UTC")

    lines = [
        f"# Daily Summary — {period_label}",
        f"",
        f"> Generated: {generated_at}",
        f"",
        f"---",
        f"",
        f"## Email Activity",
        f"",
        f"| Metric | Count |",
        f"|--------|-------|",
        f"| Emails processed (inbox scan) | {emails['total']} |",
        f"| High priority flagged | {emails['high']} |",
        f"| Normal / Low priority | {emails['normal']} |",
        f"| Emails sent (via MCP) | {emails_sent['total']} |",
        f"",
        f"---",
        f"",
        f"## Approval Activity",
        f"",
        f"| Status | Count |",
        f"|--------|-------|",
        f"| Total approval requests | {approvals['total']} |",
        f"| Executed (approved + ran) | {approvals['executed']} |",
        f"| Rejected by owner | {approvals['rejected']} |",
        f"| Expired (no response) | {approvals['expired']} |",
        f"| Still pending | {approvals['pending']} |",
        f"",
    ]

    if approvals["by_action"]:
        lines += [
            f"### By Action Type",
            f"",
            f"| Action | Count |",
            f"|--------|-------|",
        ]
        for action, count in sorted(approvals["by_action"].items()):
            lines.append(f"| {action} | {count} |")
        lines.append("")

    lines += [
        f"---",
        f"",
        f"## LinkedIn Activity",
        f"",
        f"| Metric | Count |",
        f"|--------|-------|",
        f"| Posts attempted | {linkedin['total']} |",
        f"| Live posts | {linkedin['live']} |",
        f"| Dry-run posts | {linkedin['dry_run']} |",
        f"| Successful | {linkedin['success']} |",
        f"",
        f"---",
        f"",
        f"## WhatsApp Activity",
        f"",
        f"| Metric | Count |",
        f"|--------|-------|",
        f"| Messages processed | {whatsapp['total']} |",
        f"",
        f"---",
        f"",
        f"## System Health",
        f"",
        f"| Metric | Value |",
        f"|--------|-------|",
        f"| Health checks run | {health['checks']} |",
        f"| Checks with failures | {health['failures']} |",
        f"| Overall | {'OK' if health['failures'] == 0 else 'DEGRADED'} |",
        f"",
        f"---",
        f"",
        f"> Auto-generated by `daily_summary.py`",
    ]

    return "\n".join(lines)

# ---------------------------------------------------------------------------
# Dashboard update
# ---------------------------------------------------------------------------
DASHBOARD_SECTION = "## Last Daily Summary"

def update_dashboard(report_path: Path, headline: str) -> None:
    """Inject a brief summary block into Dashboard.md."""
    if not DASHBOARD.exists():
        log.warning("Dashboard.md not found — skipping update.")
        return

    content = DASHBOARD.read_text(encoding="utf-8", errors="replace")
    block = (
        f"{DASHBOARD_SECTION}\n\n"
        f"- **Date:** {headline}\n"
        f"- **Report:** [{report_path.name}](Reports/{report_path.name})\n"
        f"- **Generated:** {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}\n"
    )

    if DASHBOARD_SECTION in content:
        # Replace existing section up to next `---` or end
        content = re.sub(
            rf"{re.escape(DASHBOARD_SECTION)}.*?(?=\n---|\Z)",
            block,
            content,
            flags=re.DOTALL,
        )
    else:
        # Append before final quote block if present, otherwise at end
        if "> **Bottom line:**" in content:
            content = content.replace("> **Bottom line:**", f"{block}\n---\n\n> **Bottom line:**")
        else:
            content = content.rstrip() + f"\n\n---\n\n{block}\n"

    DASHBOARD.write_text(content, encoding="utf-8")
    log.info(f"Dashboard.md updated with summary link.")

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description="AI Employee daily summary generator")
    parser.add_argument("--date",  type=str, help="Date to summarise (YYYY-MM-DD), default: yesterday")
    parser.add_argument("--today", action="store_true", help="Summarise today so far")
    parser.add_argument("--no-dashboard", action="store_true", help="Skip Dashboard.md update")
    args = parser.parse_args()

    if args.today:
        target_date = datetime.utcnow().date()
        today_mode  = True
    elif args.date:
        target_date = datetime.strptime(args.date, "%Y-%m-%d").date()
        today_mode  = False
    else:
        target_date = (datetime.utcnow() - timedelta(days=1)).date()
        today_mode  = False

    log.info(f"Generating summary for {target_date} (today_mode={today_mode})")

    report_text = build_report(target_date, today_mode=today_mode)

    # Write report file
    report_name = f"{target_date}_summary.md"
    report_path = REPORTS_DIR / report_name
    report_path.write_text(report_text, encoding="utf-8")
    log.info(f"Report written -> {report_path}")

    # Print to console
    print(report_text)

    # Update dashboard
    if not args.no_dashboard:
        update_dashboard(report_path, str(target_date))


if __name__ == "__main__":
    main()
