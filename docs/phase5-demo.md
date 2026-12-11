# Phase 5 demo guide (synthetic data only)

This is a local walkthrough script, not a claim that all steps have passed in a browser. Keep FastAPI and MCP bound to loopback. Configure a test reviewer identity in environment variables before starting FastAPI. Use a fresh isolated database for any approval action.

1. Open the dashboard and confirm its API health indicator.
2. Upload `data/synthetic/sample-invoice.txt`, run deterministic three-way matching and show the `MATCHED` classification.
3. Request human approval. Sign in as the configured human reviewer and demonstrate that the actor comes from the authenticated session.
4. Reject one synthetic request and show the audit record. Create a fresh synthetic matched run for an approval demonstration; only explicitly approve if the demo operator intends to continue the local simulation.
5. If TrueForge/MCP complete the workflow, show the final report and `SIMULATED_ONLY` record. This is an internal record only; no real payment is connected.
6. Run the read-only audit verifier and show its JSON result.

Do not act on the preserved Phase 3 approval `c683c939-3e95-46cf-a7fb-4fa152aed8b4`. Do not enable a production connector, use real invoices, or expose the API to a network. Current browser evidence is partial and the five-role browser run is not verified; state that limitation during any presentation.
