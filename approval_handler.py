"""
approval_handler.py
===================
Human-in-the-Loop (HITL) approval system for the Personal AI Employee.

Watches three vault folders:
  /Pending_Approval  -> new approval requests (created by orchestrator)
  /Approved          -> human moved file here  -> execute action
  /Rejected          -> human moved file here  -> log and archive

Features:
  - Desktop notifications (plyer, cross-platform)
  - Watchdog-based file monitoring (real-time)
  - Security checks before executing approved actions
  - Rate limiting per action type
  - Auto-expiry of stale approval requests (default: 24h)
  - Structured audit log: Logs/approvals.json
  - Dashboard.md auto-update

Usage:
  python approval_handler.py               # dry-run (default, safe)
  python approval_handler.py --live        # execute real actions
  python approval_handler.py --vault PATH  # custom vault
"""

import os
import sys
import time
import json
import shutil
import logging
import subprocess
import re
import platform
from pathlib import Path
from datetime import datetime, timedelta
from dotenv import load_dotenv

load_dotenv()

try:
    from watchdog.observers import Observer
    from watchdog.events import FileSystemEventHandler
except ImportError:
    print("ERROR: watchdog not installed. Run: pip install watchdog")
    sys.exit(1)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
VAULT_PATH        = Path(os.getenv("VAULT_PATH",
                          "D:/Digital_FTEs/Silver Tier/AI_Employee_Vault"))
PROJECT_ROOT      = Path(os.getenv("PROJECT_ROOT",
                          "D:/Digital_FTEs/Silver Tier"))
EMAIL_MCP_SERVER  = PROJECT_ROOT / "mcp-servers/email-mcp/index.js"
GMAIL_CREDENTIALS = os.getenv("GMAIL_CREDS",
                    str(PROJECT_ROOT / "credentials.json"))
GMAIL_TOKEN       = os.getenv("GMAIL_TOKEN",
                    str(PROJECT_ROOT / "token.json"))
LINKEDIN_POSTER        = PROJECT_ROOT / "linkedin_poster.py"
WHATSAPP_SESSION_PATH  = Path(os.getenv("WHATSAPP_SESSION_PATH",
                              str(PROJECT_ROOT / ".whatsapp_session")))
NEEDS_MANUAL           = VAULT_PATH / "Needs_Manual"
DRY_RUN                = os.getenv("DRY_RUN", "true").lower() == "true"

PENDING_APPROVAL  = VAULT_PATH / "Pending_Approval"
APPROVED          = VAULT_PATH / "Approved"
REJECTED          = VAULT_PATH / "Rejected"
DONE_APPROVALS    = VAULT_PATH / "Done" / "Approvals"
DONE_REJECTED_DIR = VAULT_PATH / "Done" / "Rejected"
LOGS              = VAULT_PATH / "Logs"
DASHBOARD         = VAULT_PATH / "Dashboard.md"

APPROVALS_LOG     = LOGS / "approvals.json"
RATE_LIMITS_FILE  = LOGS / "rate_limits.json"

EXPIRY_HOURS      = 24
EXPIRY_CHECK_SECS = 300   # check every 5 minutes

# Rate limits: max actions per time window
RATE_LIMITS = {
    "email_send":     {"max": 10, "window_hours": 1},
    "email_draft":    {"max": 20, "window_hours": 1},
    "linkedin_post":  {"max": 5,  "window_hours": 24},
    "whatsapp_reply": {"max": 20, "window_hours": 1},
}

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
LOGS.mkdir(parents=True, exist_ok=True)
log_file = LOGS / f"approval_handler_{datetime.now().strftime('%Y-%m-%d')}.log"

# Use UTF-8 for stdout on Windows (avoids cp1252 UnicodeEncodeError)
_stdout = open(sys.stdout.fileno(), "w", encoding="utf-8", closefd=False,
               errors="replace") if sys.platform == "win32" else sys.stdout

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(log_file, encoding="utf-8"),
        logging.StreamHandler(_stdout),
    ],
)
logger = logging.getLogger("ApprovalHandler")

# ---------------------------------------------------------------------------
# Folder initialization
# ---------------------------------------------------------------------------
def init_folders():
    for d in [PENDING_APPROVAL, APPROVED, REJECTED,
              DONE_APPROVALS, DONE_REJECTED_DIR, LOGS]:
        d.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# YAML frontmatter parser (no external deps)
