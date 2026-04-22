"""
plan_builder.py
===============
Fills AI_Employee_Vault/Templates/plan_template.md and writes a
completed PLAN_<task_stem>.md to the /Plans folder.

Used by orchestrator.py in dry-run mode AND as a Claude Code
callable utility when running live.

Usage (standalone):
    python plan_builder.py --task AI_Employee_Vault/Needs_Action/task.md

Usage (imported):
    from plan_builder import build_plan, PlanData
    plan_path = build_plan(task_file, PlanData(...))
"""

import re
import os
import sys
import argparse
from pathlib import Path
from datetime import datetime
from dataclasses import dataclass, field
from dotenv import load_dotenv

load_dotenv()

VAULT_PATH = Path(os.getenv("VAULT_PATH", "./AI_Employee_Vault"))
TEMPLATE_PATH = VAULT_PATH / "Templates" / "plan_template.md"
PLANS_DIR = VAULT_PATH / "Plans"
PENDING_APPROVAL_DIR = VAULT_PATH / "Pending_Approval"
HANDBOOK_PATH = VAULT_PATH / "Company_Handbook.md"


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

@dataclass
class PlanData:
    """All fields needed to render a complete Plan.md."""
    objective: str
    analysis: str
    steps: list[str]                          # plain text step descriptions
    needs_approval: bool
    approval_details: str = "No approval required."
    priority: str = "medium"                  # high / medium / low
    risk_level: str = "LOW"                   # LOW / MEDIUM / HIGH
    risk_notes: str = ""
    dependencies: str = "None."
    estimated_time: str = "15 minutes"
    completion_criteria: str = "Task moved to /Done with no errors."
    task_source: str = ""                     # e.g. whatsapp / gmail / linkedin
    task_file: str = ""


# ---------------------------------------------------------------------------
# Handbook rule checker
# ---------------------------------------------------------------------------

def check_approval_needed(task_content: str, task_type: str = "") -> tuple[bool, str]:
    """
    Apply Company Handbook rules to determine if human approval is needed.
    Returns (needs_approval: bool, reason: str).
    """
    content_lower = task_content.lower()

    # Always require approval
    if any(kw in content_lower for kw in ["delete", "remove file", "drop table"]):
        return True, "File/data deletion always requires human approval (Handbook rule)."

    # Payment threshold check
    import re as _re
    amounts = _re.findall(r'\$\s?(\d[\d,]*(?:\.\d{2})?)', task_content)
    for amount_str in amounts:
        amount = float(amount_str.replace(",", ""))
        if amount > 100:
            return True, f"Payment of ${amount_str} exceeds $100 threshold — requires approval."

    if "payment" in content_lower and "new payee" in content_lower:
        return True, "New payee payment requires human approval (Handbook rule)."

    # Unknown contacts
    if task_type == "email" and "unknown" in content_lower:
        return True, "Email to unknown contact requires approval (Handbook rule)."

    # High urgency with financial implications
    if any(kw in content_lower for kw in ["invoice", "wire transfer", "bank"]):
        return True, "Financial transaction keyword detected — approval recommended."

    return False, "No handbook rule requires approval for this task."


# ---------------------------------------------------------------------------
# Template renderer
# ---------------------------------------------------------------------------

def _render_steps(steps: list[str]) -> str:
    """Convert a list of step strings into markdown checkboxes."""
    return "\n".join(f"- [ ] {step}" for step in steps)


def render_plan(data: PlanData) -> str:
    """Fill the template with PlanData values and return the rendered string."""
    if not TEMPLATE_PATH.exists():
        raise FileNotFoundError(
            f"Plan template not found: {TEMPLATE_PATH}\n"
            "Expected at: AI_Employee_Vault/Templates/plan_template.md"
        )

    template = TEMPLATE_PATH.read_text(encoding="utf-8")

    replacements = {
        "{{created}}":            datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S"),
        "{{priority}}":           data.priority.lower(),
        "{{needs_approval}}":     "yes" if data.needs_approval else "no",
        "{{task_source}}":        data.task_source or "unknown",
        "{{task_file}}":          data.task_file or "unknown",
        "{{risk_level}}":         data.risk_level.upper(),
        "{{objective}}":          data.objective,
        "{{analysis}}":           data.analysis,
        "{{steps}}":              _render_steps(data.steps),
        "{{approval_details}}":   data.approval_details,
        "{{dependencies}}":       data.dependencies,
        "{{estimated_time}}":     data.estimated_time,
        "{{completion_criteria}}": data.completion_criteria,
        "{{risk_notes}}":         data.risk_notes or "No significant risks identified.",
    }

    result = template
    for placeholder, value in replacements.items():
        result = result.replace(placeholder, value)

    return result


