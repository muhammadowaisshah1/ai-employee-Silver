from datetime import datetime
from pathlib import Path

vault = Path("AI_Employee_Vault")
ts = datetime.now().strftime("%Y%m%d_%H%M%S")
filename = f"{ts}_gmail.com_urgent_invoice_TEST.md"

content = f"""---
type: gmail
from: client@example.com
subject: urgent invoice payment needed
keywords_found: urgent, invoice, payment
priority: high
received: {datetime.now().strftime("%Y-%m-%d")}
---

Please process urgent payment of 500 dollars for consulting services.
"""

path = vault / "Needs_Action" / filename
path.write_text(content)
print(f"[OK] Test task created: {filename}")
print(f"  Wait 15 seconds, then check: AI_Employee_Vault/Pending_Approval/")
