# BharatOps AI 2.0 — Free Public Demo Deployment Guide (₹0 Tier)

Follow these steps to deploy the synthetic-only public demo across **Supabase Free**, **Render Free**, and **Vercel Hobby** without incurring paid charges or exposing secrets.

> **Important:** Do not upload real customer, vendor, bank, or procurement records. Keep `BHARATOPS_PUBLIC_DEMO_MODE=true`.

---

## 1. Create Supabase Free PostgreSQL Database

1. Create a free project in **Supabase** (no billing upgrade required).
2. Open **Project Settings -> Database -> Connection string**.
3. Select the **Session pooler** (IPv4-compatible, port `5432`) or **Transaction pooler** (port `6543`) URI — **do not** use an IPv6-only direct host from Render Free.
4. Copy the PostgreSQL connection URI (for example: `postgresql://postgres.<project-ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres?sslmode=require`). Keep the password secret.

---

## 2. Deploy FastAPI Backend on Render Free

1. Push this repository (verified clean, no `.env`, no `data/*.sqlite3`, no `data/uploads/`) to your GitHub repository.
2. In **Render**, choose **New + -> Blueprint** (uses [render.yaml](../render.yaml)) or **New + -> Web Service** pointing to the repository:
   - **Plan**: `Free`
   - **Runtime**: `Python`
   - **Build Command**: `pip install -r requirements-render.txt`
   - **Start Command**: `uvicorn backend.app.main:app --host 0.0.0.0 --port $PORT --workers 1`
   - **Health Check Path**: `/health`
3. Set these **Environment Variables** in Render:

| Variable | Value / Example | Secret? |
|---|---|---|
| `PYTHON_VERSION` | `3.14.7` | No |
| `BHARATOPS_PUBLIC_DEMO_MODE` | `true` | No |
| `BHARATOPS_AUTO_SEED` | `true` | No |
| `BHARATOPS_STORE_UPLOADS_ON_DISK` | `false` | No |
| `BHARATOPS_ENABLE_DOCS` | `false` | No |
| `BHARATOPS_APPROVAL_TIMEOUT_MINUTES` | `30` | No |
| `BHARATOPS_RATE_LIMIT_PER_MINUTE` | `60` | No |
| `BHARATOPS_DATABASE_URL` | Your Supabase pooled PostgreSQL URI | **Yes** |
| `BHARATOPS_CORS_ORIGINS` | `https://<your-vercel-domain>.vercel.app` | No |
| `BHARATOPS_REVIEWER_USERNAME` | Synthetic reviewer username (e.g. `demo-reviewer`) | **Yes** |
| `BHARATOPS_REVIEWER_PASSWORD` | Long random passphrase | **Yes** |

4. Deploy and wait for `GET https://<your-render-service>.onrender.com/health` to return HTTP `200` with `"mode": "public-demo-synthetic"`, `"database_backend": "postgresql"`, and `"external_ai_dependencies": false`.
   - On first startup, `BHARATOPS_AUTO_SEED=true` initializes PostgreSQL tables, triggers, and the 7 synthetic procurement scenarios automatically.

---

## 3. Deploy Static Frontend on Vercel Hobby

1. In **Vercel**, import the same GitHub repository:
   - **Root Directory**: `.` (repository root / leave blank — `.vercelignore` excludes `backend/`, `mcp_server/`, and `requirements*.txt` so Vercel never detects FastAPI)
   - **Framework Preset**: `Other` (enforced by `"framework": null` in [vercel.json](../vercel.json))
   - **Build Command**: `node scripts/build-vercel-config.mjs` (read from `vercel.json`)
   - **Output Directory**: `frontend` (read from `vercel.json`)
2. Add this **Environment Variable** in Vercel:
   - `VITE_API_BASE_URL` = `https://<your-render-service>.onrender.com` (no trailing slash; `BHARATOPS_API_BASE_URL` is also supported).
3. Deploy. Vercel runs `node scripts/build-vercel-config.mjs` to generate `frontend/js/config.js` and publishes `frontend/`.
4. Copy the final `https://<your-vercel-domain>.vercel.app` URL back into Render's `BHARATOPS_CORS_ORIGINS` and redeploy Render if the domain changed.

---

## 4. Verify the Public Demo

1. Open `https://<your-vercel-domain>.vercel.app`.
2. Confirm the top badge shows **Public Demo · Deterministic & Simulated (No Live LLM)** and the status pill shows **Public demo API connected · synthetic DB**.
3. Test all scenarios using the quick-pick chips or upload [sample-invoice.txt](../data/synthetic/sample-invoice.txt):
   - `inv-correct-001` (`MATCHED`)
   - `inv-amount-002` (`UNIT_PRICE_MISMATCH`)
   - `inv-quantity-005` (`INVOICE_PO_QUANTITY_MISMATCH`)
   - `inv-duplicate-003` (`POSSIBLE_DUPLICATE_INVOICE`)
4. Click **Run deterministic exception analysis (Simulated)** to verify simulated findings without TrueForge/Ollama.
5. Sign in with your configured `BHARATOPS_REVIEWER_USERNAME` / `BHARATOPS_REVIEWER_PASSWORD`, approve a matched run, and verify `SIMULATED_ONLY` is recorded (no real payment or vendor notification).
6. Refresh the page / wait for a Render cold start and confirm runs, approvals, and audit records persist in Supabase PostgreSQL.
