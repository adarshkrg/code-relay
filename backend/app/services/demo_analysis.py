from __future__ import annotations

import json
import sqlite3
from typing import Any

from backend.app.services.approvals import ApprovalError, request_payment_approval
from backend.app.services.audit import append_audit
from backend.app.services.reconciliation import report_for_run, utc_now


_FINDING_EXPLANATIONS: dict[str, dict[str, str]] = {
    "MISSING_INFORMATION": {
        "title": "Required invoice fields missing",
        "explanation": "One or more mandatory invoice header or line-item fields are incomplete.",
        "resolution": "Simulated hold: request a complete synthetic invoice before reconciliation can proceed.",
    },
    "PURCHASE_ORDER_NOT_FOUND": {
        "title": "Purchase order not found",
        "explanation": "The referenced PO number does not exist in synthetic procurement records.",
        "resolution": "Simulated hold: verify PO reference with procurement records; no approval can be requested.",
    },
    "GOODS_RECEIPT_MISSING": {
        "title": "Goods receipt note missing",
        "explanation": "No goods receipt (GRN) has been recorded against the referenced purchase order.",
        "resolution": "Simulated hold: wait for receiving confirmation before considering settlement.",
    },
    "VENDOR_NOT_FOUND": {
        "title": "Vendor record not found",
        "explanation": "The vendor identifier on the invoice is absent from the synthetic vendor master.",
        "resolution": "Simulated hold: reject or onboard synthetic vendor before processing.",
    },
    "VENDOR_NOT_ACTIVE": {
        "title": "Vendor is not active",
        "explanation": "The synthetic vendor account is suspended or inactive.",
        "resolution": "Simulated block: manual compliance review required.",
    },
    "VENDOR_MISMATCH": {
        "title": "Invoice vendor differs from PO vendor",
        "explanation": "The vendor listed on the invoice does not match the vendor on the purchase order.",
        "resolution": "Simulated investigation: block payment approval until vendor identity mismatch is resolved.",
    },
    "GRN_PO_MISMATCH": {
        "title": "GRN does not belong to PO",
        "explanation": "The linked goods receipt references a different purchase order.",
        "resolution": "Simulated investigation: re-link the correct GRN record.",
    },
    "POSSIBLE_DUPLICATE_INVOICE": {
        "title": "Duplicate invoice candidate detected",
        "explanation": "Another synthetic invoice exists with the same vendor ID and invoice number.",
        "resolution": "Simulated duplicate hold: compare invoice dates and prior runs to avoid double settlement.",
    },
    "INVOICE_PO_QUANTITY_MISMATCH": {
        "title": "Invoice quantity exceeds or differs from PO",
        "explanation": "Billed line-item quantity differs from ordered quantity on the purchase order.",
        "resolution": "Simulated exception: flag quantity variance for buyer verification or credit memo.",
    },
    "INVOICE_GRN_QUANTITY_MISMATCH": {
        "title": "Invoice quantity differs from received GRN quantity",
        "explanation": "Billed line-item quantity does not match goods physically received.",
        "resolution": "Simulated exception: hold excess quantity pending receiving adjustment.",
    },
    "PO_GRN_QUANTITY_MISMATCH": {
        "title": "PO quantity differs from GRN quantity",
        "explanation": "Delivered goods quantity differs from the original purchase order.",
        "resolution": "Simulated investigation: confirm partial delivery or short-shipment status.",
    },
    "UNIT_PRICE_MISMATCH": {
        "title": "Invoice unit price differs from PO unit price",
        "explanation": "Billed SKU unit price does not match the contracted purchase order unit price.",
        "resolution": "Simulated exception: escalate price variance for buyer rate verification.",
    },
    "SUBTOTAL_CALCULATION_MISMATCH": {
        "title": "Subtotal arithmetic mismatch",
        "explanation": "Line-item quantities multiplied by unit prices do not equal the declared subtotal.",
        "resolution": "Simulated hold: correct invoice arithmetic before approval.",
    },
    "TAX_CALCULATION_MISMATCH": {
        "title": "Tax arithmetic mismatch",
        "explanation": "Sum of line-item taxes differs from the declared invoice tax.",
        "resolution": "Simulated hold: verify tax calculation.",
    },
    "TOTAL_CALCULATION_MISMATCH": {
        "title": "Total arithmetic mismatch",
        "explanation": "Subtotal plus tax does not equal the declared invoice total.",
        "resolution": "Simulated hold: verify invoice total.",
    },
    "CURRENCY_MISMATCH": {
        "title": "Currency mismatch",
        "explanation": "Invoice currency differs from purchase order currency.",
        "resolution": "Simulated investigation: resolve currency discrepancy.",
    },
}


