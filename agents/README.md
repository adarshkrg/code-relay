# Agent role contracts

TrueForge orchestration is not yet configured because this instance has no model provider. These role contracts describe the expected sub-agent outputs; they do not represent agents that have run.

- Extraction: `fields`, `missing_fields`, `uncertain_fields`, `source_evidence`.
- Verification: `match_status`, `comparisons`, `mismatched_fields`, `evidence`.
- Risk: `risk_indicators`, `severity`, `investigation_questions`.
- Decision: `classification`, `rationale`, `proposed_action`, `approval_required`.
- Reporting: `summary`, `findings`, `approval_status`, `next_steps`.
