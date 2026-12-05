param(
    [Parameter(Mandatory=$true)][string]$Origin,
    [Parameter(Mandatory=$true)][string]$Ca,
    [Parameter(Mandatory=$true)][string]$BuildDir
)
$ErrorActionPreference="Stop"
$caPath=(Resolve-Path -LiteralPath $Ca).Path
$root=(Resolve-Path (Join-Path $PSScriptRoot "../..")).Path
$build=[IO.Path]::GetFullPath($BuildDir)
$config="$build.sdkconfig"
if ((Test-Path -LiteralPath $build) -or (Test-Path -LiteralPath $config)) {
    throw "Use a new build directory and sdkconfig; do not overwrite the working H11/H14 builds."
}
if (-not (Get-Command idf.py -ErrorAction SilentlyContinue)) {
    throw "Use the ESP-IDF v5.5.5 PowerShell environment."
}
Push-Location (Join-Path $root "hardware/firmware")
try {
    & idf.py -B $build -D "SDKCONFIG=$config" -D "IDF_TARGET=esp32s3" -D "ZHIYA_MODE=DEMO_COMBINED" -D "ZHIYA_H13_ADULT_DEMO=ON" -D "ZHIYA_H13_DEMO_ORIGIN=$Origin" -D "ZHIYA_H08_DEMO_CA=$caPath" build
    if ($LASTEXITCODE -ne 0) { throw "H13 build failed; keep the previously validated firmware." }
    Write-Host "Build completed. Flash explicitly using your actual COM port and this build/sdkconfig."
} finally {
    Pop-Location
}
