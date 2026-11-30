$ErrorActionPreference = 'Stop'

$wranglerConfigPath = Join-Path $PSScriptRoot 'wrangler.jsonc'
if (-not (Test-Path -LiteralPath $wranglerConfigPath)) {
    throw "Missing Wrangler configuration: $wranglerConfigPath"
}

$config = Get-Content -LiteralPath $wranglerConfigPath -Raw | ConvertFrom-Json
$configuredOrigin = if ($config.vars -and $config.vars.ORIGIN_URL) { $config.vars.ORIGIN_URL.Trim() } else { '' }

if ([string]::IsNullOrWhiteSpace($configuredOrigin)) {
    $originInput = Read-Host 'Enter the backend container ORIGIN_URL (e.g. https://your-service.up.railway.app)'
    if ([string]::IsNullOrWhiteSpace($originInput)) {
        throw 'ORIGIN_URL is required when not already set in wrangler.jsonc.'
    }
    Write-Host 'Deploying Cloudflare Worker proxy with provided ORIGIN_URL...'
    & npx wrangler deploy --var "ORIGIN_URL:$($originInput.Trim())"
}
else {
    Write-Host "Deploying Cloudflare Worker proxy targeting $configuredOrigin..."
    & npx wrangler deploy
}

if ($LASTEXITCODE -ne 0) {
    throw "Wrangler deployment failed with exit code $LASTEXITCODE."
}
