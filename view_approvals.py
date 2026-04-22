"""
view_approvals.py
=================
Display approval history from Logs/approvals.json using a rich table.

Usage:
  python view_approvals.py                  # last 20 entries
  python view_approvals.py --last 7         # last 7 days
  python view_approvals.py --status approved
  python view_approvals.py --status pending
  python view_approvals.py --status rejected
  python view_approvals.py --status expired
  python view_approvals.py --last 30 --status executed
"""

import os
import json
import argparse
from pathlib import Path
from datetime import datetime, timedelta

try:
    from rich.console import Console
    from rich.table import Table
    from rich.text import Text
    from rich import box
except ImportError:
    print("ERROR: rich not installed. Run: pip install rich")
    raise SystemExit(1)

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
VAULT_PATH    = Path(os.getenv("VAULT_PATH",
                     "D:/Digital_FTEs/Silver Tier/AI_Employee_Vault"))
APPROVALS_LOG = VAULT_PATH / "Logs" / "approvals.json"

console = Console()

# ---------------------------------------------------------------------------
# Status → colour mapping
# ---------------------------------------------------------------------------
STATUS_STYLE = {
    "pending":          "yellow",
    "executed":         "green",
    "execution_failed": "red",
    "rejected":         "red",
    "expired":          "dark_orange",
    "blocked":          "bold red",
    "rate_limited":     "orange1",
}

def _style(status: str) -> Text:
    style = STATUS_STYLE.get(status.lower(), "white")
    return Text(status, style=style)

# ---------------------------------------------------------------------------
# Load & filter
# ---------------------------------------------------------------------------
def load_entries(days: int | None, status: str | None) -> list[dict]:
    if not APPROVALS_LOG.exists():
        console.print(f"[yellow]No approvals log found at: {APPROVALS_LOG}[/]")
        return []

    try:
        entries = json.loads(APPROVALS_LOG.read_text(encoding="utf-8"))
    except Exception as e:
        console.print(f"[red]Error reading approvals log: {e}[/]")
        return []

    # Filter by days
    if days is not None:
        cutoff = datetime.utcnow() - timedelta(days=days)
        filtered = []
        for e in entries:
            try:
                ts = datetime.fromisoformat(e.get("timestamp", "").replace("Z", ""))
                if ts >= cutoff:
                    filtered.append(e)
            except ValueError:
                filtered.append(e)  # keep entries with unparseable timestamps
        entries = filtered

    # Filter by status
    if status:
        entries = [e for e in entries
                   if e.get("status", "").lower() == status.lower()]

    return entries

# ---------------------------------------------------------------------------
# Display
# ---------------------------------------------------------------------------
def show_table(entries: list[dict], limit: int = 20):
    if not entries:
        console.print("[yellow]No entries match the filter.[/]")
        return

    entries = entries[-limit:]  # most recent N

    table = Table(
        title=f"Approval History (showing {len(entries)} entries)",
        box=box.ROUNDED,
        show_header=True,
        header_style="bold cyan",
        expand=True,
    )

    table.add_column("Timestamp",   style="dim",        min_width=19, max_width=19)
    table.add_column("Action",      style="cyan",       min_width=14, max_width=18)
    table.add_column("Status",      min_width=12, max_width=16)
    table.add_column("Approved By", style="dim",        min_width=10, max_width=14)
    table.add_column("Details",     min_width=20)
    table.add_column("Result",      min_width=20)

    for e in entries:
        ts = e.get("timestamp", "")[:19].replace("T", " ")
        action = e.get("action_type", "-")
        status = e.get("status", "-")
        approved_by = e.get("approved_by") or "-"
        dry = " [DRY]" if e.get("dry_run") else ""

        # Build details from inner fm
        fm = e.get("details", {}) or {}
        if isinstance(fm, dict):
            to = fm.get("to") or fm.get("contact") or fm.get("subject") or ""
            details_str = to[:40] if to else str(fm)[:40]
        else:
            details_str = str(fm)[:40]

        result = str(e.get("execution_result", "-") or "-")[:60]

        table.add_row(
            ts,
            action,
            _style(status),
            approved_by,
            details_str + dry,
            result,
        )

    console.print(table)

    # Summary line
    from collections import Counter
    counts = Counter(e.get("status", "?") for e in entries)
    parts = [f"[{STATUS_STYLE.get(s,'white')}]{s}: {n}[/]"
             for s, n in sorted(counts.items())]
    console.print("  Summary: " + "  |  ".join(parts))
    console.print()

# ---------------------------------------------------------------------------
# Stats view
# ---------------------------------------------------------------------------
def show_stats(all_entries: list[dict]):
    from collections import Counter
    if not all_entries:
        return

    console.rule("[bold cyan]Approval Statistics[/]")

    by_action = Counter(e.get("action_type", "?") for e in all_entries)
    by_status = Counter(e.get("status", "?") for e in all_entries)

    stats = Table(box=box.SIMPLE)
    stats.add_column("Metric", style="bold")
    stats.add_column("Value")
    stats.add_row("Total entries", str(len(all_entries)))
    stats.add_row("", "")
    for action, count in sorted(by_action.items()):
        stats.add_row(f"  {action}", str(count))
    stats.add_row("", "")
    for status, count in sorted(by_status.items()):
        style = STATUS_STYLE.get(status, "white")
        stats.add_row(f"  {status}", Text(str(count), style=style))

    console.print(stats)

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(
        description="View approval history from Logs/approvals.json"
    )
    parser.add_argument("--last",   type=int, default=None,
                        help="Filter to last N days (e.g. --last 7)")
    parser.add_argument("--status", type=str, default=None,
                        help="Filter by status: approved/rejected/expired/executed/pending")
    parser.add_argument("--limit",  type=int, default=20,
                        help="Max rows to show (default 20)")
    parser.add_argument("--stats",  action="store_true",
                        help="Show statistics summary")
    parser.add_argument("--vault",  default=str(VAULT_PATH),
                        help="Path to vault")
    args = parser.parse_args()

    # Override module-level path with user-supplied vault
    vault = Path(args.vault)
    log   = vault / "Logs" / "approvals.json"

    console.rule("[bold cyan]AI Employee — Approval History[/]")
    console.print(f"  Log: [dim]{log}[/]")
    if args.last:
        console.print(f"  Filter: last [cyan]{args.last}[/] day(s)")
    if args.status:
        console.print(f"  Status: [cyan]{args.status}[/]")
    console.print()

    def _load(days, status):
        if not log.exists():
            console.print(f"[yellow]No approvals log found at: {log}[/]")
            return []
        try:
            data = json.loads(log.read_text(encoding="utf-8"))
        except Exception as e:
            console.print(f"[red]Error reading log: {e}[/]")
            return []
        if days is not None:
            from datetime import datetime, timedelta
            cutoff = datetime.utcnow() - timedelta(days=days)
            filtered = []
            for e in data:
                try:
                    ts = datetime.fromisoformat(e.get("timestamp","").replace("Z",""))
                    if ts >= cutoff:
                        filtered.append(e)
                except ValueError:
                    filtered.append(e)
            data = filtered
        if status:
            data = [e for e in data if e.get("status","").lower() == status.lower()]
        return data

    entries = _load(args.last, args.status)
    show_table(entries, limit=args.limit)

    if args.stats:
        show_stats(_load(None, None))


if __name__ == "__main__":
    main()
