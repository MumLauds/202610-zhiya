param(
    [ValidateSet('faults','normal','privacy','touch')][string]$Scenario = 'faults',
    [string]$Workspace = 'D:\zhiya-hardware-workspace',
    [string]$FirmwareRepo = '',
    [string]$BackendRepo = '',
    [string]$BackendPython = '',
    [string]$LabCaDir = '',
    [string]$Lan = '',
    [int]$Port = 8443,
    [string]$SerialPort = ''
)
$ErrorActionPreference = 'Stop'
if (-not $FirmwareRepo) { $FirmwareRepo = Join-Path $Workspace 'worktrees\zhiya-h11-int' }
if (-not $BackendRepo) { $BackendRepo = Join-Path $Workspace 'worktrees\zhiya-h11-backend-main' }
if (-not $BackendPython) { $BackendPython = Join-Path $Workspace 'temp\h11-int-run-20aa\venv\Scripts\python.exe' }
if (-not $LabCaDir) { $LabCaDir = Join-Path $Workspace 'temp\h11-h12-20261202\lab-ca' }
$entry = Join-Path $FirmwareRepo 'hardware\tests\integration\h11_guided.py'
$loop = Join-Path $FirmwareRepo 'hardware\tests\integration\h11_loopback.py'
foreach ($p in @($entry,$loop,$BackendRepo,$BackendPython,$LabCaDir)) {
    if (-not (Test-Path -LiteralPath $p)) { throw "Required path missing: $p" }
}
if (-not $Lan) {
    Get-NetIPAddress -AddressFamily IPv4 | Format-Table IPAddress,InterfaceAlias
    $Lan = Read-Host 'Enter the PC IPv4 matching the firmware HTTPS origin'
}
if (-not (Get-NetIPAddress -AddressFamily IPv4 -IPAddress $Lan -ErrorAction SilentlyContinue)) { throw 'IPv4 is not assigned to this PC' }
$reportDir = Join-Path $Workspace 'logs\h11-guided'
New-Item -ItemType Directory -Force -Path $reportDir | Out-Null
$report = Join-Path $reportDir ((Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [guid]::NewGuid().ToString('N').Substring(0,8) + '.json')
$serialArgs = @()
if ($SerialPort) {
    & $BackendPython -c 'import serial'
    if ($LASTEXITCODE -ne 0) { throw 'Install pyserial in BackendPython before auto pairing (python -m pip install pyserial)' }
    $serialArgs = @('--serial-port', $SerialPort)
}
& $BackendPython -B $entry --backend $BackendRepo --lab-ca-dir $LabCaDir --lan $Lan --port $Port --scenario $Scenario --report $report @serialArgs
$rc = $LASTEXITCODE
Write-Host "Report: $report"
exit $rc
