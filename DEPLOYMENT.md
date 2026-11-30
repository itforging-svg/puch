# Company cloud deployment

The app is packaged as a Linux container (`Dockerfile`) so company IT can run it on Railway, Render, Azure, AWS, Google Cloud, Kubernetes, or an internal Docker server. Keep the attendance portal behind HTTPS and use the company's private network, VPN, or identity gateway where available.

For the Cloudflare Free Worker proxy + Railway/Render + Supabase setup, see [`CLOUDFLARE_DEPLOY.md`](CLOUDFLARE_DEPLOY.md).

## Required environment variables

- `APP_ENV=production`
- `SECRET_KEY`: at least 32 random characters, stored in the platform's secret manager
- `DATABASE_URL`: PostgreSQL connection URL for the managed/private database
- `WEB_CONCURRENCY` *(optional, default `1`)*: Gunicorn worker process count

The app uses the platform-independent `DATABASE_URL` path with `psycopg2-binary` and `ProxyFix` so it works cleanly behind reverse proxies (Cloudflare, Railway, Render, Nginx). Do not put production secrets, employee workbooks, or database dumps in the source repository or container image.

## Data and account setup

The container runs `init_db.py` before Gunicorn and creates/upgrades any missing application tables and columns without taking unnecessary `ALTER TABLE` locks once columns exist. It does not copy data from an existing desktop PostgreSQL database. Before company users rely on the hosted portal, IT must take a protected PostgreSQL backup, restore or re-import the employee master and attendance workbooks into the hosted database, and verify totals.

After the first deployment, run `python create_admin_user.py` against the hosted `DATABASE_URL` (for example via [`CloudflareInitializeDatabase.ps1`](CloudflareInitializeDatabase.ps1) or an authenticated administrative shell) to create the first administrator interactively. The `/admin` portal then creates HR, management, and director accounts.

## Portal paths

- `/` — public portal entry page
- `/login` — sign-in
- `/portal` — employee attendance user portal
- `/dashboard/` — interactive attendance dashboard and `.xlsx` uploads
- `/admin` — administrator account management
- `/admin/data` — administrator-only employee and attendance corrections
- `/health` — lightweight container health check
- `/healthz` — database-backed health check for load balancers

The app does not provide anonymous registration or public attendance data. HR/Admin can upload workbooks; Management/Director users can view reports; only Admin can edit records and manage accounts.
