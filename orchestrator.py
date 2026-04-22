"""
orchestrator.py - Master Process for Personal AI Employee
==========================================================
PDF Section 2B - Reasoning Loop:
  Read -> Think -> Plan -> Request Approval -> Execute -> Log

Watches:
  /Needs_Action   -> New tasks to process
  /Approved       -> Approved tasks to execute
  /Rejected       -> Rejected tasks to log and close

Flow:
  1. Watcher detects new .md file in /Needs_Action
  2. Claude Code analyzes the file (READ phase)
  3. Claude creates Plan.md in /Plans (THINK + PLAN phase)
  4. Original file moves to /In_Progress
  5. If approval needed -> file goes to /Pending_Approval
  6. On approval -> execute via MCP / action script
  7. Move completed task to /Done
  8. Update Dashboard.md
"""

import os
import time
import json
import shutil
import logging
import subprocess
import re
from pathlib import Path
from datetime import datetime, timedelta
from uuid import uuid4
from dotenv import load_dotenv

load_dotenv()

# ---------------------------------------------
# CONFIGURATION
# ---------------------------------------------
VAULT_PATH = Path(os.getenv("VAULT_PATH", "./AI_Employee_Vault"))

NEEDS_ACTION    = VAULT_PATH / "Needs_Action"
IN_PROGRESS     = VAULT_PATH / "In_Progress"
PLANS           = VAULT_PATH / "Plans"
PENDING_APPROVAL= VAULT_PATH / "Pending_Approval"
APPROVED        = VAULT_PATH / "Approved"
REJECTED        = VAULT_PATH / "Rejected"
DONE            = VAULT_PATH / "Done"
LOGS            = VAULT_PATH / "Logs"

DASHBOARD       = VAULT_PATH / "Dashboard.md"
HANDBOOK        = VAULT_PATH / "Company_Handbook.md"

POLL_INTERVAL   = 10          # seconds between folder scans
DRY_RUN         = os.getenv("DRY_RUN", "true").lower() == "true"
MAX_RETRIES     = 3

# Email MCP server
EMAIL_MCP_SERVER = Path(os.getenv(
    "EMAIL_MCP_SERVER",
    "D:/Digital_FTEs/Silver Tier/mcp-servers/email-mcp/index.js"
))
GMAIL_CREDENTIALS = os.getenv("GMAIL_CREDS",
    "D:/Digital_FTEs/Silver Tier/credentials.json")
GMAIL_TOKEN = os.getenv("GMAIL_TOKEN",
    "D:/Digital_FTEs/Silver Tier/token.json")

# PM2 log directory — used by dashboard to show watcher last-check timestamps
PM2_LOGS = Path(os.getenv("PM2_LOGS_PATH", "D:/Digital_FTEs/Silver Tier/pm2-logs"))

