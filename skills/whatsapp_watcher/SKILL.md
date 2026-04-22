# Skill: WhatsApp Watcher

> **Silver Tier Agent Skill**
> All AI functionality in this project is implemented as an Agent Skill.

---

## What It Does

Monitors **WhatsApp Web** every **30 seconds** for unread messages that contain priority keywords.
For each matching message it creates a structured `.md` action file inside the vault's `Needs_Action/`
folder so the human owner can review and decide on a reply.

No messages are sent, deleted, or modified automatically. This skill is **read-only**.

---

## How to Start

### Prerequisites

Install Python dependencies:

```bash
pip install playwright
python -m playwright install chromium
```

Set the required environment variables, then complete first-time session setup (see section below).

### First-time session setup (required before first run)

```bash
python whatsapp_setup.py
```

A visible Chromium browser opens. Follow the on-screen instructions to scan the QR code with
your phone. The session is saved to `.whatsapp_session/` — subsequent runs skip this step.

### Normal start

```bash
python whatsapp_watcher.py
```

The browser window opens (non-headless) and stays open while the watcher polls.

### Start via PM2 (recommended)

```bash
pm2 start ecosystem.config.js --only whatsapp-watcher
pm2 logs whatsapp-watcher
```

### Start via schedule.bat (Windows, at logon)

The `schedule.bat` script starts the watcher automatically. To run it manually:

```bat
D:\Digital_FTEs\Silver Tier\schedule.bat
```

---

## Required Environment Variables

| Variable | Description | Example value |
|----------|-------------|---------------|
| `VAULT_PATH` | Absolute path to the root of your vault | `D:/Digital_FTEs/Silver Tier/AI_Employee_Vault` |
| `WHATSAPP_SESSION_PATH` | Absolute path to the Playwright session directory | `D:/Digital_FTEs/Silver Tier/.whatsapp_session` |

Set them in PowerShell before running:

```powershell
$env:VAULT_PATH             = "D:/Digital_FTEs/Silver Tier/AI_Employee_Vault"
$env:WHATSAPP_SESSION_PATH  = "D:/Digital_FTEs/Silver Tier/.whatsapp_session"
python whatsapp_watcher.py
```

> The watcher exits immediately with a critical log message if either variable is missing.

---

## Session Setup — Step by Step

The first-time QR scan is required once per machine. After that, the session persists until:
- You log out of WhatsApp Web manually
- WhatsApp invalidates the session (typically after ~14 days of inactivity)

**Step 1** — Set the environment variable:
```powershell
$env:WHATSAPP_SESSION_PATH = "D:/Digital_FTEs/Silver Tier/.whatsapp_session"
```

**Step 2** — Run the setup script:
```bash
python whatsapp_setup.py
```

**Step 3** — On your phone:
1. Open WhatsApp
2. Tap **Menu (three dots)** → **Linked Devices**
3. Tap **Link a Device**
4. Point your camera at the QR code in the browser

**Step 4** — Wait for the terminal to show `SETUP COMPLETE`. The session is saved to:
```
D:\Digital_FTEs\Silver Tier\.whatsapp_session\
```

**Step 5** — Verify session files exist:
```powershell
Get-ChildItem "D:\Digital_FTEs\Silver Tier\.whatsapp_session" | Select-Object Name, Length
```
You should see browser profile files (e.g., `Default/`, `Local State`).

---

## Keywords List (Configurable)

These keywords are defined in `whatsapp_watcher.py` at line 53:

```python
self.keywords = ['urgent', 'asap', 'invoice', 'payment', 'help']
```

A message is flagged if **any** of these keywords appear (case-insensitive) in the unread message preview.

| Keyword | Category |
|---------|----------|
| `urgent` | Time-sensitive |
| `asap` | Time-sensitive |
| `invoice` | Financial |
| `payment` | Financial |
| `help` | Support request |

**To add or change keywords**, edit `whatsapp_watcher.py` line 53:

```python
# Example: add 'deadline' and 'contract', remove 'help'
self.keywords = ['urgent', 'asap', 'invoice', 'payment', 'deadline', 'contract']
```

Then restart the watcher:
```bash
pm2 restart whatsapp-watcher
```

---

## Output Format

Each matched message produces one `.md` file in `<VAULT_PATH>/Needs_Action/`.

### Filename pattern

```
YYYYMMDD_HHMMSS_whatsapp_<contact-name>.md
```

Example: `20260219_141500_whatsapp_John_Smith.md`

### File structure

```markdown
---
type: whatsapp
from: John Smith
keywords_found: urgent, payment
priority: high
status: pending
created: 2026-02-19 14:15:00
---

# WhatsApp: John Smith

## Details
| Field    | Value                       |
|----------|-----------------------------|
| From     | John Smith                  |
| Keywords | urgent, payment             |
| Priority | High                        |
| Time     | 2026-02-19 14:15:00         |

## Message
> Hi, urgent — please confirm the payment by today

---

## Suggested Actions
- [ ] Read full conversation in WhatsApp
- [ ] Reply to sender
- [ ] Delegate to appropriate team member
- [ ] Schedule follow-up
- [ ] No action needed — close this note

---

## Notes
<!-- Add any notes or context here -->
```

### Deduplication

Each message gets a unique ID: `{contact}_{hash(message_text)}`.
Processed IDs are saved to `Logs/processed_whatsapp.json` so the same message is never
flagged twice, even after a restart.

---

## How to Test It

