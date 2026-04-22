# Skill: LinkedIn Poster

> **Silver Tier Agent Skill**
> All AI functionality in this project is implemented as an Agent Skill.

---

## What It Does

Reads draft posts from `AI_Employee_Vault/To_Post/linkedin_drafts.md`, publishes them
to LinkedIn via Playwright, and logs each result to `Logs/linkedin_posts.json`.

Supports **Dry Run** mode so you can preview queued posts without publishing anything.

| Behaviour | Value |
|-----------|-------|
| Run mode | Runs once and exits (not a daemon) |
| Trigger | PM2 cron (`0 */2 * * *`) or Task Scheduler every 2 hours |
| Default mode | Dry run (`LINKEDIN_DRY_RUN=true`) |
| Rate limiting | 30 seconds between consecutive posts |
| Session | Playwright persistent context (`.linkedin_session/`) |

No posts are created, edited, or deleted without explicit draft entries you write.
No connections are accepted, no messages are sent. Publishing requires `--live` or
`LINKEDIN_DRY_RUN=false`.

---

## How to Start

### Prerequisites

```bash
pip install playwright python-dotenv
python -m playwright install chromium
```

Complete the LinkedIn session setup (shared with `linkedin_watcher.py`) before the first run.

### One-off dry run (preview only)

```bash
python linkedin_poster.py --dry-run
```

### One-off live post

```bash
python linkedin_poster.py --live
```

### Via `.env` (PM2 / Task Scheduler use this)

```ini
LINKEDIN_DRY_RUN=false   # true = preview only, false = actually publish
```

```bash
python linkedin_poster.py   # reads LINKEDIN_DRY_RUN from .env
```

### Via PM2 (runs every 2 hours, exits cleanly)

```bash
pm2 start ecosystem.config.js --only linkedin-poster
pm2 logs linkedin-poster
```

### Via Task Scheduler

The `tasks/linkedin_poster.xml` task fires every 2 hours starting at 08:00.
Register it with:

```powershell
# Run PowerShell as Administrator
.\tasks\register_tasks.ps1
```

---

## Required Environment Variables

| Variable | Required | Description | Example |
|----------|----------|-------------|---------|
| `LINKEDIN_SESSION_PATH` | Yes | Playwright persistent session directory | `D:/Digital_FTEs/Silver Tier/.linkedin_session` |
| `LINKEDIN_DRY_RUN` | No | `true` = preview only, `false` = live post | `true` |
| `LINKEDIN_EMAIL` | No | LinkedIn email (fallback if session expires) | `you@example.com` |
| `LINKEDIN_PASSWORD` | No | LinkedIn password (fallback only) | stored in `.env`, never committed |

Set them in `.env`:

```ini
LINKEDIN_SESSION_PATH=D:/Digital_FTEs/Silver Tier/.linkedin_session
LINKEDIN_DRY_RUN=true
LINKEDIN_EMAIL=you@example.com
LINKEDIN_PASSWORD=yourpassword
```

Or inline in PowerShell:

```powershell
$env:LINKEDIN_SESSION_PATH = "D:/Digital_FTEs/Silver Tier/.linkedin_session"
$env:LINKEDIN_DRY_RUN      = "false"
python linkedin_poster.py
```

---

## Creating Draft Posts

All posts live in a single file:

```
AI_Employee_Vault/To_Post/linkedin_drafts.md
```

### Draft format

Each post is a block delimited by `---` separators:

```
---
## Post: Your Post Title
status: draft
audience: founders, product managers
---
Your full post content goes here.

Line breaks are preserved exactly as written.

Add hashtags, emojis, bullet points — whatever you would type into LinkedIn.
---
```

### Fields in the header block

| Field | Required | Values | Description |
|-------|----------|--------|-------------|
| `## Post: Title` | Yes | Any text | Title used in logs and filename; never published |
| `status` | Yes | `draft`, `scheduled`, `posted` | Only `draft` and `scheduled` are picked up for posting |
| `scheduled` | No | `YYYY-MM-DD HH:MM` | Post is skipped until this datetime arrives |
| `audience` | No | Any text | Reminder note for yourself; not published |

