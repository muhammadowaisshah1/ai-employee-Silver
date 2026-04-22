# Skill: Orchestrator

> **Silver Tier Agent Skill**
> All AI functionality in this project is implemented as an Agent Skill.

---

## What It Does

The orchestrator is the **master process** of the Personal AI Employee. It ties every
other skill together into a single continuous loop:

```
Perception → Reasoning → Planning → Approval → Execution → Archive
```

It watches three vault folders every **10 seconds**, processes every new task through
Claude Code's reasoning pipeline, routes actions requiring human sign-off to the approval
system, and keeps the Dashboard.md up to date throughout.

| Responsibility | Details |
|----------------|---------|
| Folder watching | `Needs_Action/`, `Approved/`, `Rejected/` — polled every 10 s |
| Reasoning | Calls Claude Code CLI with a structured reasoning prompt |
| Plan creation | Writes `Plans/PLAN_<task>.md` via `plan_builder.py` |
| Approval routing | Creates `Pending_Approval/APPROVAL_*.md` when handbook rules trigger |
| Execution | Calls email MCP tools directly; delegates other actions to Claude |
| Lifecycle tracking | Moves files: `Needs_Action → In_Progress → Done` |
| Audit log | Appends structured JSON to `Logs/YYYY-MM-DD.json` |
| Dashboard | Rewrites status counters and activity feed in `Dashboard.md` |

---

## How to Start

### Prerequisites

```bash
pip install python-dotenv
```

Claude Code CLI must be installed for live mode:

```bash
npm install -g @anthropic/claude-code
```

### Normal start (dry run — safe default)

```bash
python orchestrator.py
```

Dry run is **on by default**. No emails are sent, no real actions taken — plans are
built and approval files are created, but all execution is simulated.

### Live mode (real actions)

```bash
python orchestrator.py --live
```

### Custom vault path

```bash
python orchestrator.py --vault "D:/Digital_FTEs/Silver Tier/AI_Employee_Vault"
```

### Via PM2 (recommended)

```bash
pm2 start ecosystem.config.js --only orchestrator
pm2 logs orchestrator
```

---

## Required Environment Variables

| Variable | Required | Description | Default |
|----------|----------|-------------|---------|
| `VAULT_PATH` | Yes | Absolute path to vault root | `./AI_Employee_Vault` |
| `DRY_RUN` | No | `true` = safe mode, `false` = live | `true` |
| `GMAIL_CREDS` | No | Path to `credentials.json` | `D:/Digital_FTEs/Silver Tier/credentials.json` |
| `GMAIL_TOKEN` | No | Path to `token.json` | `D:/Digital_FTEs/Silver Tier/token.json` |
| `EMAIL_MCP_SERVER` | No | Path to `mcp-servers/email-mcp/index.js` | resolved from project root |

Set in `.env` or inline:

```powershell
$env:VAULT_PATH = "D:/Digital_FTEs/Silver Tier/AI_Employee_Vault"
$env:DRY_RUN    = "false"
python orchestrator.py
```

---

## The Reasoning Loop (Section 2B)

The core design principle is **Read → Think → Plan → Approve → Execute → Done**.
Every task file goes through every stage of this loop in order.

```
┌─────────────────────────────────────────────────────────────┐
│                    REASONING LOOP                           │
│                                                             │
│  1. READ       Parse task frontmatter + body                │
│  2. THINK      Apply Company Handbook rules                 │
│  3. PLAN       Write PLAN_<task>.md (plan_builder.py)       │
│  4. DECIDE     Approval needed? → branch                    │
│  5. APPROVE    Human moves file → Approved/ or Rejected/    │
│  6. EXECUTE    Call MCP tools / Claude Code                 │
│  7. DONE       Archive task + plan → Done/                  │
│  8. LOG        Audit entry in Logs/YYYY-MM-DD.json          │
└─────────────────────────────────────────────────────────────┘
```

---

## Folder Watching

The orchestrator polls three folders every **10 seconds** in the main loop:

```python
while True:
    for task_file  in NEEDS_ACTION.glob("*.md"):   → process_task()
    for appr_file  in APPROVED.glob("*.md"):        → process_approved()
    for rejct_file in REJECTED.glob("*.md"):        → process_rejected()
    time.sleep(POLL_INTERVAL)   # 10 seconds
```

A `processed` set tracks every file name seen since startup. Each file is handled
**exactly once** — adding the name to `processed` before calling the handler prevents
re-processing on the next poll cycle.

### Watched folders

