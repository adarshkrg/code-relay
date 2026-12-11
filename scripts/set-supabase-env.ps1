$ErrorActionPreference = "Stop"

$sec = Read-Host "Enter Supabase database password (input is hidden)" -AsSecureString
$bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)
try {
    $plain = [Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr)
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
}

if ([string]::IsNullOrWhiteSpace($plain)) {
    Write-Error "Password cannot be empty."
    exit 1
}

$encoded = [Uri]::EscapeDataString($plain)
$dsn = "postgresql://postgres.ktqffmxqbfrohdbkxizs:$encoded@aws-1-ap-southeast-1.pooler.supabase.com:5432/postgres?sslmode=require"

$envPath = Join-Path (Split-Path -Parent $PSScriptRoot) ".env"
$lines = @()
if (Test-Path $envPath) {
    $lines = Get-Content $envPath | Where-Object { $_ -notmatch '^BHARATOPS_DATABASE_URL=' }
}
$lines += "BHARATOPS_DATABASE_URL=$dsn"
Set-Content -Path $envPath -Value $lines -Encoding UTF8

Write-Host "Saved BHARATOPS_DATABASE_URL securely to gitignored .env (sslmode=require)."