### Status lifecycle

```
draft  ──► (poster runs) ──► posted
scheduled ──► (time arrives, poster runs) ──► posted
```

After a successful live post the script rewrites the drafts file and changes
`status: draft` or `status: scheduled` to `status: posted` for that entry.
Posts with `status: posted` are permanently skipped.

### Example: immediate draft

```
---
## Post: Sharing our Q1 milestone
status: draft
audience: investors, team
---
Excited to share that we hit 10k users this quarter 🎉

Here's what we learned building in public...

#startups #buildinpublic #product
---
```

### Example: scheduled post

```
---
## Post: Product launch announcement
status: scheduled
scheduled: 2026-03-01 09:00
audience: general
---
Today we're launching something we've been building for months...
---
```

The poster checks whether `scheduled` datetime ≤ now on every run. The post fires
on the first run at or after `2026-03-01 09:00`.

### Multiple drafts in one file

Stack as many blocks as you like. The poster processes them top-to-bottom and waits
30 seconds between consecutive live posts:

```
---
## Post: First post
status: draft
---
Content for post one.
---
## Post: Second post
status: scheduled
scheduled: 2026-03-05 10:00
---
Content for post two.
---
```

---

## Run Modes

### Mode priority (highest to lowest)

1. `--dry-run` CLI flag → always dry run
2. `--live` CLI flag → always live
3. `LINKEDIN_DRY_RUN` env var / `.env` value → `true` = dry, `false` = live
4. Default → dry run (`true`)

### Dry run output

```
=== DRY RUN MODE === (no posts will be published)

  --- Draft 1/2 ---
  Title:     Sharing our Q1 milestone
  Status:    draft
  Audience:  investors, team
  Body (142 chars):
    | Excited to share that we hit 10k users this quarter 🎉
    |
    | Here's what we learned building in public...
    |
    | #startups #buildinpublic #product

Dry run complete. 2 post(s) previewed. Set LINKEDIN_DRY_RUN=false or use --live to post for real.
```

Dry run entries are still logged to `Logs/linkedin_posts.json` with `"status": "dry_run"`.

---

## Auto-Posting Flow (Live Mode)

1. Parse `linkedin_drafts.md` → collect all `draft` / `scheduled` entries due now
2. Launch Chromium with persistent session (`.linkedin_session/`)
3. Check login state; auto-login using `.env` credentials if session expired
4. For each draft:
   a. Navigate to `linkedin.com/feed/`
   b. Click **Start a post**
   c. Type post body character-by-character (20 ms/char, human-like)
   d. Click **Post**
   e. Wait 5 s for modal close confirmation
   f. Attempt to capture the new post URL from the feed
   g. Log result to `Logs/linkedin_posts.json`
   h. Rewrite `linkedin_drafts.md` → change `status:` to `posted`
   i. Wait 30 seconds before the next post
5. Close browser and exit

---

## Analytics and Tracking

### Log file

```
Logs/linkedin_posts.json
```

Each entry in the JSON array:

```json
{
  "title":     "Sharing our Q1 milestone",
  "body":      "Excited to share that we hit 10k users this quarter... (first 200 chars)",
  "post_url":  "https://www.linkedin.com/feed/update/urn:li:activity:...",
  "status":    "posted",
  "dry_run":   false,
  "timestamp": "2026-02-19 09:00:12"
}
```

| Field | Values | Meaning |
|-------|--------|---------|
| `status` | `posted` | Published successfully |
| `status` | `failed` | Live post attempted but poster couldn't confirm success |
| `status` | `dry_run` | Dry run preview only; nothing was published |
| `dry_run` | `true` / `false` | Whether the run was a dry run |
| `post_url` | URL or `null` | Direct link to the post (may be `null` if URL capture failed) |

### Daily summary integration