# ---------------------------------------------
# LOGGING SETUP
# ---------------------------------------------
LOGS.mkdir(parents=True, exist_ok=True)
log_file = LOGS / f"{datetime.now().strftime('%Y-%m-%d')}.log"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(log_file, encoding="utf-8"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger("Orchestrator")


# ---------------------------------------------
# FOLDER INITIALIZATION
# ---------------------------------------------
def init_vault():
    """Create all required vault folders if they don't exist."""
    folders = [
        NEEDS_ACTION, IN_PROGRESS, PLANS,
        PENDING_APPROVAL, APPROVED, REJECTED, DONE, LOGS
    ]
    for folder in folders:
        folder.mkdir(parents=True, exist_ok=True)
    logger.info("Vault folders initialized.")

    # Create Dashboard.md if missing — update_dashboard() will fill it properly
    if not DASHBOARD.exists():
        DASHBOARD.write_text(
            "# AI Employee Dashboard\n"
            "*Last Updated: Never*\n"
            "\n"
            "## Active Watchers\n"
            "*(Updating on first task...)*\n"
            "\n"
            "## Task Queue\n"
            "*(Updating on first task...)*\n"
            "\n"
            "## Recent Plans Created\n"
            "*(none yet)*\n"
            "\n"
            "## Pending Approvals (0)\n"
            "*(none pending)*\n"
            "\n"
            "## LinkedIn Posts Scheduled\n"
            "*(no posts scheduled)*\n"
            "\n"
            "## Recent Activity\n"
        )
        logger.info("Dashboard.md created.")

    # Create Company_Handbook.md if missing
    if not HANDBOOK.exists():
        HANDBOOK.write_text("""# Company Handbook - Rules of Engagement

## Communication Rules
- Always be polite and professional in all messages.
- Flag any payment over $500 for human approval.
- Never send emails to unknown contacts without approval.

## Approval Thresholds
- Email to known contact: AUTO-APPROVE
- Payment < $50 recurring: AUTO-APPROVE
- Payment > $100 or new payee: ALWAYS REQUIRE APPROVAL
- Social media post: AUTO-APPROVE (scheduled only)
- File deletion: ALWAYS REQUIRE APPROVAL

## Priority Keywords
- urgent, asap, invoice, payment, help, critical, deadline
""")
        logger.info("Company_Handbook.md created.")


# ---------------------------------------------
# AUDIT LOGGER
# ---------------------------------------------
def audit_log(action_type: str, target: str, parameters: dict,
              approval_status: str, result: str):
    """Write structured JSON audit log -- PDF Section 6.3."""
    entry = {
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "action_type": action_type,
        "actor": "claude_code",
        "target": target,
        "parameters": parameters,
        "approval_status": approval_status,
        "approved_by": "human" if approval_status == "approved" else "system",
        "result": result,
        "dry_run": DRY_RUN
    }
    log_path = LOGS / f"{datetime.now().strftime('%Y-%m-%d')}.json"
    entries = []
    if log_path.exists():
        try:
            entries = json.loads(log_path.read_text())
        except Exception:
            entries = []
    entries.append(entry)
    log_path.write_text(json.dumps(entries, indent=2))
    logger.info(f"Audit log written: {action_type} -> {result}")


# ---------------------------------------------
# EMAIL MCP INTEGRATION
# ---------------------------------------------

# MCP handshake + request template (sent via stdin to the Node server)
_MCP_INIT = (
    '{"jsonrpc":"2.0","id":1,"method":"initialize",'
    '"params":{"protocolVersion":"2024-11-05","capabilities":{},'
    '"clientInfo":{"name":"orchestrator","version":"1.0"}}}\n'
    '{"jsonrpc":"2.0","method":"notifications/initialized"}\n'
)

def _call_email_mcp(tool: str, arguments: dict) -> dict:
    """
    Call an email MCP tool directly via subprocess.
    Sends JSON-RPC to the Node server over stdin and reads the response.

    Args:
        tool: one of "send_email", "draft_email", "search_emails"
        arguments: dict matching the tool's inputSchema

    Returns:
        dict with keys: success (bool), data (parsed result), error (str|None)
    """
    if not EMAIL_MCP_SERVER.exists():
        return {"success": False, "data": None,
                "error": f"Email MCP server not found: {EMAIL_MCP_SERVER}"}

    tool_request = json.dumps({
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {"name": tool, "arguments": arguments}
    }) + "\n"

    stdin_payload = _MCP_INIT + tool_request

    try:
        result = subprocess.run(
            ["node", str(EMAIL_MCP_SERVER)],
            input=stdin_payload,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            env={
                **os.environ,
                "GMAIL_CREDENTIALS": GMAIL_CREDENTIALS,
                "GMAIL_TOKEN": GMAIL_TOKEN,
            }
        )

        if not result.stdout:
            return {"success": False, "data": None,
                    "error": f"No output from MCP server. stderr: {result.stderr[:300]}"}

        # Parse each line of stdout as JSON-RPC responses
        tool_resp = None
        for line in result.stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
                # Tool response has id=2 and result.content
                if msg.get("id") == 2 and "result" in msg:
                    tool_resp = msg["result"]
                    break
            except json.JSONDecodeError:
                continue

        if tool_resp is None:
            return {"success": False, "data": None,
                    "error": f"No tool response received. stderr: {result.stderr[:300]}"}

        if tool_resp.get("isError"):
            text = tool_resp.get("content", [{}])[0].get("text", "Unknown error")
            return {"success": False, "data": None, "error": text}

        raw_text = tool_resp.get("content", [{}])[0].get("text", "{}")
        try:
            data = json.loads(raw_text)
        except json.JSONDecodeError:
            data = {"text": raw_text}

        return {"success": True, "data": data, "error": None}

    except subprocess.TimeoutExpired:
        return {"success": False, "data": None, "error": "Email MCP timed out (30s)"}
    except Exception as e:
        return {"success": False, "data": None, "error": str(e)}


def _log_email_action(action: str, result: dict, arguments: dict):
    """Append email action to Logs/emails_sent.json."""
    log_path = LOGS / "emails_sent.json"
    entries = []
    if log_path.exists():
        try:
            entries = json.loads(log_path.read_text())
        except Exception:
            entries = []

    entries.append({
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "action": action,
        "arguments": arguments,
        "success": result.get("success", False),
        "data": result.get("data"),
        "error": result.get("error"),
        "dry_run": DRY_RUN,
    })
    log_path.write_text(json.dumps(entries, indent=2))


def _parse_email_from_plan(plan_content: str) -> dict | None:
    """
    Extract email fields from a Plan.md or Approval.md file.
    Looks for a fenced block like:
        ```email
        to: recipient@example.com
        subject: Hello
        body: |
          Line one
          Line two
        ```
    Returns a dict with keys: to, subject, body, html_body (optional)
    or None if no email block found.
    """
    match = re.search(
        r"```email\s*\n(.*?)```",
        plan_content,
        re.DOTALL | re.IGNORECASE
    )
    if not match:
        return None

    block = match.group(1)
    fields = {}
    current_key = None
    body_lines = []
    in_body = False

    for line in block.splitlines():
        if in_body:
            if re.match(r"^\S+\s*:", line) and not line.startswith(" "):
                # New field starts — save body
                fields[current_key] = "\n".join(body_lines).strip()
                in_body = False
                body_lines = []
            else:
                body_lines.append(line.lstrip())
                continue

        kv = re.match(r"^(\w[\w_]*)\s*:\s*(.*)", line)
        if kv:
            current_key = kv.group(1).lower()
            value = kv.group(2).strip()
            if value == "|":
                in_body = True
            else:
                fields[current_key] = value

    if in_body and body_lines:
        fields[current_key] = "\n".join(body_lines).strip()

    return fields if "to" in fields and "subject" in fields else None


def create_approval_request(action_type: str, details: dict,
                             task_file: Path | None = None) -> Path:
    """
    Generate an approval request file in /Pending_Approval.
    Called by the orchestrator when a plan requires human sign-off.

    action_type: "email_send" | "email_draft" | "linkedin_post" | "whatsapp_reply"
    details:     dict with fields matching the action's template frontmatter
    task_file:   optional originating task file (for audit trail)

    Returns the path to the created approval file.
    """
    uid  = uuid4().hex[:8].upper()
    now  = datetime.utcnow()
    exp  = now + timedelta(hours=24)
    ts   = now.isoformat() + "Z"
    exp_s = exp.isoformat() + "Z"

    action_key = action_type.lower().replace(" ", "_")

    if action_key in ("email_send", "email_draft"):
        to       = details.get("to", "")
        subject  = details.get("subject", "No Subject")
        body     = details.get("body", "")
        body_ind = "\n".join(f"  {l}" for l in body.splitlines()) or "  (empty)"
        filename = f"APPROVAL_EMAIL_{uid}.md"
        content  = (
            f"---\n"
            f"type: approval_request\n"
            f"action: {action_key}\n"
            f"to: {to}\n"
            f"subject: {subject}\n"
            f"body: |\n{body_ind}\n"
            f"created: {ts}\n"
            f"expires: {exp_s}\n"
            f"status: pending\n"
            f"---\n\n"
            f"## Email Details\n"
            f"- **To:** {to}\n"
            f"- **Subject:** {subject}\n"
            f"- **Preview:** {body[:100]}...\n\n"
            f"## To Approve\n"
            f"Move this file to /Approved folder.\n\n"
            f"## To Reject\n"
            f"Move this file to /Rejected folder and optionally add a rejection reason below:\n\n"
            f"Rejection reason: [I'll write reason here if rejecting]\n"
        )

    elif action_key == "linkedin_post":
        post_content = details.get("content", "")
        scheduled    = details.get("scheduled_time", ts)
        content_ind  = "\n".join(f"  {l}" for l in post_content.splitlines()) or "  (empty)"
        preview      = post_content[:200]
        filename     = f"APPROVAL_LINKEDIN_{uid}.md"
        content      = (
            f"---\n"
            f"type: approval_request\n"
            f"action: linkedin_post\n"
            f"content: |\n{content_ind}\n"
            f"scheduled_time: {scheduled}\n"
            f"created: {ts}\n"
            f"expires: {exp_s}\n"
            f"status: pending\n"
            f"---\n\n"
            f"## Post Preview\n{preview}\n\n"
            f"## Scheduled For\n{scheduled}\n\n"
            f"## To Approve\nMove this file to /Approved folder.\n\n"
            f"## To Reject\nMove this file to /Rejected folder.\n\n"
            f"Rejection reason: [I'll write reason here if rejecting]\n"
        )

    elif action_key == "whatsapp_reply":
        contact     = details.get("contact", "Unknown")
        message     = details.get("message", "")
        original    = details.get("original_message", "(not provided)")
        message_ind = "\n".join(f"  {l}" for l in message.splitlines()) or "  (empty)"
        filename    = f"APPROVAL_WHATSAPP_{uid}.md"
        content     = (
            f"---\n"
            f"type: approval_request\n"
            f"action: whatsapp_reply\n"
            f"contact: {contact}\n"
            f"message: |\n{message_ind}\n"
            f"created: {ts}\n"
            f"expires: {exp_s}\n"
            f"status: pending\n"
            f"---\n\n"
            f"## Reply Details\n"
            f"- **To:** {contact}\n"
            f"- **Message:** {message[:100]}\n\n"
            f"## Context\n{original}\n\n"
            f"## To Approve\nMove this file to /Approved folder.\n\n"
            f"## To Reject\nMove this file to /Rejected folder.\n\n"
            f"Rejection reason: [I'll write reason here if rejecting]\n"
        )

    else:
        # Generic approval for any other action type
        detail_lines = "\n".join(f"  {k}: {v}" for k, v in details.items())
        filename     = f"APPROVAL_{action_key.upper()}_{uid}.md"
        content      = (
            f"---\n"
            f"type: approval_request\n"
            f"action: {action_key}\n"
            f"created: {ts}\n"
            f"expires: {exp_s}\n"
            f"status: pending\n"
            f"---\n\n"
            f"## Action Details\n{detail_lines}\n\n"
            f"## To Approve\nMove this file to /Approved folder.\n\n"
            f"## To Reject\nMove this file to /Rejected folder.\n\n"
            f"Rejection reason: [I'll write reason here if rejecting]\n"
        )

    PENDING_APPROVAL.mkdir(parents=True, exist_ok=True)
    approval_file = PENDING_APPROVAL / filename
    approval_file.write_text(content, encoding="utf-8")

    logger.info(f"Approval request created: {filename}")
    audit_log(
        "approval_requested", filename,
        {"action": action_type,
         "task_file": str(task_file) if task_file else None,
         "details": {k: str(v)[:100] for k, v in details.items()}},
        "pending", "waiting_for_human"
    )
    return approval_file


def execute_email_from_plan(plan_file: Path, action: str = "send_email") -> bool:
    """
    Read a plan file, extract email details, call the email MCP tool.
    Returns True on success.

    action: "send_email" or "draft_email"
    """
    plan_content = plan_file.read_text(encoding="utf-8", errors="replace")
    email_args = _parse_email_from_plan(plan_content)

    if not email_args:
        logger.warning(f"No ```email block found in {plan_file.name}")
        return False

    logger.info(f"Email action={action} to={email_args.get('to')} "
                f"subject=\"{email_args.get('subject')}\"")

    if DRY_RUN:
        logger.info(f"[DRY RUN] Would call {action} with: {email_args}")
        _log_email_action(action, {"success": True, "data": {"dry_run": True}}, email_args)
        update_dashboard(f"[DRY RUN] Email {action} to: {email_args.get('to')}")
        return True

    result = _call_email_mcp(action, email_args)
    _log_email_action(action, result, email_args)

    if result["success"]:
        data = result["data"] or {}
        if action == "send_email":
            logger.info(f"Email sent. messageId={data.get('messageId')}")
            update_dashboard(f"Email sent to: {email_args.get('to')} "
                             f"(id={data.get('messageId')})")
        else:
            logger.info(f"Draft created. draftId={data.get('draftId')}")
            update_dashboard(f"Draft created for: {email_args.get('to')} "
                             f"(draftId={data.get('draftId')})")
        return True
    else:
        logger.error(f"Email {action} failed: {result['error']}")
        update_dashboard(f"ERROR: Email {action} failed — {result['error'][:80]}")
        return False


# ---------------------------------------------
# DASHBOARD HELPERS
# ---------------------------------------------

def _last_watcher_check(log_glob: str) -> str:
    """
    Scan PM2 log files matching log_glob, return the most recent
    timestamp found (YYYY-MM-DD HH:MM).  Reads only the last 4 KB
    of the newest log file so this stays fast on large logs.
    """
    if not PM2_LOGS.exists():
        return ""
    logs = sorted(PM2_LOGS.glob(log_glob), key=lambda f: f.stat().st_mtime)
    if not logs:
        return ""
    try:
        with open(logs[-1], "r", encoding="utf-8", errors="replace") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - 4096))
            tail = fh.read()
        for line in reversed(tail.splitlines()):
            m = re.search(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2})", line)
            if m:
                return m.group(1)
    except Exception:
        pass
    return ""


