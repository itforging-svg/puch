# Company cloud deployment

The app is packaged as a Linux container so company IT can run it on Azure, AWS, Google Cloud, Kubernetes, or an internal Docker server. Keep the attendance portal behind HTTPS and use the company's private network, VPN, or identity gateway where available.

## Required environment variables

- `APP_ENV=production`
- `SECRET_KEY`: at least 32 random characters, stored in the platform's secret manager
- `DATABASE_URL`: PostgreSQL connection URL for the managed/private database

The app uses the Render-independent `DATABASE_URL` path and the included `psycopg2` driver. Do not put production secrets, employee workbooks, or database dumps in the source repository or container image.

## Data and account setup

The container runs `init_db.py` before Gunicorn and creates/upgrades the application's tables. It does not copy data from the current desktop PostgreSQL database. Before company users rely on the hosted portal, IT must take a protected PostgreSQL backup, restore the existing employee and attendance data into the hosted database, and verify totals.

After the first deployment, run `python create_admin_user.py` from an authenticated administrative shell on the company host. This creates the first administrator interactively. The admin portal then creates HR, management, and director accounts.

## Portal paths

- `/` — public portal entry page
- `/login` — sign-in
- `/portal` — employee attendance user portal
- `/admin` — administrator account management
- `/admin/data` — administrator-only employee and attendance corrections
- `/healthz` — database-backed health check for the company load balancer

The app does not provide anonymous registration or public attendance data. HR/Admin can upload workbooks; Management/Director users can view reports; only Admin can edit records and manage accounts.
