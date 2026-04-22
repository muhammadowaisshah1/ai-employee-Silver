"""
health_check.py
===============
Monitor all AI Employee watcher processes.
If any are not running, restart them automatically.
Logs results to Logs/health.json and sends a desktop notification
on critical failure (two consecutive failures for same process).

Usage:
  python health_check.py               # check once and exit
  python health_check.py --loop        # check every 30 minutes forever
  python health_check.py --status      # print status table only, no restart
"""

import os
import sys
import json
import time
import logging
import logging.handlers
import argparse
import subprocess
from pathlib import Path
from datetime import datetime

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
BASE_DIR   = Path(os.getenv("BASE_DIR",  "D:/Digital_FTEs/Silver Tier"))
VAULT_PATH = Path(os.getenv("VAULT_PATH", "D:/Digital_FTEs/Silver Tier/AI_Employee_Vault"))
LOGS_DIR   = VAULT_PATH / "Logs"
HEALTH_LOG = LOGS_DIR / "health.json"

GMAIL_CREDS = os.getenv("GMAIL_CREDS", str(BASE_DIR / "credentials.json"))
GMAIL_TOKEN = os.getenv("GMAIL_TOKEN", str(BASE_DIR / "token.json"))

# Processes to monitor: { display_name: (script_filename, log_filename, extra_env) }
WATCHERS = {
    "orchestrator":     ("orchestrator.py",     "orchestrator.log",     {"GMAIL_CREDS": GMAIL_CREDS, "GMAIL_TOKEN": GMAIL_TOKEN}),
    "gmail_watcher":    ("gmail_watcher.py",    "gmail_watcher.log",    {"GMAIL_CREDS": GMAIL_CREDS, "GMAIL_TOKEN": GMAIL_TOKEN}),
    "whatsapp_watcher": ("whatsapp_watcher.py", "whatsapp_watcher.log", {}),
    "linkedin_watcher": ("linkedin_watcher.py", "linkedin_watcher.log", {}),
    "approval_handler": ("approval_handler.py", "approval_handler.log", {"GMAIL_CREDS": GMAIL_CREDS, "GMAIL_TOKEN": GMAIL_TOKEN}),
}

# How many consecutive failures before sending a critical alert
CRITICAL_THRESHOLD = 2

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
LOGS_DIR.mkdir(parents=True, exist_ok=True)

_stdout = (
    open(sys.stdout.fileno(), "w", encoding="utf-8", closefd=False, errors="replace")
    if sys.platform == "win32" else sys.stdout
)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | health_check | %(message)s",
    handlers=[
        logging.StreamHandler(_stdout),
        logging.handlers.RotatingFileHandler(
            LOGS_DIR / "health_check.log",
            maxBytes=1_000_000, backupCount=3, encoding="utf-8"
        ),
    ],
)
import logging.handlers  # needed after basicConfig for the type reference
log = logging.getLogger("health_check")

# ---------------------------------------------------------------------------
# psutil import (required)
# ---------------------------------------------------------------------------
try:
    import psutil
except ImportError:
    log.error("psutil not installed. Run: pip install psutil")
    raise SystemExit(1)