# ---------------------------------------------------------------------------
# Main builder
# ---------------------------------------------------------------------------

def build_plan(task_file: Path, data: PlanData) -> Path:
    """
    Render the plan template and write it to /Plans/PLAN_<stem>.md.
    Returns the path of the written plan file.
    """
    PLANS_DIR.mkdir(parents=True, exist_ok=True)

    plan_content = render_plan(data)
    plan_path = PLANS_DIR / f"PLAN_{task_file.stem}.md"
    plan_path.write_text(plan_content, encoding="utf-8")

    print(f"[plan_builder] Plan written: {plan_path.name}")
    return plan_path


def build_approval_request(task_file: Path, data: PlanData,
                            task_content: str) -> Path:
    """
    Write an APPROVAL_<stem>.md into /Pending_Approval for human review.
    Returns the path of the approval file.
    """
    PENDING_APPROVAL_DIR.mkdir(parents=True, exist_ok=True)

    approval_path = PENDING_APPROVAL_DIR / f"APPROVAL_{task_file.stem}.md"
    now = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")

    content = f"""---
type: approval_request
task_file: {task_file.name}
priority: {data.priority}
created: {now}
status: pending
---

## Approval Request

**Task:** {task_file.name}
**Source:** {data.task_source or 'unknown'}
**Priority:** {data.priority.upper()}
**Reason approval is needed:** {data.approval_details}

---

## Task Summary

**Objective:** {data.objective}

**Analysis:**
{data.analysis}

**Proposed Steps:**
{_render_steps(data.steps)}

**Risk Level:** {data.risk_level}

---

## Original Task Content

```
{task_content[:1000]}{'...' if len(task_content) > 1000 else ''}
```

---

## Human Decision Required

To **approve**: move this file to `/Approved`
To **reject**: move this file to `/Rejected`

*Created by orchestrator at {now}*
"""
    approval_path.write_text(content, encoding="utf-8")
    print(f"[plan_builder] Approval request written: {approval_path.name}")
    return approval_path


# ---------------------------------------------------------------------------
# Auto-plan from task file (used by orchestrator dry-run and Claude)
# ---------------------------------------------------------------------------