`daily_summary.py` (runs at 08:00 via Task Scheduler) reads `Logs/linkedin_posts.json`
and includes a LinkedIn post count in the daily report:

```
AI_Employee_Vault/Reports/YYYY-MM-DD_summary.md
```

Report section example:
```
## LinkedIn Activity (last 24 h)
- Posts published: 2
- Dry runs: 1
- Failed: 0
```

### Querying the log manually

```python
import json
from pathlib import Path

log = json.loads(Path('Logs/linkedin_posts.json').read_text())
posted = [e for e in log if e['status'] == 'posted']
print(f'Total published: {len(posted)}')
for e in posted[-5:]:
    print(e['timestamp'], e['title'], e['post_url'])
```

---

## Session Setup — First Time Only

The LinkedIn Poster shares the same Playwright session as the LinkedIn Watcher.
If you have already set up the session for the watcher, no additional setup is needed.

If starting fresh:

**Step 1** — Set env vars (see above)

**Step 2** — Run the poster once manually:

```bash
python linkedin_poster.py --dry-run
```

A Chromium browser opens. If the session is empty or expired it will attempt to
log in using `LINKEDIN_EMAIL` and `LINKEDIN_PASSWORD`.

**Step 3** — Complete any CAPTCHA or 2FA in the browser window if prompted.

**Step 4** — Verify the session was saved:

```powershell
Get-ChildItem "D:\Digital_FTEs\Silver Tier\.linkedin_session" | Measure-Object | Select-Object Count
```

Count > 0 means the session is saved. Future runs use it without logging in again.

---

## Rate Limiting — Don't Spam LinkedIn

| Behaviour | Value | Why |
|-----------|-------|-----|
| Run interval (PM2/Task Scheduler) | **every 2 hours** | Avoids burst posting |
| Wait between consecutive posts | **30 seconds** | Mimics human posting cadence |
| Typing speed | 20 ms per character | Appears human-like to LinkedIn's bot detection |
| Default mode | Dry run | Prevents accidental bulk publishing |

**Do not lower the inter-post wait below 30 seconds.** Do not schedule the task
more frequently than every 2 hours unless you have very few posts.

---

## How to Test It

### 1. Confirm env vars

```bash
python -c "
import os
print('LINKEDIN_SESSION_PATH:', os.environ.get('LINKEDIN_SESSION_PATH', 'NOT SET'))
print('LINKEDIN_DRY_RUN     :', os.environ.get('LINKEDIN_DRY_RUN', 'NOT SET'))
"
```

### 2. Create a test draft

Add to `AI_Employee_Vault/To_Post/linkedin_drafts.md`:

```
---
## Post: Test post — delete me
status: draft
---
This is a test post created to verify the LinkedIn Poster skill.
---
```

### 3. Run dry run

```bash
python linkedin_poster.py --dry-run
```

Expected console output:
```
2026-02-19 09:00:00 | INFO     | LinkedInPoster  | Found 1 draft(s) ready to post.
=== DRY RUN MODE === (no posts will be published)

  --- Draft 1/1 ---
  Title:     Test post — delete me
  Status:    draft
  Body (61 chars):
    | This is a test post created to verify the LinkedIn Poster skill.

Dry run complete. 1 post(s) previewed.
```

### 4. Check log

```bash
cat Logs/linkedin_posts.json
```

Should contain one entry with `"status": "dry_run"`.

### 5. Run live (optional — actually publishes)

```bash
python linkedin_poster.py --live
```

Check `AI_Employee_Vault/To_Post/linkedin_drafts.md` — the test post's `status:`
should now read `posted`.

### 6. Via PM2

```bash
pm2 logs linkedin-poster --lines 30
```

---

## Common Errors and Fixes