def _last_timestamp_from_file(filepath: Path) -> str:
    """Read last timestamp from any log file (internal logs)."""
    try:
        with open(filepath, "r", encoding="utf-8", errors="replace") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - 4096))
            tail = fh.read()
        for line in reversed(tail.splitlines()):
            m = re.search(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2})", line)
            if m:
                return m.group(1)
    except Exception:
        pass
    return "idle"


def _recent_plans(n: int = 5) -> list:
    """Return the n most-recently modified PLAN_*.md filenames."""
    candidates = list(PLANS.glob("PLAN_*.md")) + list(DONE.glob("PLAN_*.md"))
    candidates.sort(key=lambda f: f.stat().st_mtime, reverse=True)
    return [f.name for f in candidates[:n]]


def _pending_approvals_detail() -> list:
    """Return a short label for each file in Pending_Approval/."""
    files = sorted(PENDING_APPROVAL.glob("*.md"), key=lambda f: f.stat().st_mtime)
    result = []
    for f in files:
        try:
            head = f.read_text(encoding="utf-8", errors="replace")[:400]
            m = re.search(r"^task_file:\s*(.+)", head, re.MULTILINE)
            label = m.group(1).strip() if m else f.name
        except Exception:
            label = f.name
        result.append(label)
    return result


def _linkedin_scheduled_posts(n: int = 3) -> list:
    """
    Parse To_Post/linkedin_drafts.md and return the next n
    draft/scheduled posts as (title, scheduled_str) tuples.
    """
    drafts_path = VAULT_PATH / "To_Post" / "linkedin_drafts.md"
    if not drafts_path.exists():
        return []
    try:
        text = drafts_path.read_text(encoding="utf-8", errors="replace")
        posts = []
        for block in re.split(r"^---\s*$", text, flags=re.MULTILINE):
            title_m  = re.search(r"^##\s+Post:\s+(.+)$", block, re.MULTILINE)
            status_m = re.search(r"^status:\s+(\S+)",    block, re.MULTILINE)
            sched_m  = re.search(r"^scheduled:\s+(.+)",  block, re.MULTILINE)
            if title_m and status_m and status_m.group(1).strip() in ("draft", "scheduled"):
                sched = sched_m.group(1).strip() if sched_m else "unscheduled"
                posts.append((title_m.group(1).strip(), sched))
        # scheduled dates sort before "unscheduled"
        posts.sort(key=lambda x: x[1] if x[1] != "unscheduled" else "9999")
        return posts[:n]
    except Exception:
        return []


