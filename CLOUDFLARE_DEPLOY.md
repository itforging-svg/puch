# Cloudflare Free + Railway (or Render) + Supabase Deployment

This project is a Python Flask/Dash application (`app.py`). Because its Python dependencies (`pandas`, `numpy`, `plotly`, `openpyxl`, `psycopg2-binary`) exceed Cloudflare's Python Worker bundle size limit and Cloudflare Containers requires the Workers Paid plan, the free-tier architecture runs as:

- **Cloudflare Worker (`attendance-dashboard-puch`)**: Free-tier HTTPS edge proxy (`cloudflare-worker.mjs` + `wrangler.jsonc`) forwarding traffic, session cookies, and redirects to the origin container.
- **Railway (Docker Web Service)** *(or Render via `render.yaml`)*: Runs `Dockerfile` (`init_db.py` + Gunicorn with `--timeout 300`).
- **Supabase (PostgreSQL)**: Managed database connected via `DATABASE_URL`.

## 1. Prepare Supabase PostgreSQL

1. Use a dedicated Supabase project (or dedicated database) for the attendance tables (`users`, `employees`, `attendance`, `upload_history`, `employee_master_uploads`, `import_errors`).
   - Do not point `DATABASE_URL` at a database that already has an unrelated `public.users` table.
2. Copy the PostgreSQL connection string from **Supabase Dashboard -> Connect**.
   - Prefer the **Session Pooler** URI (`postgresql://postgres.<project-ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres`) for IPv4 compatibility across all container hosts (Direct connection also works when outbound IPv6 is enabled on Railway).

## 2. Deploy the Flask/Dash container

### Option A: Railway (active production setup)
1. Create a Railway service connected to `https://github.com/itforging-svg/puch` (`main` branch, `Dockerfile` builder).
2. Set the region near your Supabase database (for example, `asia-southeast1-eqsg3a` for Asia-Pacific Supabase projects) and enable outbound IPv6 if using a direct Supabase hostname.
3. Configure service settings and environment variables:
   - **Healthcheck path**: `/health`
   - `APP_ENV=production`
   - `PORT=8080`
   - `WEB_CONCURRENCY=1`
   - `SECRET_KEY`: random secret with at least 32 characters
   - `DATABASE_URL`: your Supabase PostgreSQL connection URL
4. Generate a Railway public domain (`https://<service>.up.railway.app`, target port `8080`) and verify `/health` and `/healthz`.

### Option B: Render (alternative using `render.yaml`)
1. In the **Render Dashboard**, choose **New + -> Blueprint** and select `itforging-svg/puch`.
2. Paste your Supabase **Session Pooler** `DATABASE_URL` when prompted (`APP_ENV`, `WEB_CONCURRENCY`, `SECRET_KEY`, and `healthCheckPath: /health` are defined in `render.yaml`).

## 3. Deploy the Cloudflare Worker proxy

1. Ensure `vars.ORIGIN_URL` in `wrangler.jsonc` points to your Railway (or Render) HTTPS URL.
2. Deploy with Wrangler (or run `.\CloudflareDeploy.ps1`):
   ```powershell
   npx wrangler deploy
   ```
3. Verify `GET /health` and `GET /healthz` through your `workers.dev` URL (`https://attendance-dashboard-puch.<your-subdomain>.workers.dev/healthz`).

## 4. Create the first Admin user

Run `create_admin_user.py` once against the Supabase `DATABASE_URL` using the local helper script:

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
.\CloudflareInitializeDatabase.ps1
```

Then sign in at `/login` and manage additional `ADMIN`, `HR`, `MANAGEMENT`, and `DIRECTOR` accounts from `/admin`.