# ---------------------------------------------------------------------------
# Notification
# ---------------------------------------------------------------------------
def _notify(title: str, message: str) -> None:
    """Send desktop notification using plyer (Windows) or fallback."""
    try:
        from plyer import notification
        notification.notify(title=title, message=message, app_name="AI Employee", timeout=10)
    except Exception:
        # Fallback: Windows balloon tip via PowerShell
        try:
            ps = (
                f'Add-Type -AssemblyName System.Windows.Forms; '
                f'$n = New-Object System.Windows.Forms.NotifyIcon; '
                f'$n.Icon = [System.Drawing.SystemIcons]::Warning; '
                f'$n.Visible = $true; '
                f'$n.ShowBalloonTip(8000, "{title}", "{message}", '
                f'[System.Windows.Forms.ToolTipIcon]::Warning)'
            )
            subprocess.Popen(
                ["powershell", "-WindowStyle", "Hidden", "-Command", ps],
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except Exception as e:
            log.warning(f"Notification failed: {e}")

# ---------------------------------------------------------------------------
# Process detection
# ---------------------------------------------------------------------------
def find_process(script_name: str) -> "psutil.Process | None":
    """Return the first running Python process whose cmdline contains script_name."""
    for proc in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            name = proc.info["name"] or ""
            if name.lower() in ("python.exe", "python", "python3"):
                cmdline = proc.info["cmdline"] or []
                if any(script_name in str(arg) for arg in cmdline):
                    return proc
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    return None

# ---------------------------------------------------------------------------
# Process restart
# ---------------------------------------------------------------------------
def restart_process(name: str, script: str, log_name: str, extra_env: dict) -> int | None:
    """Spawn a detached Python process for the given script. Returns PID or None."""
    env = os.environ.copy()
    env["VAULT_PATH"] = str(VAULT_PATH)
    env.update(extra_env)

    log_file = LOGS_DIR / log_name
    try:
        with open(log_file, "a", encoding="utf-8") as lf:
            lf.write(f"\n--- Restarted by health_check at {datetime.utcnow().isoformat()}Z ---\n")

        with open(log_file, "a", encoding="utf-8") as lf:
            proc = subprocess.Popen(
                [sys.executable, str(BASE_DIR / script)],
                env=env,
                cwd=str(BASE_DIR),
                stdout=lf,
                stderr=lf,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
            )
        log.info(f"Restarted {name} (PID {proc.pid})")
        return proc.pid
    except Exception as e:
        log.error(f"Failed to restart {name}: {e}")
        return None

# ---------------------------------------------------------------------------
# Health log
# ---------------------------------------------------------------------------
def load_health_log() -> list:
    if not HEALTH_LOG.exists():
        return []
    try:
        return json.loads(HEALTH_LOG.read_text(encoding="utf-8"))
    except Exception:
        return []

def save_health_log(entries: list) -> None:
    HEALTH_LOG.write_text(json.dumps(entries, indent=2, ensure_ascii=False), encoding="utf-8")

def append_health_entry(entry: dict) -> None:
    entries = load_health_log()
    entries.append(entry)
    # Keep last 500 entries
    save_health_log(entries[-500:])

# ---------------------------------------------------------------------------
# Consecutive failure tracking (in-memory, resets on each run)
# ---------------------------------------------------------------------------
_failure_counts: dict[str, int] = {}

# ---------------------------------------------------------------------------
# Core check
# ---------------------------------------------------------------------------
def run_check(dry_run: bool = False, status_only: bool = False) -> dict:
    """
    Check all watchers. Restart any that are down (unless status_only).
    Returns a result dict.
    """
    timestamp = datetime.utcnow().isoformat() + "Z"
    results = {}

    for name, (script, log_name, extra_env) in WATCHERS.items():
        proc = find_process(script)
        if proc:
            results[name] = {"status": "running", "pid": proc.pid}
            _failure_counts[name] = 0  # reset failures
            log.info(f"OK     {name} (PID {proc.pid})")
        else:
            _failure_counts[name] = _failure_counts.get(name, 0) + 1
            consecutive = _failure_counts[name]
            log.warning(f"DOWN   {name} (consecutive failures: {consecutive})")

            new_pid = None
            if not status_only and not dry_run:
                new_pid = restart_process(name, script, log_name, extra_env)

            results[name] = {
                "status": "restarted" if new_pid else "down",
                "consecutive_failures": consecutive,
                "new_pid": new_pid,
            }

            # Critical alert
            if consecutive >= CRITICAL_THRESHOLD:
                msg = f"{name} has been down for {consecutive} checks in a row."
                log.critical(f"CRITICAL: {msg}")
                _notify("AI Employee - Critical Failure", msg)

    # Summarise
    all_ok    = all(v["status"] == "running" for v in results.values())
    any_down  = any(v["status"] == "down"    for v in results.values())
    summary   = "all_ok" if all_ok else ("partial_failure" if not any_down else "failure")

    entry = {
        "timestamp": timestamp,
        "summary":   summary,
        "watchers":  results,
    }
    if not status_only:
        append_health_entry(entry)

    return entry

# ---------------------------------------------------------------------------
# Status table (pretty print)
# ---------------------------------------------------------------------------
def print_status(result: dict) -> None:
    try:
        from rich.console import Console
        from rich.table import Table
        from rich import box

        console = Console()
        table = Table(
            title=f"Health Check — {result['timestamp']}",
            box=box.ROUNDED, show_header=True, header_style="bold cyan"
        )
        table.add_column("Watcher",  style="cyan", min_width=20)
        table.add_column("Status",   min_width=12)
        table.add_column("PID / Info", min_width=20)

        STATUS_STYLE = {"running": "green", "restarted": "yellow", "down": "bold red"}
        from rich.text import Text

        for name, info in result["watchers"].items():
            status = info["status"]
            style  = STATUS_STYLE.get(status, "white")
            if status == "running":
                detail = str(info.get("pid", "-"))
            elif status == "restarted":
                detail = f"new PID {info.get('new_pid', '?')}"
            else:
                detail = f"down x{info.get('consecutive_failures', '?')}"
            table.add_row(name, Text(status, style=style), detail)

        console.print(table)
        overall = result["summary"]
        style = "green" if overall == "all_ok" else "bold red"
        console.print(f"  Overall: [{style}]{overall}[/]\n")

    except ImportError:
        # Plain fallback
        print(f"\n{'='*50}")
        print(f"Health Check — {result['timestamp']}")
        print(f"{'='*50}")
        for name, info in result["watchers"].items():
            print(f"  {name:25s}  {info['status']}")
        print(f"  Overall: {result['summary']}\n")

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description="AI Employee health checker")
    parser.add_argument("--loop",    action="store_true", help="Loop every 30 minutes")
    parser.add_argument("--status",  action="store_true", help="Print status only, no restart")
    parser.add_argument("--dry-run", action="store_true", help="Detect but don't restart")
    parser.add_argument("--interval", type=int, default=1800, help="Loop interval in seconds (default 1800)")
    args = parser.parse_args()

    log.info(f"Health check starting (loop={args.loop}, status_only={args.status})")

    while True:
        result = run_check(dry_run=args.dry_run, status_only=args.status)
        print_status(result)

        if not args.loop:
            break

        log.info(f"Next check in {args.interval}s...")
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