def _completed_today() -> int:
    """Count task files (not PLAN_/APPROVAL_/REJECTED_) in Done/ modified today."""
    today = datetime.now().strftime("%Y-%m-%d")
    return sum(
        1 for f in DONE.glob("*.md")
        if not f.name.startswith(("PLAN_", "APPROVAL_", "REJECTED_"))
        and datetime.fromtimestamp(f.stat().st_mtime).strftime("%Y-%m-%d") == today
    )


# ---------------------------------------------
# DASHBOARD UPDATER
# ---------------------------------------------
def update_dashboard(activity_line: str):
    """Rebuild Dashboard.md with all Silver Tier status sections."""
    try:
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")

        # --- Watcher last-check timestamps from PM2 logs + internal logs fallback ---
        def _watcher_ts(pm2_glob: str, internal_log: str) -> str:
            ts = _last_watcher_check(pm2_glob)
            if not ts:
                log_file = LOGS / internal_log
                if log_file.exists():
                    ts = _last_timestamp_from_file(log_file)
            return ts or "idle"

        gmail_ts = _watcher_ts("gmail-*error*.log", "gmail_watcher.log")
        wa_ts    = _watcher_ts("whatsapp-*error*.log", "whatsapp_watcher.log")
        li_ts    = _watcher_ts("linkedin-watcher-*error*.log", "linkedin_watcher.log")
        fs_ts    = _watcher_ts("file-watcher-*error*.log", "filesystem_watcher.log")

        # --- Task counts ---
        pending_count     = len(list(NEEDS_ACTION.glob("*.md")))
        in_progress_count = len(list(IN_PROGRESS.glob("*.md")))
        done_count        = len(list(DONE.glob("*.md")))
        approval_count    = len(list(PENDING_APPROVAL.glob("*.md")))
        done_today        = _completed_today()

        # --- Recent plans (last 5) ---
        plans     = _recent_plans(5)
        plans_md  = "\n".join(f"- `{p}`" for p in plans) or "*(none yet)*"

        # --- Pending approvals detail ---
        ap_items  = _pending_approvals_detail()
        ap_md     = "\n".join(f"- {a}" for a in ap_items) if ap_items else "*(none pending)*"

        # --- LinkedIn scheduled posts ---
        sched     = _linkedin_scheduled_posts(3)
        sched_md  = "\n".join(f"- **{t}** — `{s}`" for t, s in sched) if sched else "*(no posts scheduled)*"

        # --- Activity log: load existing + prepend new entry, keep last 20 ---
        new_entry = f"- [{timestamp}] {activity_line}"
        existing_lines = []
        if DASHBOARD.exists():
            old = DASHBOARD.read_text(errors="replace")
            m = re.search(r"## Recent Activity\n(.*?)(?:\n## |\Z)", old, re.DOTALL)
            if m:
                existing_lines = [l for l in m.group(1).strip().splitlines() if l.strip()]
        activity_md = "\n".join(([new_entry] + existing_lines)[:20])

        # --- Write full dashboard ---
        DASHBOARD.write_text(
            f"# Digital FTE Dashboard — Silver Tier\n"
            f"\n"
            f"> **Last Updated:** {timestamp} | **Mode:** {'DRY RUN (Safe)' if DRY_RUN else 'LIVE'} | **Owner:** Personal AI Employee\n"
            f"\n"
            f"---\n"
            f"\n"
            f"## Watchers (Perception Layer)\n"
            f"\n"
            f"| Watcher | Status | Interval | Last Check |\n"
            f"|---------|--------|----------|------------|\n"
            f"| Gmail Watcher | ✓ Active | 120s | {gmail_ts} |\n"
            f"| WhatsApp Watcher | ✓ Active | 30s | {wa_ts} |\n"
            f"| LinkedIn Watcher | ✓ Active | 300s | {li_ts} |\n"
            f"| File System Watcher | ✓ Active | 5s | {fs_ts} |\n"
            f"\n"
            f"---\n"
            f"\n"
            f"## Task Queue\n"
            f"\n"
            f"| Metric | Count |\n"
            f"|--------|-------|\n"
            f"| Pending | {pending_count} |\n"
            f"| In Progress | {in_progress_count} |\n"
            f"| Awaiting Approval | {approval_count} |\n"
            f"| Completed Today | {done_today} |\n"
            f"| Total Done | {done_count} |\n"
            f"\n"
            f"---\n"
            f"\n"
            f"## Pending Approvals ({approval_count})\n"
            f"\n"
            f"{ap_md}\n"
            f"\n"
            f"**Folder:** `AI_Employee_Vault/Pending_Approval/`\n"
            f"\n"
            f"---\n"
            f"\n"
            f"## Recent Plans\n"
            f"\n"
            f"{plans_md}\n"
            f"\n"
            f"---\n"
            f"\n"
            f"## LinkedIn Posts\n"
            f"\n"
            f"{sched_md}\n"
            f"\n"
            f"---\n"
            f"\n"
            f"## Recent Activity\n"
            f"\n"
            f"{activity_md}\n"
            f"\n"
            f"---\n"
            f"\n"
            f"*Auto-generated by AI Employee Orchestrator*\n",
            encoding="utf-8"
        )
        logger.info(f"Dashboard updated: {activity_line}")
    except Exception as e:
        logger.error(f"Dashboard update failed: {e}")


