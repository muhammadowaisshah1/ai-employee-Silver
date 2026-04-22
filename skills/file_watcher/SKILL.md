# Skill: File Watcher

> **Panaversity Hackathon — Bronze Tier Agent Skill**

---

## What It Does

Monitors the vault's `/Inbox` folder every 5 seconds for new files.
For each new file, creates a structured `.md` action file in `/Needs_Action`
so the human owner can review, act on, or delegate it.

Processed filenames are saved to `Logs/processed_files.json` — no file triggers an action twice.

---

## How to Start

```bash
# Git Bash / terminal
set -a && source .env && set +a
python filesystem_watcher.py
```

Or in PowerShell:
```powershell
$env:VAULT_PATH = "D:/Digital_FTEs/Silver Tier/AI_Employee_Vault"
python filesystem_watcher.py
```

---

## Required Environment Variables

| Variable     | Description                              | Example                                         |
|--------------|------------------------------------------|-------------------------------------------------|
| `VAULT_PATH` | Absolute path to the Obsidian vault root | `D:/Digital_FTEs/Silver Tier/AI_Employee_Vault` |

---

## How to Test It

1. Drop any file (e.g. `test_report.pdf`) into `AI_Employee_Vault/Inbox/`
2. Within 5 seconds a new `.md` file appears in `AI_Employee_Vault/Needs_Action/`
3. Check `Logs/file_watcher.log` to confirm detection

---

## Output Format

**Filename pattern:**
```
YYYYMMDD_HHMMSS_inbox_<filename>.md
```

**File structure:**
```markdown
---
type: action-required
source: FileWatcher
created: 2026-02-18 14:00:00
filename: report.pdf
---

# New File: report.pdf

## Details
| Field    | Value                    |
|----------|--------------------------|
| Filename | report.pdf               |
| Type     | PDF                      |
| Detected | 2026-02-18 14:00:00      |
| Location | Inbox/report.pdf         |

## Suggested Actions
- [ ] Review file contents
- [ ] Determine if action is required
- [ ] Process or delegate to appropriate team member
- [ ] Move to Done when complete
- [ ] No action needed — delete or archive

## Notes
<!-- Add any notes or context here -->
```

---

## Common Errors and Fixes

| Error | Cause | Fix |
|-------|-------|-----|
| `VAULT_PATH is not set. Exiting.` | Env var missing | Set `VAULT_PATH` before running |
| `Could not read Inbox` | Inbox folder deleted after startup | Recreate `AI_Employee_Vault/Inbox/` |
| `Could not write action file` | Needs_Action not writable | Check folder permissions |
| File processed twice | `processed_files.json` deleted | File will be re-processed once then de-duped again |

---

## Skill Metadata

| Field             | Value                                      |
|-------------------|--------------------------------------------|
| Skill ID          | `file_watcher`                             |
| Tier              | Silver                                     |
| Language          | Python 3.10+                               |
| Polling interval  | 5 seconds                                  |
| Watches           | `{VAULT_PATH}/Inbox/`                      |
| Writes to         | `{VAULT_PATH}/Needs_Action/`               |
| Dedup log         | `Logs/processed_files.json`                |
| Hackathon         | Panaversity Agent Hackathon                |
