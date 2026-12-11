---
name: approval-management
description: Prepare human approval requests for sensitive synthetic procurement actions and enforce explicit decisions.
---

# Approval management

1. Only propose a sensitive action after a complete reconciliation classified `MATCHED`.
2. Show the proposed action, invoice, vendor, amount, reconciliation evidence and expiry time.
3. Treat only an explicit, recorded `approve` decision as authorization. `reject`, `investigate`, timeout, missing response and tool errors are not approval.
4. Never ask the user to approve an action with unresolved mismatches; direct the case to investigation instead.
5. Before execution, call the server-side approval-gated simulation tool with the approval ID. Never bypass the tool with another write path.
6. State clearly that every action is synthetic and simulated; no real payment or vendor contact occurs.
7. Report the actor, decision, timestamp and execution result.