# ---------------------------------------------
# SECTION 2B -- REASONING LOOP (READ -> THINK -> PLAN)
# ---------------------------------------------
def build_claude_prompt(task_file: Path) -> str:
    """
    PDF Section 2B -- Build the reasoning prompt for Claude Code.
    Claude will: READ the task, THINK about it, PLAN the steps.
    """
    task_content = task_file.read_text(encoding="utf-8", errors="replace")
    handbook_content = HANDBOOK.read_text(encoding="utf-8", errors="replace") if HANDBOOK.exists() else ""

    prompt = f"""You are a Personal AI Employee operating from an Obsidian vault.

## YOUR MISSION (PDF Section 2B - Reasoning Loop)
Follow this exact loop:
1. READ: Analyze the task file below carefully.
2. THINK: Identify what type of task this is, who is involved, what action is needed.
3. PLAN: Create a detailed Plan.md file with checkboxes, approvals needed, timeline.
4. WRITE: Save the plan to the /Plans folder.
5. DECIDE: Does this task need human approval? (Check the handbook rules below.)

## COMPANY HANDBOOK (Rules of Engagement)
{handbook_content}

## TASK FILE CONTENT
File: {task_file.name}
---
{task_content}
---

## YOUR OUTPUT REQUIREMENTS
Create a file at: {PLANS}/PLAN_{task_file.stem}.md

The Plan.md MUST include:
- [ ] Task breakdown with checkboxes
- Approval required: YES or NO (with reason from handbook)
- Estimated time to complete
- Dependencies (what is needed before starting)
- Next actions (concrete steps)
- Risk level: LOW / MEDIUM / HIGH

If approval is needed, also create:
{PENDING_APPROVAL}/APPROVAL_{task_file.stem}.md
with action details, amount (if payment), recipient, and instructions to move to /Approved.

After writing both files, output exactly:
PLAN_CREATED: PLAN_{task_file.stem}.md
APPROVAL_NEEDED: YES or NO
"""
    return prompt


