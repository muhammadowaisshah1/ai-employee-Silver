# Company Handbook — Rules of Engagement

> This document defines **exactly** how the AI Employee operates.
> No action is taken outside these rules.

**Owner:** Syed Owais Shah
**Last Reviewed:** 2026-02-19

---

## 1. Email Monitoring Rules

| Rule | Detail |
|------|--------|
| Check frequency | Every 120 seconds |
| Scope | All unread emails in Gmail inbox |
| Access level | **Read-only** — never sends, deletes, or modifies emails |
| Output | Creates `.md` file in `Needs_Action/` folder |

### Priority Keywords

Any email containing these keywords gets flagged with high priority:

| Keyword | Category |
|---------|----------|
| `urgent` / `URGENT` | Time-sensitive |
| `invoice` / `Invoice` | Financial |
| `payment` / `Payment` | Financial |
| `overdue` / `Overdue` | Financial |
| `action required` | Decision needed |
| `deadline` | Time-sensitive |
| `confidential` | Sensitive |

---

## 2. File Monitoring Rules

| Rule | Detail |
|------|--------|
| Watch folder | `AI_Employee_Vault/Inbox/` |
| Check frequency | Every 5 seconds |
| Output | Creates `.md` action file in `Needs_Action/` |
| Supported files | Any file type (PDF, DOCX, TXT, images, etc.) |

---

## 3. Approval Thresholds

> This section is the **authoritative reference** for `orchestrator.py`,
> `approval_handler.py`, and `plan_builder.py`.
> When in doubt, **require approval** — it is always safer to ask.

### 3A. Email Actions

| Condition | Decision | Reason |
|-----------|----------|--------|
| Email to a **known contact** (already in sent history or contacts) | **AUTO-APPROVE** | Low risk, routine communication |
| Email to a **new / unknown contact** | **REQUIRE APPROVAL** | Risk of sending to wrong person |
| Email **body > 500 words** | **REQUIRE APPROVAL** | Long messages may need human review |
| Email with **financial content** (invoice, payment, amount) | **REQUIRE APPROVAL** | Financial risk |
| Email **CC or BCC** to anyone | **REQUIRE APPROVAL** | Unintended recipients |
| **Bulk email** (>3 recipients) | **REQUIRE APPROVAL** | Spam / reputation risk |

**Rule for code:** Check `to:` field against known contacts list.
If no known contacts list exists, treat all email recipients as unknown → require approval.

### 3B. LinkedIn Actions

| Condition | Decision | Reason |
|-----------|----------|--------|
| **Any LinkedIn post** (draft or live) | **ALWAYS REQUIRE APPROVAL** | Public-facing, brand risk |
| LinkedIn **connection request** | **REQUIRE APPROVAL** | Identity / network vetting |
| LinkedIn **message reply** | **REQUIRE APPROVAL** | Relationship management |

**Rule for code:** `action: linkedin_post` → always write to `Pending_Approval/`.
No exceptions.

### 3C. WhatsApp Actions

| Condition | Decision | Reason |
|-----------|----------|--------|
| Reply **under 100 words** to a **known contact** | **AUTO-APPROVE** | Short, routine reply |
| Reply **100 words or more** | **REQUIRE APPROVAL** | Longer messages need review |
| Reply to an **unknown number** | **REQUIRE APPROVAL** | Unknown party risk |
| Any message containing **financial content** | **REQUIRE APPROVAL** | Financial risk |
| Any message containing a **link** | **REQUIRE APPROVAL** | Phishing / reputation risk |

**Rule for code:** Count words in `message:` field.
If `len(message.split()) >= 100` → require approval.

### 3D. Financial Actions

| Condition | Decision | Reason |
|-----------|----------|--------|
| **Any payment or transfer** (any amount) | **ALWAYS REQUIRE APPROVAL** | Zero tolerance — no auto-payments |
| **Invoice generation** | **REQUIRE APPROVAL** | Financial document |
| Payment **< $50** recurring (pre-approved vendor) | **REQUIRE APPROVAL** (first time), then memo note | Verify vendor first |
| Payment **> $100** | **ALWAYS REQUIRE APPROVAL** | High value |
| **New payee** (never paid before) | **ALWAYS REQUIRE APPROVAL** | Unknown recipient |

**Rule for code:** Any task with `type: payment` or `type: invoice` → require approval.
No auto-approval for financial actions, ever.

### 3E. File & System Actions

| Condition | Decision | Reason |
|-----------|----------|--------|
| **File deletion** (any file) | **ALWAYS REQUIRE APPROVAL** | Irreversible |
| Moving files **outside the vault** | **REQUIRE APPROVAL** | Data leaving controlled zone |
| Modifying **credentials or tokens** | **REQUIRE APPROVAL** | Security-critical |
| Creating files **inside the vault** | **AUTO-APPROVE** | Safe, reversible |
| Updating `Dashboard.md` or `Logs/` | **AUTO-APPROVE** | Internal tracking only |

---

## 4. Actions That NEED Approval (Summary Checklist)

> The AI creates an approval file in `Pending_Approval/` and **waits**.
> Nothing happens until you move the file to `Approved/` or `Rejected/`.

- [ ] Any payment, transfer, or financial transaction
- [ ] Email to a new or unknown contact
- [ ] Email with financial content (invoice, payment, amount)
- [ ] Bulk email (more than 3 recipients)
- [ ] Any LinkedIn post, message, or connection request
- [ ] WhatsApp message of 100 words or more
- [ ] WhatsApp message to an unknown number
- [ ] Any message containing a link
- [ ] Deleting or moving files outside the vault
- [ ] Changing account settings or credentials
- [ ] Sharing or forwarding sensitive documents

---

## 5. Auto-Approved Actions (No Approval Needed)

> These happen automatically — safe, reversible, internal only.

- [x] Reading emails (read-only Gmail access)
- [x] Drafting emails to known contacts (under 500 words, no financial content)
- [x] WhatsApp replies under 100 words to known contacts
- [x] Creating `.md` files inside the vault
- [x] Updating `Dashboard.md`
- [x] Writing log entries to `Logs/`
- [x] Tracking processed items in JSON logs
- [x] Detecting new files in `Inbox/`
- [x] Building plan files in `Plans/`

---

## 6. Data Flow

```
INPUTS                        PROCESSING                  OUTPUT
-----------                   ----------------            -----------
Gmail (unread)  -------+
                       +----> Needs_Action/ --------> You Review
Inbox/ (files)  -------+      (.md files)             You Decide
                                                       |
                                                       v
                                                    Done/
                                                  (archived)
```

---

## 7. Security Rules

| Rule | Detail |
|------|--------|
| OAuth2 scopes | `gmail.readonly` + `gmail.compose` + `gmail.send` — read, draft, and send emails |
| Credentials | Stored locally, never committed to git |
| Token refresh | Automatic, no manual login after first time |
| No external API calls | All processing is local Python scripts + email MCP server |
| Send gate | Every outbound email requires HITL approval first (see Section 3A) |

---

## 8. What This System Does NOT Do

| Limitation | Why |
|------------|-----|
| Does not send emails without approval | Human-in-the-loop required for all outbound mail |
| Does not make decisions autonomously | Human approves every consequential action |
| Does not use AI/LLM for analysis | Silver Tier — orchestration system only |
| Does not run 24/7 automatically | Must be started manually (or via .bat file) |
| Does not access any other accounts | Only configured Gmail account |

---

> **Bottom line:** This AI Employee **watches and reports**.
> All decisions and actions are made by the human owner.
