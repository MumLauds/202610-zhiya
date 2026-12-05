param(
    [Parameter(Mandatory=$true)][string]$Bind,
    [Parameter(Mandatory=$true)][string]$Cert,
    [Parameter(Mandatory=$true)][string]$Key,
    [ValidateRange(1,65535)][int]$Port=8443,
    [string]$Python="python"
)
$ErrorActionPreference="Stop"
$certPath=(Resolve-Path -LiteralPath $Cert).Path
$keyPath=(Resolve-Path -LiteralPath $Key).Path
$root=(Resolve-Path (Join-Path $PSScriptRoot "../..")).Path
$required=@("ZHIYA_DEMO_SPEECH_KEY","ZHIYA_DEMO_AGENT_KEY","ZHIYA_DEMO_AGENT_URL")
foreach($name in $required) {
    if ([string]::IsNullOrWhiteSpace([Environment]::GetEnvironmentVariable($name,"Process"))) {
        throw "Missing $name. Set dedicated test configuration in this terminal via your approved secret mechanism."
    }
}
Write-Host "Adult isolated demo only; 24-hour session, at most fifty attempts. No production DB or device bearer. The server asks for explicit consent."
Push-Location (Join-Path $root "backend")
try {
    & $Python -m app.services.h13_adult_https --bind $Bind --port $Port --cert $certPath --key $keyPath --adult-consent
    if ($LASTEXITCODE -ne 0) { throw "H13 demo server exited with code $LASTEXITCODE" }
} finally {
    Pop-Location
}