def call_claude_code(prompt: str, task_file: Path) -> dict:
    """
    Call Claude Code CLI with the reasoning prompt.
    Returns dict with plan_created and approval_needed flags.
    """
    result = {
        "plan_created": False,
        "approval_needed": False,
        "error": None
    }

    if DRY_RUN:
        logger.info(f"[DRY RUN] Building plan via plan_builder for: {task_file.name}")
        try:
            from plan_builder import auto_plan_from_task
            plan_path, approval_path = auto_plan_from_task(task_file)
            result["plan_created"] = plan_path.exists()
            result["approval_needed"] = approval_path is not None
            logger.info(f"[DRY RUN] Plan created: {plan_path.name}")
            if approval_path:
                logger.info(f"[DRY RUN] Approval request: {approval_path.name}")
        except Exception as e:
            logger.error(f"plan_builder failed: {e}")
            result["error"] = str(e)
        return result

    # Real Claude Code call
    try:
        logger.info(f"Calling Claude Code for: {task_file.name}")
        process = subprocess.run(
            ["claude", "--print", prompt],
            capture_output=True,
            text=True,
            timeout=120,
            cwd=str(VAULT_PATH)
        )

        output = process.stdout
        logger.info(f"Claude output:\n{output[:500]}")

        # Parse Claude's output for completion signals
        result["plan_created"] = "PLAN_CREATED:" in output
        result["approval_needed"] = "APPROVAL_NEEDED: YES" in output

        if process.returncode != 0:
            result["error"] = process.stderr
            logger.error(f"Claude Code error: {process.stderr}")

    except subprocess.TimeoutExpired:
        result["error"] = "Claude Code timed out after 120s"
        logger.error(f"Timeout for task: {task_file.name}")
    except FileNotFoundError:
        result["error"] = "Claude Code CLI not found. Install: npm install -g @anthropic/claude-code"
        logger.error("Claude Code not installed!")
    except Exception as e:
        result["error"] = str(e)
        logger.error(f"Claude call failed: {e}")

    return result


# ---------------------------------------------
# CORE TASK PROCESSING PIPELINE
# ---------------------------------------------
def process_task(task_file: Path):
    """
    Full pipeline for a single task file.
    PDF Section 2B flow: Read -> Think -> Plan -> Approve -> Execute -> Done
    """
    logger.info(f"\n{'='*60}")
    logger.info(f"NEW TASK: {task_file.name}")
    logger.info(f"{'='*60}")

    # -- STEP 1: Move to In_Progress (claim ownership)
    in_progress_file = IN_PROGRESS / task_file.name
    shutil.move(str(task_file), str(in_progress_file))
    logger.info(f"Moved to In_Progress: {task_file.name}")
    update_dashboard(f"Task started: {task_file.name}")

    audit_log(
        action_type="task_started",
        target=task_file.name,
        parameters={"moved_to": "In_Progress"},
        approval_status="auto",
        result="success"
    )

    # -- STEP 2: Section 2B -- Call Claude to READ, THINK, PLAN
    prompt = build_claude_prompt(in_progress_file)
    claude_result = call_claude_code(prompt, in_progress_file)

    if claude_result.get("error"):
        logger.error(f"Claude failed: {claude_result['error']}")
        audit_log("claude_reasoning", task_file.name,
                  {}, "error", claude_result["error"])
        return

    plan_file = PLANS / f"PLAN_{task_file.stem}.md"
    if plan_file.exists():
        logger.info(f"Plan created: {plan_file.name}")
        update_dashboard(f"Plan created: {plan_file.name}")
        audit_log("plan_created", plan_file.name,
                  {"task": task_file.name}, "auto", "success")
    else:
        logger.warning(f"Plan file not found: {plan_file.name}")

    # -- STEP 3: Check if approval is needed
    approval_file = PENDING_APPROVAL / f"APPROVAL_{task_file.stem}.md"

    if claude_result.get("approval_needed") or approval_file.exists():
        # If plan_builder didn't create the approval file, generate one now
        if not approval_file.exists():
            task_content = in_progress_file.read_text(encoding="utf-8")
            # Extract email details if present, otherwise create generic approval
            email_args = _parse_email_from_plan(task_content)
            if email_args:
                approval_file = create_approval_request(
                    "email_draft", email_args, task_file=in_progress_file
                )
            else:
                # Parse frontmatter for action type
                fm_match = re.match(r"^---\s*\n(.*?)\n---", task_content, re.DOTALL)
                action_in_task = "unknown_action"
                detail_dict: dict = {"task": in_progress_file.name}
                if fm_match:
                    for line in fm_match.group(1).splitlines():
                        kv = re.match(r"^type:\s*(.+)", line)
                        if kv:
                            action_in_task = kv.group(1).strip()
                approval_file = create_approval_request(
                    action_in_task, detail_dict, task_file=in_progress_file
                )

        logger.info(f"Awaiting human approval: {approval_file.name}")
        update_dashboard(f"Awaiting approval: {approval_file.name}")
        audit_log("approval_requested", approval_file.name,
                  {"task": task_file.name}, "pending", "waiting")
        # Task stays in In_Progress until approved/rejected
        return

    # -- STEP 4: No approval needed -> execute directly
    logger.info(f"No approval required. Executing task.")
    execute_task(in_progress_file, task_file.stem)


