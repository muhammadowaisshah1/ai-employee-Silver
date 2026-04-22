# Skill: LinkedIn Watcher

> **Silver Tier Agent Skill**
> All AI functionality in this project is implemented as an Agent Skill.

---

## What It Does

Monitors **LinkedIn** every **5 minutes** for two types of activity:

| Activity | Where it checks | What it captures |
|----------|----------------|-----------------|
| Connection requests | `/mynetwork/invitation-manager/` | Sender name, headline/job title |
| Unread messages | `/messaging/` | Sender name, message preview |

For each new item it creates a structured `.md` action file in `Needs_Action/` so you can
review and decide whether to accept, reply, or ignore — without needing to log into LinkedIn.

No connections are accepted, no messages are sent. This skill is **read-only**.

---

## How to Start

### Prerequisites

```bash
pip install playwright python-dotenv
python -m playwright install chromium
```

Complete the session setup (see section below) before running for the first time.

### Normal start

```bash
python linkedin_watcher.py
```

### Via PM2 (recommended — auto-restarts on crash)

```bash
pm2 start ecosystem.config.js --only linkedin-watcher
pm2 logs linkedin-watcher
```

### Via schedule.bat (Windows, at logon)

```bat
D:\Digital_FTEs\Silver Tier\schedule.bat
```

---

## Required Environment Variables

| Variable | Required | Description | Example |
|----------|----------|-------------|---------|
| `VAULT_PATH` | Yes | Absolute path to vault root | `D:/Digital_FTEs/Silver Tier/AI_Employee_Vault` |
| `LINKEDIN_SESSION_PATH` | Yes | Playwright persistent session directory | `D:/Digital_FTEs/Silver Tier/.linkedin_session` |
| `LINKEDIN_EMAIL` | No | LinkedIn email (fallback if session expires) | `you@example.com` |
| `LINKEDIN_PASSWORD` | No | LinkedIn password (fallback only) | stored in `.env`, never committed |

> `LINKEDIN_EMAIL` and `LINKEDIN_PASSWORD` are optional. The watcher prefers the saved session.
> They are only used if the session expires and auto-login is needed.

Set them in PowerShell:

```powershell
$env:VAULT_PATH            = "D:/Digital_FTEs/Silver Tier/AI_Employee_Vault"
$env:LINKEDIN_SESSION_PATH = "D:/Digital_FTEs/Silver Tier/.linkedin_session"
$env:LINKEDIN_EMAIL        = "you@example.com"
$env:LINKEDIN_PASSWORD     = "yourpassword"
python linkedin_watcher.py
```

Or use a `.env` file (loaded automatically by `python-dotenv`):

```ini
VAULT_PATH=D:/Digital_FTEs/Silver Tier/AI_Employee_Vault
LINKEDIN_SESSION_PATH=D:/Digital_FTEs/Silver Tier/.linkedin_session
LINKEDIN_EMAIL=you@example.com
LINKEDIN_PASSWORD=yourpassword
```

---

## Session Setup — First Time Only

The session is a Playwright persistent browser profile. Once saved it survives restarts.
LinkedIn typically invalidates it after **30–90 days** of inactivity.

**Step 1** — Set env vars (see above)

**Step 2** — Run the watcher once manually in a visible terminal:

```bash
python linkedin_watcher.py
```

A Chromium browser opens and navigates to LinkedIn. If the session is empty or expired, it
will attempt to log in using `LINKEDIN_EMAIL` and `LINKEDIN_PASSWORD`.

**Step 3** — If LinkedIn requires a CAPTCHA or 2FA verification:
- Complete it manually in the browser window
- The watcher will detect the feed loaded and continue automatically

**Step 4** — Verify the session was saved:

```powershell
Get-ChildItem "D:\Digital_FTEs\Silver Tier\.linkedin_session" | Measure-Object | Select-Object Count
```

Count > 0 means the session is saved. Future runs use it without logging in again.

**If the session expires** (browser shows login page on each run):

1. Delete the session directory contents:
   ```powershell
   Remove-Item "D:\Digital_FTEs\Silver Tier\.linkedin_session\*" -Recurse -Force
   ```
