# Skill: Gmail Watcher

> **Panaversity Hackathon — Bronze Tier Agent Skill**
> All AI functionality in this project is implemented as an Agent Skill.

---

## What It Does

Monitors a Gmail inbox every 120 seconds for emails that are **unread** and marked **important**.
For each qualifying email it creates a structured `.md` action file inside the vault's `Needs_Action/`
folder so the human owner can review and act on it — or delegate further handling to another agent.

No emails are ever modified, deleted, or replied to automatically. This skill is **read-only**.

---

## How to Start

### Prerequisites

Install Python dependencies:

```bash
pip install google-auth google-auth-oauthlib google-auth-httplib2 google-api-python-client
```

Set the required environment variables (see section below), then run:

```bash
python gmail_watcher.py
```

On first run a browser window will open for Google OAuth2 login. After you approve access,
a `token.json` file is saved next to the script — subsequent runs skip the browser entirely.

### Running in the Background (Windows)

```bash
start /B pythonw gmail_watcher.py
```

### Running as a Scheduled Task (Windows Task Scheduler)

- Program: `python`
- Arguments: `"D:\Digital_FTEs\Bronze Tier\gmail_watcher.py"`
- Start in: `D:\Digital_FTEs\Bronze Tier`

---

## Required Environment Variables

| Variable     | Description                                             | Example value                                      |
|--------------|---------------------------------------------------------|----------------------------------------------------|
| `VAULT_PATH` | Absolute path to the root of your Obsidian vault        | `D:/Digital_FTEs/Bronze Tier/AI_Employee_Vault`    |
| `GMAIL_CREDS`| Absolute path to the OAuth2 credentials JSON file      | `D:/Digital_FTEs/Bronze Tier/credentials.json`     |

Set them in `.env` (loaded manually before running) or export them in your shell:

```bash
# Windows PowerShell
$env:VAULT_PATH  = "D:/Digital_FTEs/Bronze Tier/AI_Employee_Vault"
$env:GMAIL_CREDS = "D:/Digital_FTEs/Bronze Tier/credentials.json"
python gmail_watcher.py
```

> **Note:** The watcher will exit immediately with a descriptive error if either variable is missing.

---

## Output Format

Each processed email produces one `.md` file in `<VAULT_PATH>/Needs_Action/`.

### Filename pattern

```
YYYYMMDD_HHMMSS_<sender-domain>_<subject-slug>.md
```

Example: `20260218_131500_github.com_Action_required_in_your_repo.md`

### File structure

```markdown
---
type: action-required
source: Gmail
created: 2026-02-18 13:15:00
email_id: 19c41e56e49e1947
---

# Email: Action required in your repo

## Details
| Field   | Value                        |
|---------|------------------------------|
| From    | noreply@github.com           |
| Subject | Action required in your repo |
| Date    | 2026-02-18 13:10:00 UTC      |
| Labels  | UNREAD, IMPORTANT, INBOX     |

## Snippet
> Someone pushed to main without a review — please check the diff.

---

## Suggested Actions
- [ ] Read full email in Gmail
- [ ] Reply to sender
- [ ] Delegate to appropriate team member
- [ ] Schedule follow-up
- [ ] File / archive after handling
- [ ] No action needed — close this note

---

## Notes
<!-- Add any notes or context here -->
```

---

## How to Test It

### 1. Dry run — confirm env vars are loaded

```bash
python -c "
import os
vault = os.environ.get('VAULT_PATH', 'NOT SET')
creds = os.environ.get('GMAIL_CREDS', 'NOT SET')
print('VAULT_PATH :', vault)
print('GMAIL_CREDS:', creds)
"
```

### 2. Confirm OAuth login and Gmail connectivity

```bash
python -c "
from gmail_watcher import GmailWatcher
import os
w = GmailWatcher(os.environ['VAULT_PATH'], os.environ['GMAIL_CREDS'])
w._authenticate()
print('Auth OK — Gmail service:', w.service is not None)
"
```

### 3. Trigger a test email

Send yourself a Gmail with subject `TEST ACTION REQUIRED`, mark it **Important** in Gmail,
leave it **unread**, then run:

```bash
python gmail_watcher.py
```

A new `.md` file should appear in `Needs_Action/` within seconds of the first poll.

### 4. Check the log

```
Logs/gmail_watcher.log
```

Expected output on a successful cycle:

```
2026-02-18 13:15:00 | INFO     | GmailWatcher | Loaded existing token from token.json.
2026-02-18 13:15:01 | INFO     | GmailWatcher | Gmail service authenticated and ready.
2026-02-18 13:15:02 | INFO     | GmailWatcher | Found 1 new email(s) to process.
2026-02-18 13:15:02 | INFO     | GmailWatcher | Created action file: 20260218_131502_gmail.com_TEST_ACTION_REQUIRED.md
```

---

## Common Errors and Fixes

| Error | Cause | Fix |
|-------|-------|-----|
| `VAULT_PATH is not set. Exiting.` | Environment variable missing | Add `VAULT_PATH` to `.env` and export it before running |
| `GMAIL_CREDS is not set. Exiting.` | Environment variable missing | Add `GMAIL_CREDS` to `.env` and export it before running |
| `Gmail credentials file not found` | `GMAIL_CREDS` path points to a non-existent file | Download `credentials.json` from Google Cloud Console |
| `Token refresh failed, re-authenticating` | `token.json` is expired or corrupt | Delete `token.json` — the next run will open the browser login again |
| `HttpError 403` | Gmail API not enabled for the project | Enable the **Gmail API** in Google Cloud Console → APIs & Services |
| `HttpError 401` | OAuth scopes changed or token revoked | Delete `token.json` and re-authenticate |
| `No new unread+important emails found` (logged constantly) | No matching emails in inbox | Mark a test email as Important + Unread in Gmail |
| `Could not write action file` | `VAULT_PATH` or `Needs_Action/` is not writable | Check folder permissions |
| `Could not load processed IDs — starting fresh` | `Logs/processed_emails.json` is corrupt | Delete the file — it will be recreated; previously seen emails may be re-processed once |

---

## File Relationships

```
Bronze Tier/
├── base_watcher.py          ← Abstract base class (all watchers inherit this)
├── gmail_watcher.py         ← This skill's entry point
├── .env                     ← VAULT_PATH and GMAIL_CREDS (never committed)
├── token.json               ← OAuth2 token, auto-created on first login (never committed)
├── credentials.json         ← Downloaded from Google Cloud Console (never committed)
├── Logs/
│   ├── gmail_watcher.log    ← Rotating log (5 MB × 3 backups)
│   └── processed_emails.json← Deduplication registry (never committed)
└── AI_Employee_Vault/
    └── Needs_Action/
        └── *.md             ← Output files created by this skill
```

---

## Skill Metadata

| Field          | Value                                      |
|----------------|--------------------------------------------|
| Skill ID       | `gmail_watcher`                            |
| Tier           | Bronze                                     |
| Language       | Python 3.10+                               |
| Access level   | Read-only (Gmail), Write (local vault)     |
| Polling interval | 120 seconds                              |
| Human approval | Required for all outbound / financial actions |
| Hackathon      | Panaversity Agent Hackathon                |