def run_public_demo_analysis(conn: Any, run_id: str) -> dict[str, Any]:
    """Run deterministic exception analysis and simulated workflow without TrueForge, MCP, or Ollama."""
    run = conn.execute(
        "SELECT r.invoice_id,x.result_json FROM reconciliation_runs r "
        "JOIN reconciliation_results x ON x.run_id=r.run_id WHERE r.run_id=?",
        (run_id,),
    ).fetchone()
    if not run:
        raise ValueError("Completed deterministic run is required before demo analysis.")

    invoice_id = run["invoice_id"]
    deterministic = json.loads(run["result_json"])
    invoice = conn.execute("SELECT * FROM invoices WHERE invoice_id=?", (invoice_id,)).fetchone()
    findings = deterministic.get("findings", [])
    classification = deterministic.get("classification", "NEEDS_INVESTIGATION")
    now = utc_now()

    exception_details = []
    for finding in findings:
        code = finding.get("code", "UNKNOWN_FINDING")
        meta = _FINDING_EXPLANATIONS.get(
            code,
            {
                "title": code,
                "explanation": "Deterministic rule flagged a procurement discrepancy.",
                "resolution": "Simulated hold: manual review required.",
            },
        )
        exception_details.append({
            "code": code,
            "severity": finding.get("severity", "high"),
            "title": meta["title"],
            "explanation": meta["explanation"],
            "simulated_resolution": meta["resolution"],
            "evidence": finding.get("evidence", {}),
        })

    if classification == "MATCHED":
        decision_class = "REQUIRES_HUMAN_APPROVAL"
        approval_required = True
        rationale = "Deterministic three-way checks passed with zero discrepancies. Ready for authenticated human approval simulation."
        next_action = "Review the pending request in the Approval Center. Approving records SIMULATED_ONLY without real payment."
    elif classification == "REJECTED_OR_BLOCKED":
        decision_class = "REJECTED_OR_BLOCKED"
        approval_required = False
        rationale = "Required invoice fields or linked PO/GRN/vendor records are missing. Simulated resolution is blocked."
        next_action = "Supply missing procurement records or complete invoice fields; no approval can be requested."
    else:
        decision_class = "NEEDS_INVESTIGATION"
        approval_required = False
        rationale = f"Deterministic engine detected {len(findings)} exception(s). Simulated payment approval is blocked."
        next_action = "Investigate each deterministic finding above; no real payment or vendor notification is sent."

    approval_record = None
    if approval_required:
        try:
            approval_record = request_payment_approval(
                conn,
                run_id,
                {
                    "source": "public-demo-deterministic-analyzer",
                    "execution_mode": "PUBLIC_DEMO_SIMULATED",
                    "invoice_id": invoice_id,
                    "classification": decision_class,
                    "action": "SIMULATED_ONLY",
                    "findings": findings,
                },
            )
        except ApprovalError:
            approval_record = conn.execute(
                "SELECT approval_id,status,requested_at,expires_at FROM approval_requests WHERE run_id=? ORDER BY requested_at DESC LIMIT 1",
                (run_id,),
            ).fetchone()
            approval_record = dict(approval_record) if approval_record else None

    extraction_status = invoice["extraction_status"] if invoice else "UNKNOWN"
    roles = {
        "invoice_extraction": {
            "invoice_id": invoice_id,
            "mode": "DETERMINISTIC_SIMULATED",
            "simulated": True,
            "extraction_status": extraction_status,
            "source_sha256": invoice["source_sha256"] if invoice else None,
            "backend_validation": {"status": "VERIFIED" if extraction_status == "COMPLETE" else "REQUIRES_REVIEW"},
        },
        "procurement_verification": {
            "invoice_id": invoice_id,
            "mode": "DETERMINISTIC_SIMULATED",
            "simulated": True,
            "comparisons_count": len(deterministic.get("comparisons", [])),
            "discrepancy_codes": [f.get("code") for f in findings],
            "summary": f"Three-way deterministic check result: {deterministic.get('match_status')}.",
        },
        "risk_analysis": {
            "invoice_id": invoice_id,
            "mode": "DETERMINISTIC_SIMULATED",
            "simulated": True,
            "severity": "low" if not findings else "high",
            "risk_indicators": exception_details,
        },
        "decision_planning": {
            "invoice_id": invoice_id,
            "mode": "DETERMINISTIC_SIMULATED",
            "simulated": True,
            "classification": decision_class,
            "approval_required": approval_required,
            "rationale": rationale,
            "recommended_next_action": next_action,
        },
        "reconciliation_reporting": {
            "invoice_id": invoice_id,
            "mode": "DETERMINISTIC_SIMULATED",
            "simulated": True,
            "summary": (
                f"Public demo deterministic analysis (simulated, no live LLM/TrueForge): "
                f"{classification} with {len(findings)} finding(s). {next_action}"
            ),
            "exception_analysis": exception_details,
            "approval_status": approval_record["status"] if approval_record else "NOT_REQUESTED",
            "next_steps": [
                next_action,
                "All operations in public demo mode are synthetic and simulated only; no real payment or vendor notification occurs.",
            ],
            "risk_indicators": exception_details,
        },
    }
    empty_trace = {
        "mode": "PUBLIC_DEMO_SIMULATED",
        "trueforge_used": False,
        "ollama_used": False,
        "mcp_used": False,
        "tool_calls": [],
    }
    traces = {role_key: dict(empty_trace) for role_key in roles}

    for role_key, output in roles.items():
        append_audit(conn, run_id, "system:public-demo-simulator", "AGENT_ROLE_STARTED", {"role": role_key, "mode": "PUBLIC_DEMO_SIMULATED"}, now)
        append_audit(
            conn,
            run_id,
            "system:public-demo-simulator",
            "AGENT_ROLE_COMPLETED",
            {"role": role_key, "mode": "PUBLIC_DEMO_SIMULATED", "simulated": True, "output": output, "trace": traces[role_key]},
            now,
        )

    final_report = roles["reconciliation_reporting"]
    append_audit(conn, run_id, "system:public-demo-simulator", "AGENT_FINAL_REPORT", final_report, now)

    report = report_for_run(conn, run_id) or {}
    report["execution_mode"] = "PUBLIC_DEMO_SIMULATED"
    report["live_agents_executed"] = False
    report["simulated_only"] = True
    report["agent_workflow"] = {
        "status": "COMPLETED",
        "execution_mode": "PUBLIC_DEMO_SIMULATED",
        "live_agents_executed": False,
        "simulated_only": True,
        "roles": roles,
        "trace": traces,
        "approval_checkpoint": {
            "status": "PUBLIC_DEMO_GATE",
            "tool_name": "execute_simulated_approval",
            "message": "Public demo uses authenticated server-side simulated approval (no TrueForge/Ollama dependency).",
        } if approval_record else None,
    }
    report["agent_report"] = final_report

    encoded_result = json.dumps(report, sort_keys=True)
    existing_state = conn.execute("SELECT attempt FROM agent_workflow_states WHERE run_id=?", (run_id,)).fetchone()
    if existing_state:
        conn.execute(
            "UPDATE agent_workflow_states SET status='COMPLETED',current_role=NULL,error_code=NULL,result_json=?,updated_at=?,completed_at=? WHERE run_id=?",
            (encoded_result, now, now, run_id),
        )
    else:
        conn.execute(
            "INSERT INTO agent_workflow_states(run_id,status,current_role,attempt,error_code,result_json,started_at,updated_at,completed_at) "
            "VALUES(?,'COMPLETED',NULL,1,NULL,?,?,?,?)",
            (run_id, encoded_result, now, now, now),
        )
    append_audit(conn, run_id, "system:public-demo-simulator", "AGENT_WORKFLOW_COMPLETED", {"run_id": run_id, "execution_mode": "PUBLIC_DEMO_SIMULATED"}, now)
    conn.commit()
    return report
