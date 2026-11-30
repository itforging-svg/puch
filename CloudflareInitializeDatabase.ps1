$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot 'venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    throw "Python virtual environment not found: $python"
}

$secureConnectionString = Read-Host 'Paste the Supabase direct PostgreSQL URL' -AsSecureString
if ($secureConnectionString.Length -eq 0) {
    throw 'A Supabase PostgreSQL connection URL is required.'
}
$connectionPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureConnectionString)
try {
    $env:DATABASE_URL = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($connectionPointer)
    & $python (Join-Path $PSScriptRoot 'init_db.py')
    if ($LASTEXITCODE -ne 0) { throw 'Database initialization failed.' }

    & $python (Join-Path $PSScriptRoot 'create_admin_user.py')
    if ($LASTEXITCODE -ne 0) { throw 'Admin account creation failed.' }
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($connectionPointer)
    Remove-Item Env:DATABASE_URL -ErrorAction SilentlyContinue
}