def _detect_email_action(plan_file: Path, task_file: Path) -> str | None:
    """
    Return "send_email", "draft_email", or None based on plan/task content.
    Looks for 'action: send_email' or 'action: draft_email' in YAML frontmatter,
    or for a ```email block (which defaults to draft_email for safety).
    """
    for f in [plan_file, task_file]:
        if not f.exists():
            continue
        content = f.read_text(encoding="utf-8", errors="replace")

        # Explicit action field in frontmatter
        m = re.search(r"^action:\s*(send_email|draft_email)", content,
                      re.MULTILINE | re.IGNORECASE)
        if m:
            return m.group(1).lower()

        # Has an ```email block → default to draft_email (safe)
        if re.search(r"```email", content, re.IGNORECASE):
            return "draft_email"

    return None


def execute_task(in_progress_file: Path, task_stem: str):
    """Execute an approved or auto-approved task, then move to /Done."""
    logger.info(f"Executing: {in_progress_file.name}")

    plan_file = PLANS / f"PLAN_{task_stem}.md"

    # --- Check if this is an email task ---
    email_action = _detect_email_action(plan_file, in_progress_file)
    if email_action:
        logger.info(f"Email task detected. Action: {email_action}")
        source_file = plan_file if plan_file.exists() else in_progress_file
        email_ok = execute_email_from_plan(source_file, email_action)
        result = "email_success" if email_ok else "email_failed"

    elif DRY_RUN:
        logger.info(f"[DRY RUN] Would execute task: {in_progress_file.name}")
        result = "dry_run_success"
    else:
        # Real execution: Claude reads plan and acts via MCP
        execution_prompt = f"""
You are executing an approved task.

Read the plan at: {plan_file}
Read the task at: {in_progress_file}

Execute all approved steps using available MCP tools.
When complete, output exactly: TASK_COMPLETE
"""
        try:
            process = subprocess.run(
                ["claude", "--print", execution_prompt],
                capture_output=True, text=True, timeout=300,
                cwd=str(VAULT_PATH)
            )
            result = "success" if "TASK_COMPLETE" in process.stdout else "incomplete"
            logger.info(f"Claude execution output: {process.stdout[:300]}")
        except Exception as e:
            result = f"error: {e}"
            logger.error(f"Execution error: {e}")

    # -- STEP 5: Move to /Done
    done_file = DONE / in_progress_file.name
    shutil.move(str(in_progress_file), str(done_file))
    logger.info(f"Task completed -> /Done: {in_progress_file.name}")

    # Also move plan to /Done
    plan_file = PLANS / f"PLAN_{task_stem}.md"
    if plan_file.exists():
        shutil.move(str(plan_file), str(DONE / plan_file.name))

    update_dashboard(f"Task DONE: {in_progress_file.name}")
    audit_log("task_completed", in_progress_file.name,
              {"plan": f"PLAN_{task_stem}.md"}, "approved", result)


# ---------------------------------------------
# APPROVED FOLDER WATCHER
# ---------------------------------------------
def process_approved(approval_file: Path):
    """
    Human moved file to /Approved -> find In_Progress task -> execute.
    """
    logger.info(f"APPROVED: {approval_file.name}")
    update_dashboard(f"Human approved: {approval_file.name}")

    # Derive task stem from approval filename
    # APPROVAL_TASK_NAME.md -> TASK_NAME
    task_stem = approval_file.stem.replace("APPROVAL_", "", 1)
    in_progress_file = IN_PROGRESS / f"{task_stem}.md"

    audit_log("human_approved", approval_file.name,
              {"task": task_stem}, "approved", "executing")

    # Move approval file to Done
    shutil.move(str(approval_file), str(DONE / approval_file.name))

    # Execute the original task
    if in_progress_file.exists():
        execute_task(in_progress_file, task_stem)
    else:
        # Task file might have different extension or name
        logger.warning(f"In_Progress file not found: {in_progress_file}")
        # Search for any matching file
        matches = list(IN_PROGRESS.glob(f"{task_stem}*"))
        if matches:
            execute_task(matches[0], task_stem)
        else:
            logger.error(f"No In_Progress file found for: {task_stem}")
            update_dashboard(f"ERROR: Could not find task for approval: {approval_file.name}")


