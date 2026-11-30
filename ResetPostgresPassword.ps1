$ErrorActionPreference = 'Stop'

$serviceName = 'postgresql-x64-17'
$dataDirectory = 'C:\Program Files\PostgreSQL\17\data'
$hbaPath = Join-Path $dataDirectory 'pg_hba.conf'
$psqlPath = 'C:\Program Files\PostgreSQL\17\bin\psql.exe'
$envPath = Join-Path $PSScriptRoot '.env'
$securePassword = Read-Host 'Enter the new PostgreSQL password' -AsSecureString
if ($securePassword.Length -eq 0) { throw 'A PostgreSQL password is required.' }
$passwordPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($securePassword)
try {
    $password = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($passwordPointer)
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($passwordPointer)
}

if (-not (Test-Path -LiteralPath $hbaPath)) { throw "PostgreSQL authentication file not found: $hbaPath" }
if (-not (Test-Path -LiteralPath $psqlPath)) { throw "psql not found: $psqlPath" }
if (-not (Test-Path -LiteralPath $envPath)) { throw ".env not found: $envPath" }

$backupPath = Join-Path $env:TEMP ("pg_hba.conf.codex-backup-{0}" -f [guid]::NewGuid().ToString('N'))
$sqlPath = Join-Path $env:TEMP ("pg-password-reset-{0}.sql" -f [guid]::NewGuid().ToString('N'))
$originalHba = [IO.File]::ReadAllText($hbaPath)
[IO.File]::WriteAllText($backupPath, $originalHba, [Text.UTF8Encoding]::new($false))

try {
    $temporaryHba = "host postgres postgres 127.0.0.1/32 trust`r`nhost postgres postgres ::1/128 trust`r`n" + $originalHba
    [IO.File]::WriteAllText($hbaPath, $temporaryHba, [Text.UTF8Encoding]::new($false))
    Restart-Service -Name $serviceName -Force

    $escapedPassword = $password.Replace("'", "''")
    $sql = "ALTER ROLE postgres WITH PASSWORD '$escapedPassword';`r`n"
    [IO.File]::WriteAllText($sqlPath, $sql, [Text.UTF8Encoding]::new($false))
    & $psqlPath -h 127.0.0.1 -p 5432 -U postgres -d postgres -v ON_ERROR_STOP=1 -f $sqlPath
    if ($LASTEXITCODE -ne 0) { throw 'PostgreSQL rejected the password reset command.' }
}
finally {
    [IO.File]::Copy($backupPath, $hbaPath, $true)
    Restart-Service -Name $serviceName -Force
    Remove-Item -LiteralPath $backupPath -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $sqlPath -Force -ErrorAction SilentlyContinue
}

$envText = [IO.File]::ReadAllText($envPath)
if ($envText -match '(?m)^DB_PASSWORD\s*=') {
    $envText = [regex]::Replace($envText, '(?m)^DB_PASSWORD\s*=.*$', "DB_PASSWORD=$password")
} else {
    $envText = $envText.TrimEnd() + "`r`nDB_PASSWORD=$password`r`n"
}
[IO.File]::WriteAllText($envPath, $envText, [Text.UTF8Encoding]::new($false))

Write-Host 'Password reset succeeded. Original pg_hba.conf rules were restored.' -ForegroundColor Green
$password = $null
$escapedPassword = $null