def auto_plan_from_task(task_file: Path) -> tuple[Path, Path | None]:
    """
    Read a task .md file, apply handbook rules, and generate:
      - A PLAN_<stem>.md in /Plans
      - An APPROVAL_<stem>.md in /Pending_Approval (if needed)

    Returns (plan_path, approval_path_or_None).

    This is the function Claude Code calls in live mode to
    analyse a task and create the plan files automatically.
    """
    if not task_file.exists():
        raise FileNotFoundError(f"Task file not found: {task_file}")

    task_content = task_file.read_text(encoding="utf-8")

    # --- Detect task type from frontmatter ---
    task_type_match = re.search(r'^type:\s*(\S+)', task_content, re.MULTILINE)
    task_type = task_type_match.group(1).lower() if task_type_match else "unknown"

    from_match = re.search(r'^from:\s*(.+)', task_content, re.MULTILINE)
    sender = from_match.group(1).strip() if from_match else "unknown"

    keywords_match = re.search(r'^keywords_found:\s*(.+)', task_content, re.MULTILINE)
    keywords = keywords_match.group(1).strip() if keywords_match else ""

    priority_match = re.search(r'^priority:\s*(\S+)', task_content, re.MULTILINE)
    raw_priority = priority_match.group(1).lower() if priority_match else "medium"
    priority = raw_priority if raw_priority in ("high", "medium", "low") else "medium"

    # --- Build analysis ---
    analysis = (
        f"Incoming {task_type} task from **{sender}**. "
    )
    if keywords:
        analysis += f"Priority keywords detected: `{keywords}`. "
    analysis += (
        f"Task file: `{task_file.name}`. "
        f"Reviewed against Company Handbook rules."
    )

    # --- Determine steps based on task type ---
    steps_map: dict[str, list[str]] = {
        "whatsapp": [
            f"Read the full message from {sender} on WhatsApp Web",
            "Identify the specific request or question",
            "Draft an appropriate response",
            "Send reply (after approval if required)",
            "Mark task complete and move to /Done",
        ],
        "linkedin": [
            f"Review the LinkedIn activity from {sender}",
            "Determine required action (reply / accept / forward)",
            "Draft response or action plan",
            "Execute action (after approval if required)",
            "Mark task complete and move to /Done",
        ],
        "gmail": [
            f"Read the full email from {sender}",
            "Identify action required (reply / forward / file)",
            "Draft response if needed",
            "Send reply or take action (after approval if required)",
            "Archive email and mark task complete",
        ],
        "action-required": [
            "Read and understand the full task details",
            "Identify stakeholders and resources needed",
            "Draft action plan",
            "Execute approved steps",
            "Mark task complete and move to /Done",
        ],
    }
    steps = steps_map.get(task_type, steps_map["action-required"])

    # --- Handbook approval check ---
    needs_approval, approval_reason = check_approval_needed(task_content, task_type)

    # High priority tasks always go for approval in this system
    if priority == "high" and keywords:
        needs_approval = True
        approval_reason = f"High-priority task with keywords ({keywords}) — human review required."

    # --- Risk level ---
    if needs_approval or priority == "high":
        risk_level = "MEDIUM"
        risk_notes = "Task involves keyword-triggered action or financial/communication action. Human approval requested."
    else:
        risk_level = "LOW"
        risk_notes = "Routine task. No sensitive data or financial transactions detected."

    # --- Estimated time ---
    time_map = {"high": "5 minutes", "medium": "15 minutes", "low": "30 minutes"}
    estimated_time = time_map.get(priority, "15 minutes")

    # --- Assemble PlanData ---
    plan_data = PlanData(
        objective=f"Process incoming {task_type} task from {sender}",
        analysis=analysis,
        steps=steps,
        needs_approval=needs_approval,
        approval_details=approval_reason if needs_approval else "No approval required.",
        priority=priority,
        risk_level=risk_level,
        risk_notes=risk_notes,
        dependencies=f"Company Handbook, task file: {task_file.name}",
        estimated_time=estimated_time,
        completion_criteria=(
            f"Task file moved to /Done. "
            f"Action taken for {sender}'s {task_type} message. "
            "Audit log entry written."
        ),
        task_source=task_type,
        task_file=task_file.name,
    )

    plan_path = build_plan(task_file, plan_data)

    approval_path = None
    if needs_approval:
        approval_path = build_approval_request(task_file, plan_data, task_content)

    return plan_path, approval_path


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate a Plan.md from a task file")
    parser.add_argument(
        "--task", required=True,
        help="Path to the task .md file (e.g. AI_Employee_Vault/Needs_Action/task.md)"
    )
    parser.add_argument(
        "--vault", default=str(VAULT_PATH),
        help="Path to the vault root"
    )
    args = parser.parse_args()

    VAULT_PATH = Path(args.vault)
    TEMPLATE_PATH = VAULT_PATH / "Templates" / "plan_template.md"
    PLANS_DIR = VAULT_PATH / "Plans"
    PENDING_APPROVAL_DIR = VAULT_PATH / "Pending_Approval"
    HANDBOOK_PATH = VAULT_PATH / "Company_Handbook.md"

    task_path = Path(args.task)

    print(f"Building plan for: {task_path.name}")
    plan, approval = auto_plan_from_task(task_path)
    print(f"Plan:     {plan}")
    print(f"Approval: {approval or 'Not required'}")