| Folder | Who writes to it | What triggers |
|--------|-----------------|---------------|
| `Needs_Action/` | Watcher skills (Gmail, WhatsApp, LinkedIn) | `process_task()` |
| `Approved/` | Human (drag in Obsidian / Explorer) | `process_approved()` |
| `Rejected/` | Human (drag in Obsidian / Explorer) | `process_rejected()` |

### Vault initialisation

On startup, `init_vault()` creates all required folders if they are missing:

```
AI_Employee_Vault/
├── Needs_Action/       ← incoming tasks
├── In_Progress/        ← tasks being processed
├── Plans/              ← generated plan files
├── Pending_Approval/   ← waiting for human decision
├── Approved/           ← human approved here
├── Rejected/           ← human rejected here
├── Done/               ← completed + archived tasks
└── Logs/               ← daily JSON + .log files
```

It also creates `Dashboard.md` and `Company_Handbook.md` with default content if
they do not already exist.

---

## Plan.md Creation Process

When a new task arrives in `Needs_Action/`, the orchestrator builds a structured
plan before taking any action. This is the "Think before acting" gate.

### Step 1 — Task file arrives

The watcher skill (e.g. `gmail_watcher.py`) creates a `.md` file like:

```markdown
---
type: gmail
source: Gmail
from: boss@company.com
subject: Invoice #1042 — please review
priority: high
status: pending
created: 2026-02-20 09:00:00
email_id: 19c41e56e49e1947
---

# Email: Invoice #1042 — please review

## Details
| Field   | Value                   |
|---------|-------------------------|
| From    | boss@company.com        |
| Subject | Invoice #1042           |
| Labels  | UNREAD, IMPORTANT       |

## Snippet
> Please review and confirm payment for invoice #1042 attached.
```

### Step 2 — Moved to In_Progress

The orchestrator immediately moves the file to `In_Progress/` to claim ownership
and prevent double-processing:

```python
shutil.move(task_file, IN_PROGRESS / task_file.name)
```

Dashboard is updated: `Task started: <filename>`
Audit log entry: `task_started → success`

### Step 3 — Reasoning prompt built

`build_claude_prompt()` constructs a structured prompt that includes:
- The full task file content
- The full `Company_Handbook.md`
- A five-step instruction: READ, THINK, PLAN, WRITE, DECIDE
- Exact output file paths for the plan and approval files
- Required plan sections with a completion signal (`PLAN_CREATED: ...`)

### Step 4 — Plan created by plan_builder

**Dry run mode:** `plan_builder.auto_plan_from_task()` is called directly.
**Live mode:** Claude Code CLI is called: `claude --print <prompt>`.

`plan_builder.py` reads the task frontmatter and applies handbook rules to produce
a `PlanData` object, then renders it into `Plans/PLAN_<task_stem>.md`:

```markdown
---
created: 2026-02-20 09:00:12
status: pending
priority: high
needs_approval: yes
task_source: gmail
task_file: 20260220_..._invoice.md
risk_level: MEDIUM
---

## Objective
Process incoming gmail task from boss@company.com

## Analysis
Incoming gmail task from **boss@company.com**. Priority keywords detected:
`invoice, payment`. Task file: `20260220_..._invoice.md`.
Reviewed against Company Handbook rules.

## Steps
- [ ] Read the full email from boss@company.com
- [ ] Identify action required (reply / forward / file)
- [ ] Draft response if needed
- [ ] Send reply or take action (after approval if required)
- [ ] Archive email and mark task complete

## Approval Required
Financial transaction keyword detected — approval recommended.

## Dependencies
Company Handbook, task file: 20260220_..._invoice.md

## Estimated Time
5 minutes

## Completion Criteria
Task file moved to /Done. Action taken for boss@company.com's gmail message.
Audit log entry written.

## Risk Assessment
**Level:** MEDIUM
Task involves keyword-triggered action or financial/communication action.
Human approval requested.

---

## Execution Log
*(Updated as steps are completed)*

| Time | Step | Result |
|------|------|--------|
```

### Plan template placeholders

The template at `AI_Employee_Vault/Templates/plan_template.md` uses `{{placeholder}}`
tokens that `plan_builder.render_plan()` replaces:

| Placeholder | Source |
|-------------|--------|
| `{{created}}` | `datetime.now()` |
| `{{priority}}` | Task frontmatter `priority:` field |
| `{{needs_approval}}` | Handbook rule result |
| `{{task_source}}` | Task frontmatter `type:` field |
| `{{task_file}}` | Original task filename |
| `{{risk_level}}` | `HIGH / MEDIUM / LOW` — derived from priority + approval |
| `{{objective}}` | `"Process incoming <type> task from <sender>"` |
| `{{analysis}}` | Sender + keywords + handbook review summary |
| `{{steps}}` | Checkbox list from `steps_map[task_type]` |
| `{{approval_details}}` | Handbook rule that triggered (or "No approval required.") |
| `{{dependencies}}` | Handbook + task filename |
| `{{estimated_time}}` | `high→5 min`, `medium→15 min`, `low→30 min` |
| `{{completion_criteria}}` | Task moved to Done + action taken + audit logged |
| `{{risk_notes}}` | Routine note or approval reason |

---

## Handbook Approval Rules

`plan_builder.check_approval_needed()` applies `Company_Handbook.md` rules to every task
before the plan is written. The result determines whether execution is immediate or
waits for human approval.

### Rules checked (in order)

| Rule | Condition | Decision |
|------|-----------|----------|
| File deletion | `delete`, `remove file`, or `drop table` in content | **REQUIRE APPROVAL** |
| High-value payment | Dollar amount `> $100` in content | **REQUIRE APPROVAL** |
| New payee | `payment` + `new payee` in content | **REQUIRE APPROVAL** |
| Unknown email contact | `task_type == "email"` + `unknown` in content | **REQUIRE APPROVAL** |
| Financial keywords | `invoice`, `wire transfer`, or `bank` in content | **REQUIRE APPROVAL** |
| High priority + keywords | `priority == "high"` and keywords field is non-empty | **REQUIRE APPROVAL** |

Any rule returning `True` creates an approval file. All rules returning `False`
allows direct execution.

### Risk level derivation

| Condition | Risk level |
|-----------|-----------|
| `needs_approval == True` OR `priority == "high"` | `MEDIUM` |
| Otherwise | `LOW` |

---

## Approval Workflow Integration

When a plan requires approval, the orchestrator generates an approval request file
and **suspends execution** — the task stays in `In_Progress/` until the human decides.

### Creating the approval file

`create_approval_request()` writes to `Pending_Approval/APPROVAL_<type>_<uid8>.md`.
The `uid8` is a random 8-character hex string (e.g. `E5F3D780`).

**Email approval file:**

```markdown
---
type: approval_request
action: email_send
to: boss@company.com
subject: Re: Invoice #1042
body: |
  Hi,

  Confirming receipt of invoice #1042. We'll process within 3 business days.
created: 2026-02-20T09:00:00Z
expires: 2026-02-21T09:00:00Z
status: pending
---

## Email Details
- **To:** boss@company.com
- **Subject:** Re: Invoice #1042
- **Preview:** Hi, Confirming receipt of invoice #1042...

## To Approve
Move this file to /Approved folder.

## To Reject
Move this file to /Rejected folder and optionally add a rejection reason below:

Rejection reason: [I'll write reason here if rejecting]
```

**LinkedIn approval file:**

```markdown
---
type: approval_request
action: linkedin_post
content: |
  Excited to share our Q1 milestone...
scheduled_time: 2026-02-21T09:00:00Z
created: ...
expires: ...
status: pending
---
```

**WhatsApp approval file:**

```markdown
---
type: approval_request
action: whatsapp_reply
contact: Owais Khan
message: |
  Hi Owais, we'll process the payment by Friday.
created: ...
expires: ...
status: pending
---
```

### Waiting for the human

After the approval file is written, the orchestrator logs `waiting` and **returns**.
The task file remains in `In_Progress/`. The main loop continues watching other folders.
Nothing is executed until the human acts.

### On approval (`Approved/`)

`process_approved()` fires when the human moves the file to `Approved/`:

1. Derives task stem from filename: `APPROVAL_TASK_NAME.md` → `TASK_NAME`
2. Logs `human_approved` audit entry
3. Moves the approval file itself to `Done/`
4. Finds the original task in `In_Progress/TASK_NAME.md`
5. Calls `execute_task()` — see task execution section below

### On rejection (`Rejected/`)

`process_rejected()` fires when the human moves the file to `Rejected/`:

1. Moves the rejection file to `Done/REJECTED_<filename>.md`
2. Moves the original task from `In_Progress/` to `Done/REJECTED_<task>.md`
3. Logs `human_rejected` audit entry
4. Updates Dashboard: `Task REJECTED by human: <filename>`

---

## Task Lifecycle

Every task file flows through these states:

```
Needs_Action/          In_Progress/         Pending_Approval/
     │                      │                       │
     │   orchestrator        │    approval needed    │
     │   picks it up         │ ─────────────────────►│
     ▼                      │                       │  human
  process_task()            │                       │  decides
     │                      │                       │
     │ step 1:               │                       ▼
     └─── move ──────────────►           Approved/   Rejected/
                                              │           │
                            ◄─────────────────┘           │
                            │  process_approved()          │
                            ▼                             │
                        execute_task()                   │
                            │                             │
                            ▼                             ▼
                          Done/                         Done/
                   task.md + PLAN.md             REJECTED_task.md
                   (completed)                  (closed without action)
```

### State transitions in detail

| From | To | Trigger | Handler |
|------|----|---------|---------|
| `Needs_Action/` | `In_Progress/` | Orchestrator picks up new `.md` | `process_task()` step 1 |
| `In_Progress/` | stays | Approval file created; waiting for human | — (task suspended) |
| `Approved/` | `Done/` | Human moves approval file; task executed | `process_approved()` |
| `Rejected/` | `Done/` (as `REJECTED_*`) | Human moves rejection file | `process_rejected()` |
| `In_Progress/` | `Done/` | No approval needed; direct execution | `execute_task()` |
| `Plans/PLAN_*.md` | `Done/` | Moves alongside its task on completion | `execute_task()` |

### Filename conventions

| Folder | Pattern | Example |
|--------|---------|---------|
| `Needs_Action/` | `YYYYMMDD_HHMMSS_<source>_<subject>.md` | `20260220_090012_gmail.com_Invoice_1042.md` |
| `Plans/` | `PLAN_<task_stem>.md` | `PLAN_20260220_090012_gmail.com_Invoice_1042.md` |
| `Pending_Approval/` | `APPROVAL_<TYPE>_<uid8>.md` | `APPROVAL_EMAIL_E5F3D780.md` |
| `Done/` (completed) | original filename | `20260220_090012_gmail.com_Invoice_1042.md` |
| `Done/` (rejected) | `REJECTED_<original>.md` | `REJECTED_20260220_..._Invoice_1042.md` |

---

## Task Execution

`execute_task()` runs after either direct approval (no approval needed) or human
approval via `process_approved()`.

### Email task detection

Before running, the orchestrator checks both the plan file and the task file for
email signals (via `_detect_email_action()`):

