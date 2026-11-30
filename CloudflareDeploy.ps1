$ErrorActionPreference = 'Stop'

function ConvertFrom-SecureStringText([Security.SecureString]$Value) {
    $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($Value)
    try {
        return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
    }
    finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer)
    }
}

$databaseUrlSecure = Read-Host 'Enter the Supabase direct PostgreSQL connection URL' -AsSecureString
if ($databaseUrlSecure.Length -eq 0) {
    $databaseUrlSecure.Dispose()
    throw 'A direct PostgreSQL connection URL is required.'
}

$databaseUrl = ConvertFrom-SecureStringText $databaseUrlSecure
if ($databaseUrl -notmatch '^postgres(ql)?://') {
    $databaseUrl = $null
    $databaseUrlSecure.Dispose()
    throw 'Use the direct Supabase PostgreSQL connection URL, not SUPABASE_URL or the publishable key.'
}

$randomBytes = [byte[]]::new(48)
$randomGenerator = [Security.Cryptography.RandomNumberGenerator]::Create()
try {
    $randomGenerator.GetBytes($randomBytes)
}
finally {
    $randomGenerator.Dispose()
}
$secretKey = [Convert]::ToBase64String($randomBytes).TrimEnd('=').Replace('+', '-').Replace('/', '_')
[Array]::Clear($randomBytes, 0, $randomBytes.Length)

$temporarySecretsFile = Join-Path ([IO.Path]::GetTempPath()) ('.attendance-worker-secrets-' + [guid]::NewGuid().ToString('N') + '.json')
try {
    $secrets = [ordered]@{
        DATABASE_URL = $databaseUrl
        SECRET_KEY = $secretKey
    }
    $json = $secrets | ConvertTo-Json -Compress
    $utf8WithoutBom = [System.Text.UTF8Encoding]::new($false)
    [IO.File]::WriteAllText($temporarySecretsFile, $json, $utf8WithoutBom)

    Write-Host 'Building and deploying the Attendance Dashboard container...'
    & npx wrangler deploy --secrets-file $temporarySecretsFile
    if ($LASTEXITCODE -ne 0) {
        throw "Wrangler deployment failed with exit code $LASTEXITCODE."
    }
}
finally {
    $databaseUrl = $null
    $secretKey = $null
    $json = $null
    $secrets = $null
    if ($databaseUrlSecure) {
        $databaseUrlSecure.Dispose()
    }
    if (Test-Path -LiteralPath $temporarySecretsFile) {
        Remove-Item -LiteralPath $temporarySecretsFile -Force -ErrorAction SilentlyContinue
    }
}
