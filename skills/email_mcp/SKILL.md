# Skill: Email MCP

> **Silver Tier Agent Skill**
> All AI functionality in this project is implemented as an Agent Skill.

---

## What It Does

Exposes three Gmail operations as **MCP tools** that Claude Code and the AI Employee
pipeline can call directly:

| Tool | What it does |
|------|-------------|
| `send_email` | Send an email immediately via Gmail API |
| `draft_email` | Save a Gmail draft without sending |
| `search_emails` | Search the inbox using Gmail query syntax |

The server runs as a local subprocess (`node index.js`) that Claude Code spawns
automatically via stdio transport. No web server, no open ports.

All **outbound actions** (`send_email`) go through the Human-in-the-Loop (HITL)
approval workflow before they reach this server. `draft_email` and `search_emails`
may be called directly without approval.

---

## Prerequisites

### Install Node dependencies

```bash
cd "D:/Digital_FTEs/Silver Tier/mcp-servers/email-mcp"
npm install
```

### Obtain Gmail OAuth2 credentials

1. Go to [Google Cloud Console](https://console.cloud.google.com/) → APIs & Services → Credentials
2. Create an **OAuth 2.0 Client ID** (Desktop app type)
3. Download `credentials.json` → save to `D:/Digital_FTEs/Silver Tier/credentials.json`
4. Enable the **Gmail API** for your project

### Generate the initial token

```bash
# Run from the Silver Tier project root
python gmail_watcher.py   # opens browser OAuth2 flow on first run
```

A `token.json` file is created next to `credentials.json`. The MCP server
auto-refreshes it when it expires — you should not need to repeat this step.

### Required environment variables

| Variable | Description | Example |
|----------|-------------|---------|
| `GMAIL_CREDENTIALS` | Path to `credentials.json` | `D:/Digital_FTEs/Silver Tier/credentials.json` |
| `GMAIL_TOKEN` | Path to `token.json` | `D:/Digital_FTEs/Silver Tier/token.json` |

---

## Registering with Claude Code

The MCP server is registered in Claude Code's global settings file:

```
C:\Users\ADMIN\.claude\settings.json
```

Add the following entry under `mcpServers`:

```json
{
  "mcpServers": {
    "email-mcp": {
      "command": "node",
      "args": ["D:/Digital_FTEs/Silver Tier/mcp-servers/email-mcp/index.js"],
      "env": {
        "GMAIL_CREDENTIALS": "D:/Digital_FTEs/Silver Tier/credentials.json",
        "GMAIL_TOKEN":       "D:/Digital_FTEs/Silver Tier/token.json"
      }
    }
  }
}
```

After saving, restart Claude Code. Verify registration:

```bash
claude mcp list
```

Expected output:
```
email-mcp: node D:/Digital_FTEs/Silver Tier/mcp-servers/email-mcp/index.js
```

---

## Available MCP Tools

### `send_email`

Send an email immediately. **Requires human approval before the approval handler
calls this tool.**

**Input schema:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `to` | string | Yes | Recipient email address |
| `subject` | string | Yes | Email subject line |
| `body` | string | Yes | Plain-text email body |
| `html_body` | string | No | Optional HTML version of the body |

**Success response:**

```json
{
  "success": true,
  "messageId": "19c41e56e49e1947",
  "threadId":  "19c41e56e49e1947",
  "to":        "recipient@example.com",
  "subject":   "Your subject"
}
```

**Error response:**

```json
{
  "content": [{ "type": "text", "text": "Error: Failed to send email to ...: <reason>" }],
  "isError": true
}
```

---

### `draft_email`

Save a Gmail draft without sending. No approval required.

**Input schema:**

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `to` | string | Yes | Recipient email address |
| `subject` | string | Yes | Email subject line |
| `body` | string | Yes | Plain-text email body |
| `html_body` | string | No | Optional HTML version of the body |

**Success response:**

```json
{
  "success":   true,
  "draftId":   "r9012345678",
  "messageId": "19c41e56e49e1947",
  "to":        "recipient@example.com",
  "subject":   "Your subject"
}
```

The draft appears in Gmail Drafts immediately. Open Gmail to review and send manually.

---

### `search_emails`

Search the inbox using Gmail's native query syntax.

**Input schema:**

| Parameter | Type | Required | Default | Description |
|-----------|------|----------|---------|-------------|
| `query` | string | Yes | — | Gmail search query |
| `max_results` | integer (1–50) | No | 10 | Max messages to return |

**Gmail query examples:**

| Query | What it finds |
|-------|--------------|
| `is:unread` | All unread messages |
| `is:unread is:important` | Unread + important |
| `from:boss@company.com` | All mail from an address |
| `subject:invoice` | Subject contains "invoice" |
| `after:2026/01/01 before:2026/02/01` | Date range |
| `label:INBOX is:unread` | Unread inbox only |

**Success response:**

```json
{
  "emails": [
    {
      "id":      "19c41e56e49e1947",
      "from":    "sender@example.com",
      "to":      "you@example.com",
      "subject": "Invoice #1042",
      "date":    "Thu, 19 Feb 2026 14:15:00 +0000",
      "snippet": "Please find attached the invoice for...",
      "labels":  ["INBOX", "UNREAD", "IMPORTANT"]
    }
  ],
  "total": 1,
  "query": "is:unread subject:invoice"
}
```

Returns `{"emails": [], "total": 0, "query": "..."}` when no messages match.

---

## How Claude Code Calls These Tools

### Transport: stdio

Claude Code spawns `node index.js` as a subprocess. All communication uses
newline-delimited JSON-RPC over the process's stdin/stdout. The server logs
diagnostic output to **stderr only**, keeping the stdio channel clean.

### MCP handshake sequence

Every session begins with this exchange (handled automatically by Claude Code):

```
Client → Server:  {"jsonrpc":"2.0","id":1,"method":"initialize",
                   "params":{"protocolVersion":"2024-11-05","capabilities":{},
                             "clientInfo":{"name":"claude-code","version":"..."}}}

Server → Client:  {"jsonrpc":"2.0","id":1,"result":{"protocolVersion":"2024-11-05",
                   "capabilities":{"tools":{}},"serverInfo":{"name":"email-mcp-server"}}}

Client → Server:  {"jsonrpc":"2.0","method":"notifications/initialized"}
```

### Tool discovery

```
Client → Server:  {"jsonrpc":"2.0","id":2,"method":"tools/list"}

Server → Client:  {"jsonrpc":"2.0","id":2,"result":{"tools":[
                    {"name":"send_email",   "description":"...","inputSchema":{...}},
                    {"name":"draft_email",  "description":"...","inputSchema":{...}},
                    {"name":"search_emails","description":"...","inputSchema":{...}}
                  ]}}
```

### Tool call

```
Client → Server:  {"jsonrpc":"2.0","id":3,"method":"tools/call",
                   "params":{"name":"search_emails",
                             "arguments":{"query":"is:unread","max_results":5}}}

Server → Client:  {"jsonrpc":"2.0","id":3,"result":{"content":[{"type":"text","text":"{...}"}]}}
```

### How the approval handler calls it

`approval_handler.py` spawns the MCP server as a subprocess and injects the
JSON-RPC handshake + tool call programmatically. This is the path taken when a
human approves an `email_send` action:

```python
# Simplified from approval_handler.py
subprocess.run(
    ["node", "mcp-servers/email-mcp/index.js"],
    input=MCP_INIT + tool_request,
    capture_output=True,
    timeout=30,
    env={"GMAIL_CREDENTIALS": ..., "GMAIL_TOKEN": ...}
)
```

The 30-second timeout applies to each individual tool call.

---

## Approval Workflow

All `send_email` calls go through the HITL approval system before execution.

### Full flow

```
Orchestrator / Watcher
        │
        ▼
  Creates approval file
  AI_Employee_Vault/Pending_Approval/
  YYYYMMDD_HHMMSS_email_send_*.md
        │
        ▼
  approval_handler.py detects file (watchdog)
  → Desktop notification sent to human
  → Entry logged in Logs/approvals.json (status: pending)
  → Dashboard.md updated
        │
     Human reviews in Obsidian
        │
     ┌──┴──────────────────┐
     │                     │
  Move to                Move to
  Approved/              Rejected/
     │                     │
     ▼                     ▼
  Security check      Log reason
  Rate limit check    Archive to Done/Rejected/
  Execute via MCP     Update Dashboard
  Archive to Done/
  Approvals/
  Notify human (done / failed)
```

### Approval file format

Created by the orchestrator in `AI_Employee_Vault/Pending_Approval/`:

```markdown
---
action: email_send
to: recipient@example.com
subject: Re: Invoice #1042
body: |
  Hi,

  Thank you for sending over invoice #1042.
  We'll process it within 3 business days.

  Best regards
expires: 2026-02-20 14:00:00
status: pending
created: 2026-02-20 13:00:00
priority: medium
---

# Email Approval Request

## Details
| Field   | Value                   |
|---------|-------------------------|
| Action  | Send Email              |
| To      | recipient@example.com   |
| Subject | Re: Invoice #1042       |
| Expires | 2026-02-20 14:00:00     |

## Suggested Actions
- [ ] Approve — move this file to `Approved/`
- [ ] Reject  — move this file to `Rejected/`

---

## Rejection reason
<!-- Optional: write your reason here before moving to Rejected/ -->
```

### Approval frontmatter fields

| Field | Required | Description |
|-------|----------|-------------|
| `action` | Yes | Must be `email_send` or `email_draft` |
| `to` | Yes | Recipient address (validated before execution) |
| `subject` | Yes | Email subject |
| `body` | Yes | Plain-text body (multiline block with `\|`) |
| `status` | Yes | Must be `pending` when file is created |
| `created` | Yes | ISO datetime; must not be in the future |
| `expires` | No | ISO datetime; defaults to `created + 24h` if omitted |

### Auto-expiry

Approval requests that have not been actioned within **24 hours** are automatically
rejected. The expiry check runs every **5 minutes**. Expired files are archived to
`Done/Rejected/` with the prefix `EXPIRED_`.

---

## Security Checks

`approval_handler.py` runs these checks on every approved file before calling the MCP tool:

| Check | Rule | Action on failure |
|-------|------|-------------------|
| Timestamp sanity | `created` must not be more than 5 minutes in the future | Block + archive as `SECURITY_FAIL_` |
| Expiry limit | `expires` must be ≤ 48 hours after `created` | Block |
| Status field | `status` must still be `pending` | Block (detects replay) |
| Email address | `to` must match `name@domain.tld` format | Block |
| Recipient count | `to` must contain fewer than 20 comma-separated addresses | Block |

Blocked files are archived to `Done/Rejected/SECURITY_FAIL_*.md` and a desktop
notification is sent.

---

## Rate Limits

Two layers of rate limiting apply:

### Layer 1 — Approval handler (enforced in code)

Limits are checked before each MCP tool call. Counts persist in `Logs/rate_limits.json`
and reset when the time window expires.

| Action | Max per window | Window |
|--------|---------------|--------|
| `email_send` | **10** | 1 hour |
| `email_draft` | **20** | 1 hour |
| `linkedin_post` | 5 | 24 hours |
| `whatsapp_reply` | 20 | 1 hour |

When a limit is hit, the action is archived as `RATE_LIMITED_*` and a desktop
notification fires. The file is not retried automatically.

### Layer 2 — Practical daily cap (recommended guideline)

Keep total outbound `send_email` calls below **50 per day** across all sessions.
Gmail's own sending limits are much higher, but staying well under 50/day:
- Avoids triggering Gmail's automated abuse detection
- Keeps the approval audit log manageable
- Matches the intent of a personal AI assistant (not a bulk mailer)

To check today's send count:

```python
import json
from pathlib import Path
from datetime import datetime, date

log = json.loads(Path('AI_Employee_Vault/Logs/approvals.json').read_text())
today = date.today().isoformat()
sends = [
    e for e in log
    if e.get('action_type') == 'email_send'
    and e.get('status') == 'executed'
    and e.get('timestamp', '').startswith(today)
]
print(f'Emails sent today: {len(sends)} / 50')
```

### Resetting a rate limit window

If you need to override a limit after a false positive:

```python
import json
from pathlib import Path

rl_file = Path('AI_Employee_Vault/Logs/rate_limits.json')
rl = json.loads(rl_file.read_text())
del rl['email_send']          # remove only this action's counter
rl_file.write_text(json.dumps(rl, indent=2))
print('email_send rate limit reset.')
```

---

## Error Handling

### MCP server errors

All tool errors are returned as structured MCP error responses (`isError: true`)
rather than exceptions, so the calling code always gets a parseable result.

| Scenario | What happens |
|----------|-------------|
| `GMAIL_CREDENTIALS` not set | Server exits immediately at startup with `[email-mcp ERROR] GMAIL_CREDENTIALS env var is not set.` |
| `credentials.json` file missing | Server exits at startup with path in error message |
| `token.json` missing | Server exits at startup |
| Token expired | OAuth2 client auto-refreshes silently; new token written to `token.json` |
| Token refresh fails | Tool returns `isError: true` with `invalid_grant` or `Token has been expired` |
| Gmail API `403` | Tool returns error: `Failed to send email to ...: Request had insufficient authentication scopes` |
| Gmail API `429` (quota) | Tool returns error; approval handler logs `execution_failed`; no retry |
| MCP subprocess timeout (30s) | `approval_handler.py` returns `{"success": False, "error": "Email MCP timed out (30s)"}` |
| No output from subprocess | `{"success": False, "error": "No output from MCP. stderr: ..."}` |
| Invalid email address | Blocked by security check before MCP is even called |

### Token refresh failure — fix

```bash
# Delete the stale token; OAuth flow re-runs on next python gmail_watcher.py
rm "D:/Digital_FTEs/Silver Tier/token.json"
python gmail_watcher.py   # opens browser to re-authenticate
```

### Quota / 429 errors

Gmail's free quota is 500 messages per day for consumer accounts. The 50/day
guideline keeps you at 10% of quota. If you hit a 429:

1. Wait until midnight UTC for the quota to reset
2. Check `Logs/approvals.json` for the count of `executed` `email_send` actions today
3. Consider reducing the approval handler's `email_send` rate limit

### Diagnosing a failed approval

```bash
# Look for recent execution_failed entries
python -c "
import json
from pathlib import Path
log = json.loads(Path('AI_Employee_Vault/Logs/approvals.json').read_text())
failed = [e for e in log if e['status'] in ('execution_failed','blocked','rate_limited')]
for e in failed[-5:]:
    print(e['timestamp'], e['action_type'], e['status'], e.get('execution_result',''))
"
```

---

## Testing

### 1. Confirm the server starts

```bash
cd "D:/Digital_FTEs/Silver Tier/mcp-servers/email-mcp"
GMAIL_CREDENTIALS=../../credentials.json GMAIL_TOKEN=../../token.json node index.js
```

Expected stderr:
```
[email-mcp] Starting email MCP server...
[email-mcp] Email MCP server connected via stdio. Waiting for requests.
```

Press Ctrl+C to stop.

### 2. Run the test suite

```bash
cd "D:/Digital_FTEs/Silver Tier/mcp-servers/email-mcp"
node test_mcp.js
```

Expected output:
```
============================================================
  Email MCP Server — Standalone Test
============================================================
TEST 1: tools/list
  PASS — All 3 tools found: send_email, draft_email, search_emails

TEST 2: draft_email (creates a real Gmail draft)
  PASS — Draft created!
         draftId   : r9012345678
         messageId : 19c41e56e49e1947
         Check Gmail Drafts to verify.

TEST 3: search_emails (query: is:unread)
  PASS — Found 3 unread email(s).
============================================================
```

The test creates a **real Gmail draft** to `test@example.com`. Check Gmail Drafts
to verify it arrived, then delete it.

### 3. Verify Claude Code sees the tools

```bash
claude mcp list-tools email-mcp
```

Should list `send_email`, `draft_email`, `search_emails`.

### 4. Test the approval workflow (dry run)

```bash
# approval_handler.py runs in dry-run by default — no emails are actually sent
python approval_handler.py

# In another terminal, create a test approval file
python -c "
from pathlib import Path
from datetime import datetime, timedelta

vault = Path('AI_Employee_Vault')
now = datetime.utcnow()
expires = (now + timedelta(hours=1)).strftime('%Y-%m-%d %H:%M:%S')
created = now.strftime('%Y-%m-%d %H:%M:%S')

content = f'''---
action: email_send
to: test@example.com
subject: Test approval
body: This is a dry-run test.
status: pending
created: {created}
expires: {expires}
---
# Test approval
'''
f = vault / 'Pending_Approval' / f'test_approval_{now.strftime(\"%Y%m%d_%H%M%S\")}.md'
f.write_text(content)
print(f'Created: {f}')
"
```

Expected: desktop notification appears, file logged in `Logs/approvals.json`.
Move the file to `AI_Employee_Vault/Approved/` — the handler logs
`[DRY RUN] send_email to=test@example.com` and archives it.

---

## Common Errors and Fixes

| Error | Cause | Fix |
|-------|-------|-----|
| `GMAIL_CREDENTIALS env var is not set.` | Env var missing from MCP config | Add `GMAIL_CREDENTIALS` to `mcpServers.email-mcp.env` in settings.json |
| `credentials.json not found at: ...` | File path wrong or file not downloaded | Download from Google Cloud Console, update path |
| `invalid_grant` in token refresh | `token.json` expired or revoked | Delete `token.json`, re-run `python gmail_watcher.py` |
| `insufficient authentication scopes` | OAuth scopes changed after token was issued | Delete `token.json`, re-run `python gmail_watcher.py` |
| `Email MCP timed out (30s)` | Gmail API slow or network issue | Transient; the next approval run retries automatically |
| `No output from MCP` | `node` not on PATH in the environment | Verify `node --version` works; set full path in settings if needed |
| `claude mcp list` shows no tools | Server not registered or registration failed | Check `~/.claude/settings.json` syntax; restart Claude Code |
| Draft created but body is empty | `body` field missing from approval frontmatter | Ensure `body:` key is present with `\|` for multiline |
| Security check blocks valid request | `created` timestamp in local time vs UTC | Use UTC for `created` and `expires` fields |

---

## File Relationships

```
Silver Tier/
├── mcp-servers/
│   └── email-mcp/
│       ├── index.js              <- MCP server (3 tools)
│       ├── package.json          <- Node dependencies
│       ├── test_mcp.js           <- Standalone test runner
│       └── node_modules/         <- npm packages (never committed)
├── approval_handler.py           <- HITL system (calls MCP via subprocess)
├── credentials.json              <- Google OAuth2 client (never committed)
├── token.json                    <- OAuth2 access + refresh token (never committed)
├── AI_Employee_Vault/
│   ├── Pending_Approval/         <- New approval requests land here
│   │   └── *_email_send_*.md
│   ├── Approved/                 <- Human moves approved files here
│   ├── Rejected/                 <- Human moves rejected files here
│   └── Done/
│       ├── Approvals/            <- Executed + archived
│       └── Rejected/             <- Rejected/expired/blocked + archived
└── Logs/
    ├── approvals.json            <- Full approval audit log
    └── rate_limits.json          <- Rolling rate limit counters
```

---

## Skill Metadata

| Field | Value |
|-------|-------|
| Skill ID | `email_mcp` |
| Tier | Silver |
| Language | Node.js 18+ (server), Python 3.10+ (approval handler) |
| Transport | stdio JSON-RPC (MCP protocol) |
| Gmail API version | v1 |
| Auth | OAuth2 (`credentials.json` + `token.json`) |
| Tools | `send_email`, `draft_email`, `search_emails` |
| Rate limit — send | 10 per hour (code-enforced), 50 per day (guideline) |
| Rate limit — draft | 20 per hour |
| Rate limit — search | No enforced limit |
| Human approval | Required for `send_email`; optional for `draft_email`; not required for `search_emails` |
| Subprocess timeout | 30 seconds per tool call |
| Token refresh | Automatic (written back to `token.json`) |
