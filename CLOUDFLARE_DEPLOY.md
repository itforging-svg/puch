# Cloudflare Free + Render + Supabase deployment

This project is a Python Flask/Dash application (`app.py`). Because its Python dependencies (`pandas`, `numpy`, `plotly`, `openpyxl`, `psycopg2-binary`) exceed Cloudflare's Python Worker bundle size limit and Cloudflare Containers requires the Workers Paid plan, the free-tier architecture runs as:

- **Cloudflare Worker (`attendance-dashboard-puch`)**: Free-tier HTTPS edge proxy (`cloudflare-worker.mjs` + `wrangler.jsonc`) forwarding traffic to the Flask/Dash server.
- **Render (Free Web Service / Docker)**: Runs `Dockerfile` (`init_db.py` + Gunicorn) with `render.yaml`.
- **Supabase (PostgreSQL)**: Managed database connected via `DATABASE_URL`.

## 1. Prepare Supabase PostgreSQL

1. Use a dedicated Supabase project (or dedicated database) for the attendance tables (`users`, `employees`, `attendance`, `upload_history`, `employee_master_uploads`, `import_errors`).
   - Do not point `DATABASE_URL` at an existing project that already has an unrelated `public.users` table.
2. Copy the **Session Pooler** PostgreSQL connection string (`postgresql://postgres.<project-ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres`) from **Supabase Dashboard -> Connect**.
   - Session Pooler supports IPv4 connections from free container hosts such as Render, whereas Supabase direct connections may be IPv6-only.

## 2. Deploy the Flask/Dash container on Render (Free)

1. Push this repository to GitHub (or connect `https://github.com/itforging-svg/puch`).
2. In the **Render Dashboard**, choose **New + -> Blueprint** (uses `render.yaml`) or **New + -> Web Service** with **Docker** runtime.
3. Set the required environment variable:
   - `DATABASE_URL`: your Supabase Session Pooler PostgreSQL URL.
   - (`APP_ENV=production`, `WEB_CONCURRENCY=1`, and `SECRET_KEY` are configured in `render.yaml`.)
4. Wait for the first deploy to finish and pass `/health`. Note the Render URL (for example, `https://attendance-dashboard-puch.onrender.com`).

## 3. Point the Cloudflare Worker to Render

1. Set `ORIGIN_URL` in `wrangler.jsonc` (under `vars.ORIGIN_URL`) to your Render service URL, or set it via Wrangler:
   ```powershell
   npx wrangler deploy --var ORIGIN_URL:https://your-service.onrender.com
   ```
2. Verify `/health` and `/healthz` through your Cloudflare Worker URL (`https://attendance-dashboard-puch.<your-subdomain>.workers.dev/healthz`).

## 4. Create the first Admin user

Run `create_admin_user.py` once against the Supabase `DATABASE_URL` (for example from Render Shell or locally with a Python virtual environment):

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
.\CloudflareInitializeDatabase.ps1
```