| Error | Cause | Fix |
|-------|-------|-----|
| `LINKEDIN_SESSION_PATH is not set. Exiting.` | Env var missing | Set `LINKEDIN_SESSION_PATH` before running |
| `Drafts file not found` | `AI_Employee_Vault/To_Post/linkedin_drafts.md` does not exist | Create the file and add at least one draft block |
| `No drafts to post` | No entries with `status: draft` or `status: scheduled` | Add a new draft block or change an existing `status: posted` back to `draft` |
| `Could not find "Start a post" button` | LinkedIn changed its DOM | Update button selectors in `_post_to_linkedin()` |
| `Could not find post editor` | LinkedIn modal DOM changed | Update editor selectors in `_post_to_linkedin()` |
| `Login required but credentials not set` | Session expired, no `.env` credentials | Add `LINKEDIN_EMAIL` and `LINKEDIN_PASSWORD` to `.env` |
| `Login failed. May require CAPTCHA` | New login attempt triggered challenge | Run `python linkedin_poster.py --dry-run` manually and complete verification |
| `status: posted` not updated in drafts file | Title in code doesn't exactly match `## Post:` line | Check for extra spaces or encoding differences in the title |
| `post_url` is `null` in log | LinkedIn feed delayed or URL selector changed | Post still succeeded; URL capture is best-effort only |
| PM2 never posts (only dry runs) | `LINKEDIN_DRY_RUN=true` in `ecosystem.config.js` | Change to `LINKEDIN_DRY_RUN: 'false'` and `pm2 restart linkedin-poster` |
| PM2 runs at wrong time | `cron_restart` timezone mismatch | PM2 cron uses the server's local timezone; verify with `pm2 show linkedin-poster` |

---

## Security Note — LinkedIn Terms of Service

> **Read this before deploying.**

LinkedIn's Terms of Service, Section 8.2, prohibit:
> "Use bots or other automated methods to access LinkedIn, add or download contacts,
> send or redirect messages."

**What this skill does that may conflict with LinkedIn ToS:**
- Automates Playwright to open the post creation dialog and type content
- Submits posts programmatically

**Lower-risk alternatives:**
- **LinkedIn API** (requires LinkedIn partner approval — not available for personal projects)
- **LinkedIn Marketing API** (requires business verification and review)
- **Manual posting** — copy from the drafts file and post yourself

**Practical risk for personal use:**
- Infrequent posting (every 2 hours max), single account, human-like typing speed
- LinkedIn primarily targets bulk spammers; single-account personal posting is low risk
- Do not reduce the posting interval, do not post identical content repeatedly
- Use at your own discretion; this project takes no responsibility for account restrictions

---

## File Relationships

```
Silver Tier/
├── linkedin_poster.py                <- This skill's entry point
├── ecosystem.config.js               <- PM2 config (autorestart: false, cron every 2h)
├── .linkedin_session/                <- Playwright persistent session (shared with linkedin_watcher)
├── .env                              <- LINKEDIN_EMAIL, LINKEDIN_PASSWORD, LINKEDIN_DRY_RUN
├── tasks/
│   └── linkedin_poster.xml           <- Task Scheduler (every 2h from 08:00)
├── Logs/
│   ├── linkedin_poster.log           <- Rotating log (5 MB × 3 backups)
│   └── linkedin_posts.json           <- Analytics log (all runs)
└── AI_Employee_Vault/
    └── To_Post/
        └── linkedin_drafts.md        <- Source of truth for all posts
```

---

## Skill Metadata

| Field | Value |
|-------|-------|
| Skill ID | `linkedin_poster` |
| Tier | Silver |
| Language | Python 3.10+ |
| Browser | Playwright Chromium (persistent, non-headless) |
| Access level | Read (drafts file), Write (LinkedIn post, log, drafts file) |
| Run style | Runs once and exits |
| Trigger interval | Every 2 hours (PM2 cron / Task Scheduler) |
| Default mode | Dry run (safe by default) |
| Rate limiting | 30 s between posts |
| Session storage | `.linkedin_session/` (shared with linkedin_watcher) |
| Human approval | Required: change `LINKEDIN_DRY_RUN=false` to enable live posting |