def process_rejected(rejection_file: Path):
    """
    Human moved file to /Rejected -> log and close task.
    """
    logger.info(f"REJECTED: {rejection_file.name}")

    task_stem = rejection_file.stem.replace("APPROVAL_", "", 1)
    in_progress_file = IN_PROGRESS / f"{task_stem}.md"

    # Move rejected approval to Done (as rejected)
    done_name = f"REJECTED_{rejection_file.name}"
    shutil.move(str(rejection_file), str(DONE / done_name))

    # Move original task to Done as well
    if in_progress_file.exists():
        done_task = f"REJECTED_{in_progress_file.name}"
        shutil.move(str(in_progress_file), str(DONE / done_task))

    update_dashboard(f"Task REJECTED by human: {rejection_file.name}")
    audit_log("human_rejected", rejection_file.name,
              {"task": task_stem}, "rejected", "closed")


# ---------------------------------------------
# MAIN CONTINUOUS LOOP (The Orchestrator Heart)
# ---------------------------------------------
def run():
    """
    Main loop -- runs continuously, polling all watched folders.
    PDF Section 2B: Perception -> Reasoning -> Action -> Done
    """
    logger.info("Personal AI Employee Orchestrator started!")
    logger.info(f"   Vault Path  : {VAULT_PATH.resolve()}")
    logger.info(f"   Dry Run     : {DRY_RUN}")
    logger.info(f"   Poll Interval: {POLL_INTERVAL}s")
    logger.info(f"   Log File    : {log_file}")
    logger.info("-" * 60)

    init_vault()

    # Track already-seen files to avoid reprocessing
    processed = set()

    while True:
        try:
            # -- WATCH: /Needs_Action -> new tasks
            for task_file in sorted(NEEDS_ACTION.glob("*.md")):
                if task_file.name not in processed:
                    processed.add(task_file.name)
                    try:
                        process_task(task_file)
                    except Exception as e:
                        logger.error(f"Error processing {task_file.name}: {e}")
                        audit_log("error", task_file.name, {}, "error", str(e))

            # -- WATCH: /Approved -> human approved tasks
            for approval_file in sorted(APPROVED.glob("*.md")):
                if approval_file.name not in processed:
                    processed.add(approval_file.name)
                    try:
                        process_approved(approval_file)
                    except Exception as e:
                        logger.error(f"Error on approval {approval_file.name}: {e}")

            # -- WATCH: /Rejected -> human rejected tasks
            for rejection_file in sorted(REJECTED.glob("*.md")):
                if rejection_file.name not in processed:
                    processed.add(rejection_file.name)
                    try:
                        process_rejected(rejection_file)
                    except Exception as e:
                        logger.error(f"Error on rejection {rejection_file.name}: {e}")

            time.sleep(POLL_INTERVAL)

        except KeyboardInterrupt:
            logger.info("\nOrchestrator stopped by user.")
            break
        except Exception as e:
            logger.error(f"Orchestrator loop error: {e}")
            time.sleep(POLL_INTERVAL)


# ---------------------------------------------
# ENTRY POINT
# ---------------------------------------------
if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Personal AI Employee - Master Orchestrator"
    )
    parser.add_argument(
        "--vault", type=str,
        default=str(VAULT_PATH),
        help="Path to your Obsidian vault"
    )
    parser.add_argument(
        "--dry-run", action="store_true", default=True,
        help="Dry run mode (no real actions taken). Default: ON for safety."
    )
    parser.add_argument(
        "--live", action="store_true", default=False,
        help="Live mode -- execute real actions (DISABLE dry-run)"
    )
    parser.add_argument(
        "--interval", type=int, default=POLL_INTERVAL,
        help=f"Polling interval in seconds (default: {POLL_INTERVAL})"
    )
    args = parser.parse_args()

    # Update globals from args
    VAULT_PATH = Path(args.vault)
    NEEDS_ACTION    = VAULT_PATH / "Needs_Action"
    IN_PROGRESS     = VAULT_PATH / "In_Progress"
    PLANS           = VAULT_PATH / "Plans"
    PENDING_APPROVAL= VAULT_PATH / "Pending_Approval"
    APPROVED        = VAULT_PATH / "Approved"
    REJECTED        = VAULT_PATH / "Rejected"
    DONE            = VAULT_PATH / "Done"
    LOGS            = VAULT_PATH / "Logs"
    DASHBOARD       = VAULT_PATH / "Dashboard.md"
    HANDBOOK        = VAULT_PATH / "Company_Handbook.md"
    POLL_INTERVAL   = args.interval
    # --live flag overrides everything; otherwise respect .env DRY_RUN
    if args.live:
        DRY_RUN = False
    else:
        DRY_RUN = os.getenv("DRY_RUN", "true").lower() == "true"

    if not DRY_RUN:
        logger.warning("LIVE MODE ENABLED -- Real actions will be taken!")

    run()
