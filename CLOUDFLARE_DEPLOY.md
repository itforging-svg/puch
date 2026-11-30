# Cloudflare deployment

This project is deployed as a Cloudflare Container Worker. The existing Flask/Dash server runs in the project Docker image; a small Worker forwards web traffic to it. A Python Worker bundle is not used because the dashboard's Python packages exceed the Worker bundle size limit.

## Requirements

- Wrangler authenticated to the Cloudflare account (`npx wrangler whoami`).
- Docker Desktop running with Linux containers enabled.
- A PostgreSQL connection URL for the Supabase database. Use the direct database connection URL from Supabase, not the project API URL or publishable key.
- A Flask session secret with at least 32 characters.

## First deployment

The first deploy must provide both required secrets because the Worker does not exist yet. Run the deployment helper from PowerShell:

```powershell
.\CloudflareDeploy.ps1
```

When prompted, enter the Supabase **direct PostgreSQL connection URL**. The prompt is hidden. The script generates a strong Flask session secret, writes both values to a temporary access-restricted file for Wrangler, then deletes that file after deployment. It does not print or save the secret values in the project.

## Deploy

```powershell
docker info
```

`CloudflareDeploy.ps1` builds the Docker image and deploys the Worker. The Worker URL is printed when the deploy finishes. The first container may take a few minutes to become ready. For later code updates, run `npx wrangler deploy`; Cloudflare retains the existing Worker secrets.

The app initializes its database schema when its container starts. For a new database, create the first admin account using the project's secure admin setup process before sharing the link with HR.