2. Set `LINKEDIN_EMAIL` and `LINKEDIN_PASSWORD` in `.env`
3. Run `python linkedin_watcher.py` once manually to re-authenticate

---

## Rate Limiting — Don't Spam LinkedIn

LinkedIn actively detects and blocks automated access. The watcher is configured to
be conservative by design:

| Behaviour | Value | Why |
|-----------|-------|-----|
| Polling interval | **300 seconds (5 minutes)** | Avoids triggering LinkedIn's bot detection |
| Page wait after navigation | 3 seconds | Mimics human browsing speed |
| Single-account, read-only | Yes | No posting, no accepting, no messaging |
| Human-like user agent | Chrome/145.0.0.0 on Windows 10 | Matches a real browser |

**Do not lower the polling interval below 5 minutes.** LinkedIn rate-limits and may
temporarily restrict accounts that poll too frequently.

**Additional precautions already in the code:**
- Uses Playwright's persistent context (same session cookies as a real browser)
- Navigates to LinkedIn's actual pages rather than calling internal APIs
- Waits for DOM content to load before reading elements

---

## Output Format

Each new item produces one `.md` file in `<VAULT_PATH>/Needs_Action/`.

### Filename pattern

```
YYYYMMDD_HHMMSS_linkedin_<type>_<name>.md
```

Examples:
```
20260219_141500_linkedin_connection_request_Sana_Ahmed.md
20260219_143200_linkedin_message_John_Smith.md
```

### Connection request file

```markdown
---
type: linkedin
subtype: connection_request
from: Sana Ahmed
headline: Head of Marketing at TechCorp
priority: medium
status: pending
created: 2026-02-19 14:15:00
---

# LinkedIn Connection Request: Sana Ahmed

## Details
| Field    | Value                        |
|----------|------------------------------|
| From     | Sana Ahmed                   |
| Headline | Head of Marketing at TechCorp |
| Type     | Connection Request            |
| Time     | 2026-02-19 14:15:00          |

---

## Suggested Actions
- [ ] View profile on LinkedIn
- [ ] Accept connection request
- [ ] Ignore / decline
- [ ] Send a personalized note after accepting
```

### Message file

```markdown
---
type: linkedin
subtype: message
from: John Smith
priority: medium
status: pending
created: 2026-02-19 14:32:00
---

# LinkedIn Message: John Smith

## Details
| Field   | Value                            |
|---------|----------------------------------|
| From    | John Smith                       |
| Preview | Hi, I wanted to follow up on...  |
| Type    | Direct Message                   |
| Time    | 2026-02-19 14:32:00              |

## Message Preview
> Hi, I wanted to follow up on our conversation...
```

### Deduplication

Each item gets a unique ID: `conn_{hash(name+headline)}` or `msg_{hash(name+preview)}`.
IDs are saved to `Logs/processed_linkedin.json` — the same item is never flagged twice.

---

## How to Test It

### 1. Confirm env vars

```bash
python -c "
import os
print('VAULT_PATH            :', os.environ.get('VAULT_PATH', 'NOT SET'))
print('LINKEDIN_SESSION_PATH :', os.environ.get('LINKEDIN_SESSION_PATH', 'NOT SET'))
"
```

### 2. Confirm session exists

```powershell
Get-ChildItem "D:\Digital_FTEs\Silver Tier\.linkedin_session" | Measure-Object | Select-Object Count
```

### 3. Trigger a test connection request

Ask a colleague to send you a LinkedIn connection request. The watcher detects it within 5 minutes.
Check `AI_Employee_Vault/Needs_Action/` for the new file.

### 4. Check the log

```
Logs/linkedin_watcher.log
```

Expected output on a successful cycle:

```
2026-02-19 14:15:00 | INFO | LinkedInWatcher | Launching Chromium with persistent context...
2026-02-19 14:15:05 | INFO | LinkedInWatcher | Already logged in via saved session.
2026-02-19 14:15:08 | INFO | LinkedInWatcher | Found 1 new connection request(s).
2026-02-19 14:15:08 | INFO | LinkedInWatcher | Created action file: 20260219_141508_linkedin_connection_request_Sana_Ahmed.md
2026-02-19 14:15:11 | INFO | LinkedInWatcher | Found 0 unread message(s).
```

