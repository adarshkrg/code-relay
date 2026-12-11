# BharatOps AI 2.0 — Phase 7 Status (Free Public Demo Preparation)

Updated 2026-12-11. Scope: preparing a ₹0/month public synthetic demo on **Vercel Hobby + Render Free + Supabase Free PostgreSQL** while keeping the local TrueForge/Ollama/MCP environment untouched.

## Implemented Capabilities

| Area | Status | Notes |
|---|---|---|
| Public Demo Mode (`BHARATOPS_PUBLIC_DEMO_MODE=true`) | Implemented & tested | Runs deterministic three-way matching, exception analysis, and `SIMULATED_ONLY` approval resolution with zero TrueForge/Ollama/MCP dependency. |
| PostgreSQL / Supabase Adapter (`backend/app/database/postgres.py`) | Implemented & unit-tested | Supports `BHARATOPS_DATABASE_URL` / `DATABASE_URL`, TLS (`sslmode=require`), PgBouncer compatibility (`prepare_threshold=None`), append-only audit triggers, and SHA-256 `audit_chain`. Verified with an in-memory `psycopg` simulation; live Supabase connection requires deploying with a Supabase URI. |
| Ephemeral Disk Avoidance | Implemented & tested | `BHARATOPS_STORE_UPLOADS_ON_DISK=false` in public demo mode stores normalized invoice fields and `source_sha256` in DB with `source_path=NULL`. |
| Frontend Cross-Origin Config (`frontend/js/config.js`, `vercel.json`) | Implemented & tested | Build-time `scripts/build-vercel-config.mjs` injects `BHARATOPS_API_BASE_URL`; `CORS` middleware restricts allowed origins via `BHARATOPS_CORS_ORIGINS`. |
| Render Free Optimization (`render.yaml`, `requirements-render.txt`) | Prepared | Single worker (`--workers 1`), lean dependency list (no `pandas`/`numpy`/`pytest`/`mcp`), `/docs` disabled by default in public demo mode, bounded per-IP rate limiting (`60/min`). |
| Local TrueForge / Ollama / MCP Compatibility | Preserved | Existing local mode and all 62 pre-existing tests remain green without modifying TrueForge/Ollama/MCP workflows. |

## Known Limitations & Blockers

1. **No Live Cloud Push/Deployment Yet**: Per Phase 7 rules, code has not been pushed to GitHub (`https://github.com/adarshkrg/code-relay.git`) or deployed to Vercel/Render/Supabase pending review of local test results and deployment configuration.
2. **Live Supabase/Render Cold-Start Verification Pending Deployment**: PostgreSQL query translation, schema/trigger behavior, and sanitized `503 DATABASE_UNAVAILABLE` failure handling were verified locally using a mocked `psycopg` driver; live Supabase pooler and Render Free deployment checks must be run after provisioning those free accounts.
3. **Simulated AI Labels in Public Demo**: Public demo mode executes deterministic rule-based exception analysis (`PUBLIC_DEMO_SIMULATED`) and does **not** run Ollama `qwen3:4b-instruct` or TrueForge.