### 1. Confirm environment variables are set

```bash
python -c "
import os
print('VAULT_PATH            :', os.environ.get('VAULT_PATH', 'NOT SET'))
print('WHATSAPP_SESSION_PATH :', os.environ.get('WHATSAPP_SESSION_PATH', 'NOT SET'))
"
```

### 2. Confirm session exists

```powershell
Get-ChildItem "D:\Digital_FTEs\Silver Tier\.whatsapp_session" | Measure-Object | Select-Object Count
```
Count should be greater than 0. If 0, re-run `whatsapp_setup.py`.

### 3. Trigger a test message

Ask someone to send you a WhatsApp message containing the word `urgent`.
The watcher picks it up within 30 seconds. Check:

```
AI_Employee_Vault/Needs_Action/
```

### 4. Check the log

```
Logs/whatsapp_watcher.log
```

Expected output on a successful cycle:

```
2026-02-19 14:15:00 | INFO     | WhatsAppWatcher | Launching Chromium with persistent context...
2026-02-19 14:15:05 | INFO     | WhatsAppWatcher | Found 1 unread chat(s), scanning for keywords...
2026-02-19 14:15:05 | INFO     | WhatsAppWatcher | Found 1 message(s) with keywords.
2026-02-19 14:15:05 | INFO     | WhatsAppWatcher | Created action file: 20260219_141505_whatsapp_John_Smith.md
```

### 5. Check via PM2

```bash
pm2 logs whatsapp-watcher --lines 30
```

---

## Common Errors and Fixes

| Error | Cause | Fix |
|-------|-------|-----|
| `VAULT_PATH is not set. Exiting.` | Environment variable missing | Set `VAULT_PATH` before running |
| `WHATSAPP_SESSION_PATH is not set. Exiting.` | Environment variable missing | Set `WHATSAPP_SESSION_PATH` before running |
| `Timed out waiting for WhatsApp Web` | Session expired or first run without setup | Run `python whatsapp_setup.py` to re-scan QR code |
| Browser opens but shows QR code on every run | Session not saved (setup incomplete) | Re-run `whatsapp_setup.py`, wait for `SETUP COMPLETE` message |
| `Error reading chat element` | WhatsApp changed its DOM structure | Update selectors in `whatsapp_watcher.py` → `CHAT_SELECTORS` |
| `Failed to launch browser` | Playwright not installed or Chromium missing | Run `python -m playwright install chromium` |
| No `.md` files created despite unread messages | Keywords not in message preview | Check `self.keywords` list; message preview may be truncated |
| `Could not load processed IDs — starting fresh` | `Logs/processed_whatsapp.json` corrupt | Delete the file; previously seen messages may re-appear once |
| Watcher crashes after a few hours | Playwright browser memory leak | PM2 `max_memory_restart: 600M` will auto-restart it |
| `pm2 logs` shows 10+ restarts | WHATSAPP_SESSION_PATH missing from PM2 env | Check `ecosystem.config.js` — ensure `WHATSAPP_SESSION_PATH` is set |

---

## Security Note — WhatsApp Terms of Service

> **Read this before deploying.**

WhatsApp's Terms of Service **prohibit automated or bulk access** to the platform:

> "You may not... use our Services to send automated messages" and "You may not reverse engineer, alter or modify... our software."
> — WhatsApp Terms of Service, Section 4

**What this skill does that may conflict with WhatsApp ToS:**
- Automates a web browser to access WhatsApp Web (a form of scraping)
- Reads message content programmatically without WhatsApp's official API

**Lower-risk alternatives provided by Meta/WhatsApp:**
- **WhatsApp Business API** (via Meta) — official, approved for automated monitoring; requires business verification
- **WhatsApp Business Platform** (via cloud.api.whatsapp.com) — recommended for production use

**Practical risk level for personal use:**
- This skill reads messages only — it does not send, bulk-message, or scrape contacts
- Personal, single-account use for productivity monitoring is low risk in practice
- WhatsApp has banned accounts for high-volume automation; single-account read-only use is rarely flagged
- Use at your own discretion; this project takes no responsibility for account restrictions

**If you want a ToS-compliant solution**, replace this skill with the WhatsApp Business Cloud API.

---

## File Relationships

```
Silver Tier/
├── base_watcher.py                  <- Abstract base class (all watchers inherit this)
├── whatsapp_watcher.py              <- This skill's entry point
├── whatsapp_setup.py                <- First-time QR code setup
├── ecosystem.config.js              <- PM2 config (WHATSAPP_SESSION_PATH is set here)
├── .whatsapp_session/               <- Playwright persistent session (never committed)
├── Logs/
│   ├── whatsapp_watcher.log         <- Rotating log (5 MB x 3 backups)
│   └── processed_whatsapp.json      <- Deduplication registry
└── AI_Employee_Vault/
    └── Needs_Action/
        └── *_whatsapp_*.md          <- Output files created by this skill
```

---

## Skill Metadata

| Field | Value |
|-------|-------|
| Skill ID | `whatsapp_watcher` |
| Tier | Silver |
| Language | Python 3.10+ |
| Browser | Playwright Chromium (persistent, non-headless) |
| Access level | Read-only (WhatsApp), Write (local vault) |
| Polling interval | 30 seconds |
| Session storage | `.whatsapp_session/` (Chromium profile) |
| Human approval | Required for all replies (see `approval_handler.py`) |
| Keywords (default) | urgent, asap, invoice, payment, help |