### 5. Via PM2

```bash
pm2 logs linkedin-watcher --lines 30
```

---

## Common Errors and Fixes

| Error | Cause | Fix |
|-------|-------|-----|
| `VAULT_PATH is not set. Exiting.` | Env var missing | Set `VAULT_PATH` before running |
| `LINKEDIN_SESSION_PATH is not set. Exiting.` | Env var missing | Set `LINKEDIN_SESSION_PATH` before running |
| `Login timed out. LinkedIn may require CAPTCHA` | LinkedIn challenge on new login | Run manually once and complete the CAPTCHA in the browser window |
| `Login required but LINKEDIN_EMAIL / LINKEDIN_PASSWORD not set` | Session expired, no fallback credentials | Add `LINKEDIN_EMAIL` and `LINKEDIN_PASSWORD` to `.env` |
| Browser opens but keeps returning to login page | Session not persisted correctly | Delete session dir contents and re-authenticate manually |
| `Timeout loading connection requests page` | LinkedIn DOM change or slow load | Temporary; the watcher retries next cycle in 5 minutes |
| `Error parsing invitation` | LinkedIn changed its DOM selectors | Update selectors in `_check_connection_requests()` |
| `Error parsing message thread` | LinkedIn changed its messaging DOM | Update selectors in `_check_messages()` |
| No files created despite new messages | Dedup ID collision | Delete `Logs/processed_linkedin.json` to reset; items will re-appear once |
| `pm2 logs` shows repeated restarts | `LINKEDIN_SESSION_PATH` not set in PM2 env | Verify `ecosystem.config.js` has `LINKEDIN_SESSION_PATH` |

---

## Security Note — LinkedIn Terms of Service

> **Read this before deploying.**

LinkedIn's Terms of Service, Section 8.2, prohibit:
> "Scrape or crawl LinkedIn or use other automated means to access LinkedIn,
> copy profiles, data, or other information"

**What this skill does that may conflict with LinkedIn ToS:**
- Automates Playwright to read the invitation and messaging pages
- Reads connection requests and message previews programmatically

**Lower-risk alternatives:**
- **LinkedIn API** (requires LinkedIn partner approval — not available for personal projects)
- **Manual review** — open LinkedIn every few hours yourself

**Practical risk for personal use:**
- Read-only, single account, 5-minute polling is low risk in practice
- LinkedIn blocks high-frequency scrapers; 5-minute intervals are rarely flagged
- Do not reduce the poll interval below 5 minutes
- Use at your own discretion; this project takes no responsibility for account restrictions

---

## File Relationships

```
Silver Tier/
├── base_watcher.py                   <- Abstract base class
├── linkedin_watcher.py               <- This skill's entry point
├── ecosystem.config.js               <- PM2 config (LINKEDIN_SESSION_PATH set here)
├── .linkedin_session/                <- Playwright persistent session (never committed)
├── .env                              <- LINKEDIN_EMAIL, LINKEDIN_PASSWORD (never committed)
├── Logs/
│   ├── linkedin_watcher.log          <- Rotating log (5 MB x 3 backups)
│   └── processed_linkedin.json       <- Deduplication registry
└── AI_Employee_Vault/
    └── Needs_Action/
        ├── *_linkedin_connection_request_*.md
        └── *_linkedin_message_*.md
```

---

## Skill Metadata

| Field | Value |
|-------|-------|
| Skill ID | `linkedin_watcher` |
| Tier | Silver |
| Language | Python 3.10+ |
| Browser | Playwright Chromium (persistent, non-headless) |
| Access level | Read-only (LinkedIn), Write (local vault) |
| Polling interval | 300 seconds (5 minutes) |
| Monitors | Connection requests + unread messages |
| Session storage | `.linkedin_session/` (Chromium profile) |
| Human approval | Required for all replies and connection accepts |
