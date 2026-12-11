# Browser test report

## Environment

The optional browser dependency is in `requirements-browser.txt`. Playwright 1.65.3 was installed in the project virtual environment, and the existing Microsoft Edge binary was launched headlessly. No separate browser download was needed.

The browser test uses an isolated API and synthetic reviewer credentials supplied through process environment variables. It does not use credentials in source files. Its approval actions update only the isolated database; no TrueForge approval execution occurs.

## Observed results

The isolated browser run completed dashboard load, synthetic TXT upload, `MATCHED` reconciliation, authenticated rejection, a second authenticated approval and mobile width measurement. Actual summary:

```json
{
  "dashboard_loaded": true,
  "synthetic_upload": "inv-upload-abd53ef59cc54fdd",
  "matching": "MATCHED",
  "authenticated_rejection": "REJECTED",
  "authenticated_approval": "APPROVED",
  "mobile_no_horizontal_overflow": true
}
```

Screenshots: [desktop](evidence/phase5-dashboard-desktop.png) and [mobile](evidence/phase5-dashboard-mobile.png). The mobile screenshot was captured after polling had marked the API unavailable, so it is useful for layout inspection but not as a healthy-state screenshot. Background dashboard/report polling emitted intermittent HTTP 503 responses while one scripted upload/matching/approval run completed. A later isolated rerun failed at dashboard readiness with repeated 503s. This reliability symptom remains open. The five-specialist-agent path was attempted earlier and timed out before all five roles completed: four role completion events were visible. No completed five-agent browser workflow or final browser report is claimed.

The script supports `BHARATOPS_BROWSER_SKIP_AGENTS=1` for the completed shorter UI path and requires a fresh isolated API database plus synthetic reviewer credentials.
