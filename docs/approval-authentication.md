# Approval authentication

## Local configuration

Set the following in the environment used to start FastAPI:

```powershell
$env:BHARATOPS_REVIEWER_USERNAME = "your-reviewer-name"
$env:BHARATOPS_REVIEWER_PASSWORD = "a-long-secret-value"
```

Restart the API after changing either variable. Keep the secret out of source control and terminal transcripts. `.env.example` contains blank values only. If either setting is absent or invalid, the reviewer session and decision routes fail closed with HTTP 503.

## Dashboard and API behavior

- `GET /api/v1/reviewer/session` verifies credentials and returns the configured identity.
- The dashboard keeps its Basic Auth value in page memory only and clears it on sign-out/page reload.
- Approval decisions require HTTP Basic Auth, a decision and the exact `run_id`. The server supplies the audit actor from the configured authenticated identity; clients cannot choose it.
- The legacy resume route is authenticated too. It checks the request’s run ID and will not resume a `PENDING` approval.
- Missing/wrong credentials return 401; missing server configuration returns 503. Decision conflicts remain errors and do not overwrite an existing state.
- Auth failure and denied decisions are audited without storing the password.

## Boundaries

This is a single-reviewer local prototype configuration, not enterprise identity management. Bind the API to loopback, use synthetic data and do not expose Basic Auth over an untrusted network. No credentials are committed by this change.