# ---------------------------------------------------------------------------
def parse_frontmatter(content: str) -> dict:
    """
    Parse YAML-style frontmatter delimited by --- lines.
    Handles: key: value, key: | (multiline block), lists as strings.
    """
    match = re.match(r"^---\s*\n(.*?)\n---\s*\n?", content, re.DOTALL)
    if not match:
        return {}

    fields: dict = {}
    current_key: str | None = None
    multiline: list[str] = []
    in_multiline = False

    for line in match.group(1).splitlines():
        # Continuation of a multiline block
        if in_multiline:
            if re.match(r"^\S", line) and ":" in line:
                # New key starts -> flush multiline
                fields[current_key] = "\n".join(multiline).strip()
                multiline = []
                in_multiline = False
            else:
                multiline.append(line.strip())
                continue

        kv = re.match(r"^([\w][\w_-]*)\s*:\s*(.*)", line)
        if kv:
            current_key = kv.group(1).lower()
            value = kv.group(2).strip()
            if value == "|":
                in_multiline = True
                multiline = []
            elif value in ("[]", ""):
                fields[current_key] = []
            else:
                fields[current_key] = value

    if in_multiline and multiline:
        fields[current_key] = "\n".join(multiline).strip()

    return fields

# ---------------------------------------------------------------------------
# Desktop notifications (PART 7 — OS-specific)
# ---------------------------------------------------------------------------
def send_notification(title: str, message: str):
    """Cross-platform desktop notification."""
    system = platform.system()
    short_msg = message[:200]

    # Windows: plyer (no buttons)
    if system == "Windows":
        try:
            from plyer import notification as _n
            _n.notify(
                title=title,
                message=short_msg,
                app_name="AI Employee",
                timeout=10,
            )
            logger.info(f"[NOTIFY] {title}: {short_msg[:60]}")
            return
        except Exception as e:
            logger.warning(f"plyer notification failed: {e}")

    # Linux: notify-send (supports actions)
    elif system == "Linux":
        try:
            subprocess.Popen(
                ["notify-send", "-u", "normal", "-t", "10000", title, short_msg],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            return
        except FileNotFoundError:
            pass
        try:
            from plyer import notification as _n
            _n.notify(title=title, message=short_msg, timeout=10)
            return
        except Exception:
            pass

    # macOS: osascript dialog
    elif system == "Darwin":
        try:
            script = (f'display notification "{short_msg}" '
                      f'with title "{title}" sound name "Glass"')
            subprocess.Popen(["osascript", "-e", script],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        except Exception:
            pass

    # Fallback: terminal banner
    print(f"\n{'='*60}")
    print(f"  APPROVAL REQUIRED: {title}")
    print(f"  {short_msg}")
    print(f"{'='*60}\n")

# ---------------------------------------------------------------------------
# Approval audit log
# ---------------------------------------------------------------------------
def log_approval(entry: dict):
    """Append entry to Logs/approvals.json."""
    entries: list = []
    if APPROVALS_LOG.exists():
        try:
            entries = json.loads(APPROVALS_LOG.read_text(encoding="utf-8"))
        except Exception:
            entries = []
    entries.append(entry)
    APPROVALS_LOG.write_text(json.dumps(entries, indent=2), encoding="utf-8")

# ---------------------------------------------------------------------------
# Rate limiting (PART 9)
# ---------------------------------------------------------------------------
def check_rate_limit(action: str) -> tuple[bool, str]:
    """
    Returns (allowed, reason).
    Checks against RATE_LIMITS and persists counts in Logs/rate_limits.json.
    """
    limits = RATE_LIMITS.get(action)
    if not limits:
        return True, "OK"

    rl: dict = {}
    if RATE_LIMITS_FILE.exists():
        try:
            rl = json.loads(RATE_LIMITS_FILE.read_text(encoding="utf-8"))
        except Exception:
            rl = {}

    now = datetime.utcnow()
    entry = rl.get(action, {
        "count": 0,
        "window_start": now.isoformat() + "Z"
    })

    ws = datetime.fromisoformat(entry["window_start"].replace("Z", ""))
    window_secs = limits["window_hours"] * 3600

    if (now - ws).total_seconds() >= window_secs:
        # Reset window
        entry = {"count": 0, "window_start": now.isoformat() + "Z"}

    if entry["count"] >= limits["max"]:
        return False, (
            f"Rate limit: {action} — {entry['count']}/{limits['max']} "
            f"in {limits['window_hours']}h window. Try again later."
        )

    entry["count"] += 1
    rl[action] = entry
    RATE_LIMITS_FILE.write_text(json.dumps(rl, indent=2), encoding="utf-8")
    return True, "OK"

# ---------------------------------------------------------------------------
# Security checks (PART 9)
# ---------------------------------------------------------------------------
def security_check(fm: dict, file_path: Path) -> tuple[bool, str]:
    """
    Validate approval file before execution.
    Returns (pass, reason).
    """
    now = datetime.utcnow()

    # 1. created timestamp must be in the past (detect backdating)
    created_str = fm.get("created", "")
    created: datetime | None = None
    if created_str:
        try:
            created = datetime.fromisoformat(created_str.replace("Z", ""))
            if created > now + timedelta(minutes=5):
                return False, f"created timestamp is in the future: {created_str}"
        except ValueError:
            pass

    # 2. expires must not be extended beyond 48h from creation
    expires_str = fm.get("expires", "")
    if expires_str and created:
        try:
            expires = datetime.fromisoformat(expires_str.replace("Z", ""))
            if (expires - created).total_seconds() > 48 * 3600:
                return False, "expires extended beyond 48h limit"
        except ValueError:
            pass

    # 3. status must still be 'pending'
    status = fm.get("status", "pending")
    if status != "pending":
        return False, f"status is not pending: {status}"

    # 4. Email: validate address format and recipient count
    action = fm.get("action", "")
    if "email" in action:
        to = fm.get("to", "")
        if to and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", to):
            return False, f"invalid email address: {to}"
        if to and to.count(",") >= 19:
            return False, "too many recipients (>20)"

    # 5. LinkedIn: flag external links (basic phishing check)
    if action == "linkedin_post":
        content = fm.get("content", "")
        suspicious_patterns = [r"bit\.ly/", r"tinyurl\.com/", r"goo\.gl/"]
        for pat in suspicious_patterns:
            if re.search(pat, content):
                return False, f"suspicious shortened URL in content: {pat}"

    return True, "OK"

# ---------------------------------------------------------------------------
# Email MCP caller
# ---------------------------------------------------------------------------
_MCP_INIT = (
    '{"jsonrpc":"2.0","id":1,"method":"initialize",'
    '"params":{"protocolVersion":"2024-11-05","capabilities":{},'
    '"clientInfo":{"name":"approval-handler","version":"1.0"}}}\n'
    '{"jsonrpc":"2.0","method":"notifications/initialized"}\n'
)

def _call_email_mcp(tool: str, arguments: dict) -> dict:
    """Call email MCP server via subprocess."""
    if not EMAIL_MCP_SERVER.exists():
        return {"success": False, "error": f"MCP server not found: {EMAIL_MCP_SERVER}"}

    tool_req = json.dumps({
        "jsonrpc": "2.0", "id": 2, "method": "tools/call",
        "params": {"name": tool, "arguments": arguments}
    }) + "\n"

    try:
        r = subprocess.run(
            ["node", str(EMAIL_MCP_SERVER)],
            input=_MCP_INIT + tool_req,
            capture_output=True, text=True,
            encoding="utf-8", errors="replace",
            timeout=30,
            env={**os.environ,
                 "GMAIL_CREDENTIALS": GMAIL_CREDENTIALS,
                 "GMAIL_TOKEN": GMAIL_TOKEN},
        )
        if not r.stdout:
            return {"success": False,
                    "error": f"No output from MCP. stderr: {r.stderr[:200]}"}

        for line in r.stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
                if msg.get("id") == 2 and "result" in msg:
                    resp = msg["result"]
                    if resp.get("isError"):
                        text = resp.get("content", [{}])[0].get("text", "Error")
                        return {"success": False, "error": text}
                    raw = resp.get("content", [{}])[0].get("text", "{}")
                    try:
                        data = json.loads(raw)
                    except Exception:
                        data = {"text": raw}
                    return {"success": True, "data": data}
            except json.JSONDecodeError:
                continue

        return {"success": False, "error": "No tool response in stdout"}
    except subprocess.TimeoutExpired:
        return {"success": False, "error": "Email MCP timed out (30s)"}
    except Exception as e:
        return {"success": False, "error": str(e)}

# ---------------------------------------------------------------------------
# Action executors
# ---------------------------------------------------------------------------
def _exec_email_send(fm: dict) -> dict:
    args = {"to": fm.get("to",""), "subject": fm.get("subject",""),
            "body": fm.get("body","")}
    if not args["to"] or not args["subject"]:
        return {"success": False, "error": "Missing to/subject"}
    if DRY_RUN:
        logger.info(f"[DRY RUN] send_email to={args['to']}")
        return {"success": True, "data": {"dry_run": True, "to": args["to"]}}
    return _call_email_mcp("send_email", args)

def _exec_email_draft(fm: dict) -> dict:
    args = {"to": fm.get("to",""), "subject": fm.get("subject",""),
            "body": fm.get("body","")}
    if not args["to"] or not args["subject"]:
        return {"success": False, "error": "Missing to/subject"}
    if DRY_RUN:
        logger.info(f"[DRY RUN] draft_email to={args['to']}")
        return {"success": True, "data": {"dry_run": True, "to": args["to"]}}
    return _call_email_mcp("draft_email", args)

def _exec_linkedin_post(fm: dict) -> dict:
    content = fm.get("content", "")
    if not content:
        return {"success": False, "error": "Missing 'content'"}
    if DRY_RUN:
        logger.info(f"[DRY RUN] linkedin_post: {content[:60]}...")
        return {"success": True, "data": {"dry_run": True}}
    if not LINKEDIN_POSTER.exists():
        return {"success": False, "error": f"linkedin_poster.py not found: {LINKEDIN_POSTER}"}
    try:
        r = subprocess.run(
            ["python", str(LINKEDIN_POSTER), "--live"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=60, cwd=str(PROJECT_ROOT)
        )
        ok = r.returncode == 0
        return {"success": ok,
                "data": {"stdout": r.stdout[:300]},
                "error": r.stderr[:200] if not ok else None}
    except Exception as e:
        return {"success": False, "error": str(e)}

def _exec_whatsapp_reply(fm: dict) -> dict:
    """
    Send a WhatsApp message via Playwright (persistent WhatsApp Web session).

    Fallback: if the session is expired or the contact is not found, writes
    a manual-action file to Needs_Manual/ so the user can send from their phone.
    """
    contact = fm.get("contact", "").strip()
    message = fm.get("message", "").strip()

    if not contact or not message:
        return {"success": False, "error": "Missing 'contact' or 'message' in approval file."}

    if DRY_RUN:
        logger.info(f"[DRY RUN] whatsapp_reply to={contact}: {message[:80]}")
        return {"success": True, "data": {"dry_run": True, "contact": contact}}

    # --- Live mode: Playwright automation ---
    try:
        from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout
    except ImportError:
        return _whatsapp_manual_fallback(contact, message,
                                         "playwright not installed — run: pip install playwright")

    if not WHATSAPP_SESSION_PATH.exists():
        return _whatsapp_manual_fallback(contact, message,
                                         "WhatsApp session not found — run whatsapp_setup.py first")

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch_persistent_context(
                str(WHATSAPP_SESSION_PATH),
                headless=True,
                args=["--no-sandbox", "--disable-dev-shm-usage"],
            )
            page = browser.pages[0] if browser.pages else browser.new_page()

            # Navigate to WhatsApp Web and wait for the chat list
            page.goto("https://web.whatsapp.com", wait_until="domcontentloaded")
            try:
                page.wait_for_selector('[data-testid="chat-list"]', timeout=20_000)
            except PWTimeout:
                browser.close()
                return _whatsapp_manual_fallback(
                    contact, message,
                    "WhatsApp Web did not load — session may have expired. "
                    "Run whatsapp_setup.py to refresh."
                )

            # Search for the contact using the search box
            search_box = page.locator('[data-testid="chat-list-search"]')
            if not search_box.count():
                search_box = page.locator('div[title="Search input textbox"]')
            search_box.first.click()
            search_box.first.type(contact, delay=50)
            page.wait_for_timeout(1500)

            # Click the first matching result
            first_result = page.locator('[data-testid="cell-frame-container"]').first
            if not first_result.count():
                browser.close()
                return _whatsapp_manual_fallback(
                    contact, message,
                    f"Contact '{contact}' not found in WhatsApp."
                )
            first_result.click()
            page.wait_for_timeout(1000)

            # Type and send the message
            msg_box = page.locator('[data-testid="conversation-compose-box-input"]')
            if not msg_box.count():
                msg_box = page.locator('div[title="Type a message"]')
            msg_box.first.click()
            msg_box.first.type(message, delay=30)
            page.keyboard.press("Enter")
            page.wait_for_timeout(1500)

            browser.close()
            logger.info(f"WhatsApp message sent to '{contact}'")
            return {"success": True, "data": {"contact": contact, "message_preview": message[:80]}}

    except PWTimeout as e:
        return _whatsapp_manual_fallback(contact, message, f"Playwright timeout: {e}")
    except Exception as e:
        return _whatsapp_manual_fallback(contact, message, str(e))


def _whatsapp_manual_fallback(contact: str, message: str, reason: str) -> dict:
    """
    Write a Needs_Manual/ file so the user can send the WhatsApp message themselves.
    Returns a partial-success result so the orchestrator archives the task normally.
    """
    NEEDS_MANUAL.mkdir(parents=True, exist_ok=True)
    stamp    = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = NEEDS_MANUAL / f"MANUAL_whatsapp_{stamp}.md"
    content  = (
        f"---\ntype: manual_action\naction: whatsapp_reply\n"
        f"contact: {contact}\ncreated: {datetime.now().isoformat()}\n"
        f"reason: {reason}\n---\n\n"
        f"# Manual WhatsApp Reply Required\n\n"
        f"**To:** {contact}\n\n"
        f"**Message:**\n\n{message}\n\n"
        f"**Why manual?** {reason}\n\n"
        f"Please send the message above from your phone and then delete this file."
    )
    try:
        out_path.write_text(content, encoding="utf-8")
        logger.warning(
            f"WhatsApp automation failed ({reason}). "
            f"Manual action file created: {out_path.name}"
        )
    except Exception as e:
        logger.error(f"Could not write manual fallback file: {e}")
    return {
        "success": False,
        "data": {"manual_file": str(out_path)},
        "error": f"Automation failed — manual reply needed. Reason: {reason}",
    }

EXECUTORS = {
    "email_send":     _exec_email_send,
    "email_draft":    _exec_email_draft,
    "linkedin_post":  _exec_linkedin_post,
    "whatsapp_reply": _exec_whatsapp_reply,
}

# ---------------------------------------------------------------------------
# Dashboard updater (PART 10)
# ---------------------------------------------------------------------------
def update_dashboard():
    """Update Pending Approvals section in Dashboard.md."""
    if not DASHBOARD.exists():
        return
    try:
        content = DASHBOARD.read_text(encoding="utf-8", errors="replace")
        pending = sorted(PENDING_APPROVAL.glob("*.md"))

        if pending:
            lines = [f"## Pending Approvals ({len(pending)} waiting)"]
            for f in pending[:5]:
                try:
                    fm = parse_frontmatter(f.read_text(encoding="utf-8"))
                    action = fm.get("action", "unknown").upper()
                    detail = (fm.get("to") or fm.get("contact")
                              or fm.get("subject") or f.stem)
                    lines.append(f"- [{action}] {detail}")
                except Exception:
                    lines.append(f"- {f.stem}")
            if len(pending) > 5:
                lines.append(f"- ... and {len(pending) - 5} more")
            lines.append("\nFolder: AI_Employee_Vault/Pending_Approval/")
        else:
            lines = ["## Pending Approvals\n- (none)"]

        new_section = "\n".join(lines)

        if "## Pending Approval" in content:
            content = re.sub(
                r"## Pending Approval.*?(?=\n## |\Z)",
                new_section + "\n\n",
                content, flags=re.DOTALL
            )
        else:
            content = content.rstrip() + "\n\n" + new_section + "\n"

        DASHBOARD.write_text(content, encoding="utf-8")
    except Exception as e:
        logger.error(f"Dashboard update failed: {e}")

# ---------------------------------------------------------------------------
# Archive helper
# ---------------------------------------------------------------------------
def _archive(src: Path, dest_dir: Path, prefix: str = ""):
    """Move file to archive dir, prepending timestamp."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S_")
    dest = dest_dir / f"{prefix}{ts}{src.name}"
    try:
        shutil.move(str(src), str(dest))
        logger.info(f"Archived: {src.name} -> {dest.name}")
    except Exception as e:
        logger.error(f"Archive error: {e}")

# ---------------------------------------------------------------------------
# Core event handlers
# ---------------------------------------------------------------------------
_seen_pending:  set[str] = set()
_seen_approved: set[str] = set()
_seen_rejected: set[str] = set()

def _enrich_approval_metadata(fm: dict, body: str) -> dict:
    """
    Task-based approval files (from plan_builder) carry type=approval_request
    but no action/to/contact/subject. Derive sensible values for the notification
    from the task_file name and the body's Source/Objective lines.
    """
    # If action is already present and concrete, nothing to do
    if fm.get("action") and fm.get("action") != "unknown":
        return fm

    task_file = fm.get("task_file", "")
    tf_lower  = task_file.lower()

    # Guess action from task_file hostname segment
    guess = "unknown"
    if "gmail.com" in tf_lower or "mail." in tf_lower:
        guess = "email_reply"
    elif "linkedin.com" in tf_lower:
        guess = "linkedin_action"
    elif "whatsapp" in tf_lower:
        guess = "whatsapp_reply"

    # Extract Source line from body ("**Source:** gmail")
    src_match = re.search(r"\*\*Source:\*\*\s*(\S+)", body)
    if src_match:
        src = src_match.group(1).lower()
        source_map = {
            "gmail":    "email_reply",
            "linkedin": "linkedin_action",
            "whatsapp": "whatsapp_reply",
        }
        guess = source_map.get(src, guess)

    fm = dict(fm)  # don't mutate caller's dict
    fm["action"] = guess

    # Extract objective line ("**Objective:** ...") for a more useful subject
    if not fm.get("subject"):
        obj_match = re.search(r"\*\*Objective:\*\*\s*(.+)", body)
        if obj_match:
            fm["subject"] = obj_match.group(1).strip()[:120]
        elif task_file:
            fm["subject"] = task_file

    return fm


def handle_new_pending(file_path: Path):
    """New file in /Pending_Approval — notify human."""
    if file_path.name in _seen_pending:
        return
    if not file_path.exists() or file_path.suffix != ".md":
        return

    _seen_pending.add(file_path.name)
    logger.info(f"NEW PENDING: {file_path.name}")

    try:
        content = file_path.read_text(encoding="utf-8", errors="replace")
        fm = parse_frontmatter(content)

        # Task-based approvals (from plan_builder) lack action/subject fields —
        # enrich them from task_file name and body for a useful notification.
        if fm.get("type", "").lower() == "approval_request":
            body = content.split("---", 2)[-1] if content.count("---") >= 2 else content
            fm = _enrich_approval_metadata(fm, body)

        action = fm.get("action", "unknown")
        to_or_contact = fm.get("to") or fm.get("contact", "")
        subject = fm.get("subject", "")
        priority = fm.get("priority", "")
        expires = fm.get("expires", "in 24h")

        msg_parts = [f"Action: {action.replace('_', ' ')}"]
        if priority:
            msg_parts.append(f"Priority: {priority.upper()}")
        if to_or_contact:
            msg_parts.append(f"To: {to_or_contact}")
        if subject:
            msg_parts.append(subject)
        msg_parts.append(f"Expires: {expires}")
        msg_parts.append("Move to Approved or Rejected in Obsidian")
        msg = "\n".join(msg_parts)

        send_notification(f"Approval Required: {action.replace('_',' ').title()}", msg)

        log_approval({
            "timestamp":        datetime.utcnow().isoformat() + "Z",
            "file":             file_path.name,
            "action_type":      action,
            "status":           "pending",
            "approved_by":      None,
            "details":          fm,
            "execution_result": None,
        })

        update_dashboard()

    except Exception as e:
        logger.error(f"handle_new_pending error: {e}")


def handle_approved(file_path: Path):
    """File moved to /Approved — security check -> execute -> archive."""
    if file_path.name in _seen_approved:
        return
    if not file_path.exists() or file_path.suffix != ".md":
        return

    _seen_approved.add(file_path.name)
    logger.info(f"APPROVED: {file_path.name}")

    # Brief retry loop — on Windows the file may still be locked right after a move/copy
    content: str | None = None
    for _attempt in range(5):
        try:
            content = file_path.read_text(encoding="utf-8")
            break
        except (PermissionError, OSError):
            time.sleep(0.5)

    if content is None:
        logger.error(f"Cannot read {file_path.name} after retries (permission denied)")
        return

    try:
        fm = parse_frontmatter(content)

        # Task-based approvals (created by orchestrator/plan_builder) carry
        # type: approval_request and task_file: in their frontmatter.
        # Orchestrator is responsible for completing the task lifecycle
        # (moving the task file from In_Progress/ → Done/).
        # Return early here so orchestrator's 10-second poll can process it.
        if fm.get("type", "").lower() == "approval_request":
            logger.info(
                f"Task-based approval — leaving for orchestrator: {file_path.name}"
            )
            return

        action = fm.get("action", "")

        # --- Security check ---
        ok, reason = security_check(fm, file_path)
        if not ok:
            logger.error(f"Security FAIL [{file_path.name}]: {reason}")
            _archive(file_path, DONE_REJECTED_DIR, prefix="SECURITY_FAIL_")
            log_approval({
                "timestamp":        datetime.utcnow().isoformat() + "Z",
                "file":             file_path.name,
                "action_type":      action,
                "status":           "blocked",
                "approved_by":      "security_check",
                "details":          fm,
                "execution_result": f"BLOCKED: {reason}",
            })
            send_notification("Action Blocked", f"{file_path.name}: {reason}")
            return

        # --- Rate limit ---
        allowed, rl_msg = check_rate_limit(action)
        if not allowed:
            logger.warning(f"Rate limited: {rl_msg}")
            _archive(file_path, DONE_REJECTED_DIR, prefix="RATE_LIMITED_")
            log_approval({
                "timestamp":        datetime.utcnow().isoformat() + "Z",
                "file":             file_path.name,
                "action_type":      action,
                "status":           "rate_limited",
                "approved_by":      "human",
                "details":          fm,
                "execution_result": rl_msg,
            })
            send_notification("Rate Limit", rl_msg)
            return

        # --- Execute ---
        executor = EXECUTORS.get(action)
        if not executor:
            exec_result = {"success": False,
                           "error": f"No executor for action: {action}"}
        else:
            logger.info(f"Executing: {action}")
            exec_result = executor(fm)

        status = "executed" if exec_result.get("success") else "execution_failed"
        exec_summary = (str(exec_result.get("data", ""))
                        if exec_result.get("success")
                        else exec_result.get("error", "unknown"))

        log_approval({
            "timestamp":        datetime.utcnow().isoformat() + "Z",
            "file":             file_path.name,
            "action_type":      action,
            "status":           status,
            "approved_by":      "human",
            "details":          fm,
            "execution_result": exec_summary,
            "dry_run":          DRY_RUN,
        })

        _archive(file_path, DONE_APPROVALS)
        update_dashboard()

        if exec_result.get("success"):
            msg = f"{'[DRY RUN] ' if DRY_RUN else ''}{exec_summary[:120]}"
            logger.info(f"Action complete: {action} — {msg}")
            send_notification(
                f"Done: {action.replace('_',' ').title()}",
                msg
            )
        else:
            err = exec_result.get("error", "unknown error")
            logger.error(f"Action FAILED: {action} — {err}")
            send_notification(f"Failed: {action}", err[:200])

    except Exception as e:
        logger.error(f"handle_approved error: {e}")


def handle_rejected(file_path: Path):
    """File moved to /Rejected — log and archive."""
    if file_path.name in _seen_rejected:
        return
    if not file_path.exists() or file_path.suffix != ".md":
        return

    _seen_rejected.add(file_path.name)
    logger.info(f"REJECTED: {file_path.name}")

    try:
        content = file_path.read_text(encoding="utf-8")
        fm = parse_frontmatter(content)
        action = fm.get("action", "unknown")

        # Extract rejection reason from body
        reason = "Manual rejection"
        m = re.search(r"Rejection reason:\s*(.+)", content)
        if m:
            r = m.group(1).strip()
            if r and "[I'll write" not in r:
                reason = r

        log_approval({
            "timestamp":        datetime.utcnow().isoformat() + "Z",
            "file":             file_path.name,
            "action_type":      action,
            "status":           "rejected",
            "approved_by":      "human",
            "details":          fm,
            "execution_result": f"Rejected: {reason}",
        })

        _archive(file_path, DONE_REJECTED_DIR)
        update_dashboard()

        logger.info(f"Rejection logged: {action} — {reason}")
        send_notification(f"Rejected: {action}", f"Reason: {reason}")

    except Exception as e:
        logger.error(f"handle_rejected error: {e}")

# ---------------------------------------------------------------------------
# Expiry checker (PART 2 — runs periodically)
# ---------------------------------------------------------------------------
def check_expired():
    """Auto-reject approval files that have passed their expiry."""
    now = datetime.utcnow()

    for f in list(PENDING_APPROVAL.glob("*.md")):
        if f.name in _seen_rejected:
            continue
        try:
            content = f.read_text(encoding="utf-8")
            fm = parse_frontmatter(content)

            # Check explicit expires field
            expires_str = fm.get("expires", "")
            expired = False

            if expires_str:
                try:
                    expires = datetime.fromisoformat(expires_str.replace("Z", ""))
                    expired = now > expires
                except ValueError:
                    pass

            # Fallback: file modification time
            if not expired:
                mtime = datetime.utcfromtimestamp(f.stat().st_mtime)
                expired = (now - mtime).total_seconds() > EXPIRY_HOURS * 3600

            if expired:
                logger.info(f"Auto-expiring: {f.name}")
                _seen_rejected.add(f.name)
                log_approval({
                    "timestamp":        now.isoformat() + "Z",
                    "file":             f.name,
                    "action_type":      fm.get("action", "unknown"),
                    "status":           "expired",
                    "approved_by":      "system",
                    "details":          fm,
                    "execution_result": f"Auto-expired after {EXPIRY_HOURS}h",
                })
                _archive(f, DONE_REJECTED_DIR, prefix="EXPIRED_")
                update_dashboard()
                send_notification("Approval Expired",
                                   f"{f.stem} expired without response")

        except Exception as e:
            logger.error(f"Expiry check error ({f.name}): {e}")

# ---------------------------------------------------------------------------
# Watchdog handler
# ---------------------------------------------------------------------------
class VaultHandler(FileSystemEventHandler):
    """React to file events anywhere inside the vault."""

    def _route(self, path: Path):
        if path.suffix != ".md":
            return
        folder = path.parent.name
        if folder == "Pending_Approval":
            handle_new_pending(path)
        elif folder == "Approved":
            handle_approved(path)
        elif folder == "Rejected":
            handle_rejected(path)

    def on_created(self, event):
        if not event.is_directory:
            self._route(Path(event.src_path))

    def on_moved(self, event):
        # Fires when user moves file in OS explorer / Obsidian
        if not event.is_directory:
            self._route(Path(event.dest_path))

# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------
def run():
    logger.info("=" * 60)
    logger.info("  HITL Approval Handler")
    logger.info(f"  Vault    : {VAULT_PATH.resolve()}")
    logger.info(f"  Dry Run  : {DRY_RUN}")
    logger.info(f"  Platform : {platform.system()}")
    logger.info("=" * 60)

    init_folders()

    # Process any pre-existing pending files on startup
    for f in sorted(PENDING_APPROVAL.glob("*.md")):
        handle_new_pending(f)

    # Start watchdog
    observer = Observer()
    observer.schedule(VaultHandler(), str(VAULT_PATH), recursive=True)
    observer.start()
    logger.info("Watching vault for approval events. Ctrl+C to stop.\n")

    last_expiry = time.time()

    try:
        while True:
            time.sleep(5)
            if time.time() - last_expiry >= EXPIRY_CHECK_SECS:
                check_expired()
                last_expiry = time.time()
    except KeyboardInterrupt:
        logger.info("Approval handler stopped by user.")
    finally:
        observer.stop()
        observer.join()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Personal AI Employee — HITL Approval Handler"
    )
    parser.add_argument("--vault", default=str(VAULT_PATH),
                        help="Path to AI_Employee_Vault")
    parser.add_argument("--dry-run", action="store_true", default=True,
                        help="Dry-run mode (default ON)")
    parser.add_argument("--live", action="store_true", default=False,
                        help="Live mode — executes real actions")
    args = parser.parse_args()

    VAULT_PATH        = Path(args.vault)
    PENDING_APPROVAL  = VAULT_PATH / "Pending_Approval"
    APPROVED          = VAULT_PATH / "Approved"
    REJECTED          = VAULT_PATH / "Rejected"
    DONE_APPROVALS    = VAULT_PATH / "Done" / "Approvals"
    DONE_REJECTED_DIR = VAULT_PATH / "Done" / "Rejected"
    DASHBOARD         = VAULT_PATH / "Dashboard.md"
    LOGS              = VAULT_PATH / "Logs"
    APPROVALS_LOG     = LOGS / "approvals.json"
    RATE_LIMITS_FILE  = LOGS / "rate_limits.json"
    DRY_RUN           = not args.live

    if not DRY_RUN:
        logger.warning("LIVE MODE ENABLED — real actions will be executed!")

    run()
