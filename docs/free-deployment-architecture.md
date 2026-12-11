# BharatOps AI 2.0 — Phase 7 Free Public Demo Architecture

## Overview

Phase 7 introduces a ₹0/month **Public Demo Mode** (`BHARATOPS_PUBLIC_DEMO_MODE=true`) designed for **Vercel Hobby** (frontend), **Render Free** (FastAPI backend), and **Supabase Free** (PostgreSQL), while keeping the local TrueForge + Ollama + MCP + SQLite prototype architecture intact.

```mermaid
flowchart LR
    U[Public Visitor Browser] -->|HTTPS| V[Vercel Hobby Static Frontend]
    V -->|HTTPS REST + CORS| R[Render Free FastAPI Backend]
    R -->|TLS Pooler TCP/5432 or 6543| S[(Supabase Free PostgreSQL)]
    R -->|Deterministic Engine| DET[Three-Way Matching & Exception Analysis]
    R -->|Human Auth Gate| SIM[SIMULATED_ONLY Resolution]
```

## Service Boundaries

1. **Frontend (Vercel Hobby — Free)**
   - Serves `frontend/` (`index.html`, `css/*`, `js/app.js`, and build-time generated `js/config.js`).
   - `scripts/build-vercel-config.mjs` injects `BHARATOPS_API_BASE_URL` at build time so no backend secrets or hardcoded `localhost` URLs exist in client JS.
   - Displays a clear banner (`Public Demo · Deterministic & Simulated`) and labels every workflow stage as `SIMULATED` so visitors never confuse deterministic public demo checks with live TrueForge/Ollama agent runs.

2. **Backend API (Render Free — Free)**
   - Runs `uvicorn backend.app.main:app --host 0.0.0.0 --port $PORT --workers 1` using `requirements-render.txt` (excludes heavy unused `pandas`/`numpy` and local `mcp`/`pytest` packages to fit within Render Free's 512 MB RAM and minimize cold-start time).
   - Configured with `BHARATOPS_PUBLIC_DEMO_MODE=true`, `BHARATOPS_AUTO_SEED=true`, `BHARATOPS_STORE_UPLOADS_ON_DISK=false`, `BHARATOPS_ENABLE_DOCS=false`, and per-IP rate limiting (`BHARATOPS_RATE_LIMIT_PER_MINUTE=60`).
   - Enforces strict CORS allowlisting via `BHARATOPS_CORS_ORIGINS`.

3. **Persistent Database (Supabase Free PostgreSQL)**
   - Activated automatically when `BHARATOPS_DATABASE_URL` (or `DATABASE_URL`) is set (`backend/app/database/postgres.py`).
   - Uses `psycopg[binary]` with `sslmode=require` (for non-loopback hosts), `prepare_threshold=None` (compatible with Supabase PgBouncer Session/Transaction poolers), and bounded retry backoff for Render cold starts.
   - Preserves the full schema (`SCHEMA_VERSION = 2`), append-only audit triggers, and SHA-256 `audit_chain` + `audit_checkpoints`.
   - Uploaded synthetic invoices are parsed in memory and stored as normalized records + `source_sha256` in PostgreSQL (`source_path = NULL` when `BHARATOPS_STORE_UPLOADS_ON_DISK=false`), avoiding reliance on Render's ephemeral filesystem.

4. **Local TrueForge / Ollama / MCP Environment (Unchanged)**
   - When `BHARATOPS_PUBLIC_DEMO_MODE` is unset/`false` and `BHARATOPS_DATABASE_URL` is unset, BharatOps continues using local SQLite (`data/bharatops.sqlite3`), TrueForge (`localhost:8790`), `bharatops-procurement` MCP (`127.0.0.1:8001`), and Ollama (`qwen3:4b-instruct`).
   - Public demo mode exposes **no** MCP or TrueForge administration endpoints and **never** attempts outbound calls to Ollama or TrueForge.
