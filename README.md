# Attendance Dashboard (`puch`)

Workforce attendance analytics, workbook ingestion, and administration portal built with **Flask**, **Dash**, **Plotly**, **SQLAlchemy**, and **PostgreSQL**.

## Architecture

- **Edge / Frontend Proxy (Cloudflare Worker Free)**: [`cloudflare-worker.mjs`](cloudflare-worker.mjs) + [`wrangler.jsonc`](wrangler.jsonc) — HTTPS reverse proxy forwarding traffic, cookies, and redirects to the backend container.
- **Application Server (Docker / Railway)**: [`Dockerfile`](Dockerfile) runs [`init_db.py`](init_db.py) followed by Gunicorn (`app:app`) serving the Flask portal, Dash UI, and REST endpoints. (An optional Render Blueprint is also provided in [`render.yaml`](render.yaml).)
- **Database (Supabase PostgreSQL)**: Managed Postgres connected via `DATABASE_URL` in [`config.py`](config.py).

## Key features

- **Employee master sync** ([`master_import.py`](master_import.py)): Auto-detects employee master `.xlsx` uploads and maintains `ACTIVE` / `INACTIVE` employee status.
- **Bulk attendance import** ([`workbook_import.py`](workbook_import.py)): Validates and imports daily/monthly attendance `.xlsx` workbooks in `1,000`-row batches using multi-row SQL inserts and PostgreSQL `execute_values` updates.
- **Interactive dashboard** (`/dashboard/`):
  - Single-day, full-month, and custom date-range views
  - KPI totals (`Total employees`, `Present`, `Absent`, `Leave`, `Actual IN`)
  - Day & Night shift breakdown (6:00 AM–5:59 PM day, 6:00 PM–5:59 AM night)
  - Grouped counts by Alpha Code, Employee Name, Department, or Plant
  - Individual employee attendance lookup and filtered Excel export ([`attendance_export.py`](attendance_export.py))
- **Role-based portals** ([`app.py`](app.py)): `ADMIN`, `HR`, `MANAGEMENT`, and `DIRECTOR` roles, with `/admin` account management and `/admin/data` record correction.

## Portal routes

| Path | Purpose |
| --- | --- |
| `/` | Portal landing page |
| `/login` | Sign-in page |
| `/portal` | User portal entry |
| `/dashboard/` | Interactive Dash analytics & `.xlsx` upload |
| `/admin` | Admin user management (`ADMIN` only) |
| `/admin/data` | Employee & attendance editor (`ADMIN` only) |
| `/db-check` | Authenticated database inspection |
| `/api/dashboard` | Authenticated JSON summary API |
| `/health` | Lightweight container health check |
| `/healthz` | Database-backed health check (`SELECT 1`) |

## Local development

1. Create a Python virtual environment and install dependencies:
   ```powershell
   python -m venv venv
   .\venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
2. Copy `.env.example` to `.env` and configure either `DATABASE_URL` or `DB_HOST`/`DB_PORT`/`DB_NAME`/`DB_USER`/`DB_PASSWORD`, plus a 32+ character `SECRET_KEY`.
3. Initialize tables and create the first administrator:
   ```powershell
   python init_db.py
   python create_admin_user.py
   ```
4. Start the local server:
   ```powershell
   python app.py
   ```

## Deployment

- **Cloudflare Worker + Railway / Render + Supabase**: see [`CLOUDFLARE_DEPLOY.md`](CLOUDFLARE_DEPLOY.md).
- **General Docker / corporate hosting**: see [`DEPLOYMENT.md`](DEPLOYMENT.md).