1. Explicit `action: send_email` or `action: draft_email` in frontmatter → use that action
2. A ` ```email ` code block present → default to `draft_email` (safe)
3. No signal → not an email task

### Email block format (in plan or task file)

```
```email
to: recipient@example.com
subject: Re: Invoice #1042
body: |
  Hi,

  Thank you for invoice #1042. We'll process within 3 business days.

  Best regards
```
```

`_parse_email_from_plan()` extracts `to`, `subject`, `body`, and optional `html_body`
from this block and passes them directly to `_call_email_mcp()`.

### Execution paths

| Mode | Action | What happens |
|------|--------|-------------|
| Dry run, any task | `DRY_RUN=true` | Logs `[DRY RUN] Would execute...`; no real call made |
| Live, email task | `email_action` detected | Calls `execute_email_from_plan()` → email MCP server via subprocess |
| Live, other task | No email signal | Calls `claude --print <execution_prompt>` — Claude reads plan and acts via MCP tools |

### Email MCP call (live mode)

```python
result = _call_email_mcp(tool, arguments)
# tool: "send_email" or "draft_email"
# arguments: {"to": ..., "subject": ..., "body": ..., "html_body": ...}
```

The MCP server is called via subprocess with a 30-second timeout. The response is
written to `Logs/emails_sent.json`.

### Completion

After execution:
1. Task file moves: `In_Progress/task.md` → `Done/task.md`
2. Plan file moves: `Plans/PLAN_task.md` → `Done/PLAN_task.md`
3. Dashboard updated: `Task DONE: <filename>`
4. Audit log entry: `task_completed → <result>`

---

## Dashboard Updates

`update_dashboard(activity_line)` is called at every significant state change.
It rewrites two sections of `Dashboard.md` atomically:

### Status block (live counts)

Recomputed on every call by globbing each folder:

```markdown
## Status
- Tasks Pending: 3        ← len(Needs_Action/*.md)
- Tasks In Progress: 1    ← len(In_Progress/*.md)
- Tasks Done: 47          ← len(Done/*.md)
- Awaiting Approval: 2    ← len(Pending_Approval/*.md)
```

### Recent Activity feed

Each call appends one timestamped line:

```markdown
## Recent Activity
- [2026-02-20 09:00] Task started: 20260220_090012_gmail.com_Invoice_1042.md
- [2026-02-20 09:00] Plan created: PLAN_20260220_090012_gmail.com_Invoice_1042.md
- [2026-02-20 09:00] Awaiting approval: APPROVAL_EMAIL_E5F3D780.md
- [2026-02-20 09:15] Human approved: APPROVAL_EMAIL_E5F3D780.md
- [2026-02-20 09:15] Task DONE: 20260220_090012_gmail.com_Invoice_1042.md
```

### Dashboard update triggers

| Event | Activity line written |
|-------|-----------------------|
| Task picked up | `Task started: <filename>` |
| Plan file written | `Plan created: PLAN_<filename>` |
| Approval file created | `Awaiting approval: APPROVAL_<uid>.md` |
| Human approved | `Human approved: APPROVAL_<uid>.md` |
| Human rejected | `Task REJECTED by human: <filename>` |
| Email sent (live) | `Email sent to: <address> (id=<messageId>)` |
| Email draft created | `Draft created for: <address> (draftId=<id>)` |
| Email failed | `ERROR: Email <action> failed — <reason>` |
| Task completed | `Task DONE: <filename>` |
| Dry-run execution | `[DRY RUN] Would execute task: <filename>` |

---

## Audit Log

Every action is recorded in `Logs/YYYY-MM-DD.json` as a structured JSON array.

### Entry format

```json
{
  "timestamp":       "2026-02-20T09:00:12.345678Z",
  "action_type":     "task_completed",
  "actor":           "claude_code",
  "target":          "20260220_090012_gmail.com_Invoice_1042.md",
  "parameters":      {"plan": "PLAN_20260220_...md"},
  "approval_status": "approved",
  "approved_by":     "human",
  "result":          "email_success",
  "dry_run":         false
}
```

### Action types logged

| `action_type` | When |
|---------------|------|
| `task_started` | File moved to `In_Progress/` |
| `plan_created` | `PLAN_*.md` written to `Plans/` |
| `approval_requested` | `APPROVAL_*.md` written to `Pending_Approval/` |
| `human_approved` | File detected in `Approved/` |
| `human_rejected` | File detected in `Rejected/` |
| `claude_reasoning` | Claude Code called (error logged here if it fails) |
| `task_completed` | File moved to `Done/` |
| `error` | Unhandled exception in any handler |

---

## How to Test It

### 1. Confirm env vars

```bash
python -c "
import os
print('VAULT_PATH:', os.environ.get('VAULT_PATH', 'NOT SET'))
print('DRY_RUN   :', os.environ.get('DRY_RUN', 'NOT SET'))
"
```

### 2. Create a test task file (simulates a watcher)

```bash
python -c "
from pathlib import Path
from datetime import datetime

vault = Path('AI_Employee_Vault')
now = datetime.now().strftime('%Y%m%d_%H%M%S')
content = '''---
type: whatsapp
from: Test User
keywords_found: urgent, payment
priority: high
status: pending
created: $(date)
---

# WhatsApp: Test User

## Message
> urgent — please confirm the payment by today
'''
f = vault / 'Needs_Action' / f'{now}_test_task.md'
f.write_text(content)
print(f'Created: {f}')
"
```

### 3. Run the orchestrator (dry run)

```bash
python orchestrator.py
```

Expected output within 10 seconds:
```
2026-02-20 09:00:00 [INFO] NEW TASK: 20260220_090000_test_task.md
2026-02-20 09:00:00 [INFO] Moved to In_Progress: 20260220_090000_test_task.md
2026-02-20 09:00:00 [INFO] Dashboard updated: Task started: 20260220_090000_test_task.md
2026-02-20 09:00:00 [INFO] [DRY RUN] Building plan via plan_builder for: 20260220_090000_test_task.md
2026-02-20 09:00:00 [INFO] [plan_builder] Plan written: PLAN_20260220_090000_test_task.md
2026-02-20 09:00:00 [INFO] Plan created: PLAN_20260220_090000_test_task.md
2026-02-20 09:00:00 [INFO] Awaiting human approval: APPROVAL_20260220_090000_test_task.md
```

### 4. Verify files created

```
AI_Employee_Vault/
├── In_Progress/20260220_090000_test_task.md      ← task claimed
├── Plans/PLAN_20260220_090000_test_task.md        ← plan written
└── Pending_Approval/APPROVAL_20260220_..._test_task.md  ← awaiting human
```

### 5. Simulate approval

```bash
# Move the approval file to Approved/ to trigger execution
python -c "
import shutil
from pathlib import Path
approval = next(Path('AI_Employee_Vault/Pending_Approval').glob('APPROVAL_*test_task*.md'))
dest = Path('AI_Employee_Vault/Approved') / approval.name
shutil.move(str(approval), str(dest))
print(f'Moved to Approved: {dest.name}')
"
```

Expected: orchestrator picks it up within 10 seconds, logs `Task DONE`, files
move to `Done/`.

### 6. Check the audit log

```bash
python -c "
import json, datetime
from pathlib import Path
today = datetime.date.today().isoformat()
log = Path(f'AI_Employee_Vault/Logs/{today}.json')
if log.exists():
    for e in json.loads(log.read_text()):
        print(e['timestamp'], e['action_type'], e['result'])
"
```

---

## Common Errors and Fixes

| Error | Cause | Fix |
|-------|-------|-----|
| `Vault folders initialized` then no tasks processed | Correct — no files in `Needs_Action/` yet | Drop a `.md` file into `Needs_Action/` |
| `plan_builder failed: FileNotFoundError: Plan template not found` | `Templates/plan_template.md` missing | Ensure it exists at `AI_Employee_Vault/Templates/plan_template.md` |
| `Claude Code not installed!` | `claude` CLI not on PATH | Run `npm install -g @anthropic/claude-code` |
| `Claude Code timed out after 120s` | Large task file or slow Claude API | Increase timeout or break the task into smaller files |
| `PLAN_CREATED:` not in Claude output | Claude output format changed | Check Claude's actual output in logs; ensure prompt includes `PLAN_CREATED:` instruction |
| `In_Progress file not found: TASK_NAME.md` | Approval filename doesn't match task stem | Check that `APPROVAL_` prefix is followed immediately by the task filename stem |
| `Dashboard update failed` | `Dashboard.md` locked by Obsidian | Obsidian auto-releases on save; retry happens next cycle |
| `Error: Email MCP timed out (30s)` | Gmail API slow / MCP server startup delay | Transient; re-create approval file to retry |
| Task stuck in `In_Progress/` forever | Approval file expired or human never decided | Create a new approval file manually, or move task directly to `Done/` |
| Repeated processing of same file | `processed` set resets on restart | Normal — files in `Needs_Action/` when orchestrator restarts will re-process once |

---

## File Relationships

```
Silver Tier/
├── orchestrator.py            ← This skill's entry point (master loop)
├── plan_builder.py            ← Plan + approval file generator
├── approval_handler.py        ← HITL watchdog (approval_handler skill)
├── mcp-servers/email-mcp/     ← Email MCP server (email_mcp skill)
├── ecosystem.config.js        ← PM2 config
└── AI_Employee_Vault/
    ├── Company_Handbook.md    ← Approval rule source of truth
    ├── Dashboard.md           ← Live status + activity feed
    ├── Templates/
    │   └── plan_template.md   ← Mustache-style plan template
    ├── Needs_Action/          ← Incoming tasks (from watcher skills)
    ├── In_Progress/           ← Tasks being processed
    ├── Plans/                 ← PLAN_*.md files
    ├── Pending_Approval/      ← APPROVAL_*.md — waiting for human
    ├── Approved/              ← Human drops approved files here
    ├── Rejected/              ← Human drops rejected files here
    ├── Done/                  ← Completed + archived tasks + plans
    └── Logs/
        ├── YYYY-MM-DD.json    ← Structured audit log (orchestrator)
        ├── YYYY-MM-DD.log     ← Text log (orchestrator)
        ├── emails_sent.json   ← Email action log (orchestrator)
        └── approvals.json     ← Approval decision log (approval_handler)
```

---

## Skill Metadata

| Field | Value |
|-------|-------|
| Skill ID | `orchestrator` |
| Tier | Silver |
| Language | Python 3.10+ |
| Run style | Continuous loop (daemon) |
| Poll interval | 10 seconds |
| Default mode | Dry run (safe by default) |
| Claude integration | `claude --print <prompt>` (live mode) / `plan_builder.py` (dry run) |
| Claude timeout | 120 s (planning), 300 s (execution) |
| Email MCP timeout | 30 s per call |
| Handbook | `AI_Employee_Vault/Company_Handbook.md` |
| Audit log | `AI_Employee_Vault/Logs/YYYY-MM-DD.json` |
| Human approval | Required for all actions flagged by handbook rules |
