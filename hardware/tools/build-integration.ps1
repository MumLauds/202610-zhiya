[CmdletBinding()]
param(
    [ValidateSet('H02','H06_SINGLE','H06_THREE','H07','H08_DIAG','DEMO_COMBINED','DEMO_PRODUCT_UI','DEMO_H12_MEDIA','H11_PRE','H11_INT')]
    [string[]]$Mode = @('H02','H06_SINGLE','H06_THREE','H07','H08_DIAG','DEMO_COMBINED'),
    [Parameter(Mandatory)] [string]$Out,
    [string]$DemoCa,
    [string]$H11LabOrigin,
    [string]$SourceRepo = "$PSScriptRoot/../..",
    [ValidatePattern('^[a-fA-F0-9]{40}$')] [string]$ExpectedCommit,
    [string]$ManagedComponents,
    [ValidateRange(1,64)] [int]$Jobs = 4
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false

function Read-ToolVersion($Executable, $VersionArg, $Pattern, $Minimum) {
    $output = & $Executable $VersionArg
    if ($LASTEXITCODE -ne 0 -or ($output -join [Environment]::NewLine) -notmatch $Pattern -or
        [version]$Matches[1] -lt [version]$Minimum) {
        throw "Unsupported tool version for $Executable. Expected at least $Minimum."
    }
    return $Matches[1]
}

function Read-SourceFile($RelativePath) {
    $source = git -C $repo show "$($sha):$RelativePath" 2>$null
    if ($LASTEXITCODE -ne 0) { return '' }
    return $source -join [Environment]::NewLine
}

function Assert-H11Origin($Origin) {
    if ($Origin -notmatch '^https://(?<ip>(?:\d{1,3}\.){3}\d{1,3})(?::(?<port>\d{1,5}))?$') {
        throw 'H11_INT requires -H11LabOrigin with a private IPv4 HTTPS origin.'
    }
    $octets = $Matches.ip.Split('.') | ForEach-Object { [int]$_ }
    $private = $octets[0] -eq 10 -or
        ($octets[0] -eq 172 -and $octets[1] -ge 16 -and $octets[1] -le 31) -or
        ($octets[0] -eq 192 -and $octets[1] -eq 168)
    if (-not $private -or ($octets | Where-Object { $_ -gt 255 }) -or
        ($Matches.port -and ([int]$Matches.port -lt 1 -or [int]$Matches.port -gt 65535))) {
        throw 'H11_INT requires a valid RFC1918 IPv4 address and HTTPS port.'
    }
}

$repo = (Resolve-Path -LiteralPath $SourceRepo).Path
$outPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Out)
if ((Test-Path -LiteralPath $outPath) -or ($Mode | Group-Object | Where-Object Count -gt 1)) {
    throw 'Use a new output directory and select each build mode only once.'
}
if ($outPath.StartsWith($repo.TrimEnd('\','/') + [IO.Path]::DirectorySeparatorChar,
        [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Place the build output outside the source worktree.'
}
$sha = git -C $repo rev-parse --verify HEAD
if ($LASTEXITCODE -ne 0) { throw 'Cannot resolve the source commit.' }
if ($ExpectedCommit -and $sha -ne $ExpectedCommit) { throw "Source HEAD $sha does not match -ExpectedCommit." }
$status = git -C $repo status --porcelain --untracked-files=all
if ($LASTEXITCODE -ne 0 -or $status) { throw 'Use a clean Git worktree before taking a build snapshot.' }

$mainCmake = Read-SourceFile 'hardware/firmware/CMakeLists.txt'
$hasH11Int = $mainCmake -match '(?m)^option\(ZHIYA_H11_ONLINE\b' -and
    (Read-SourceFile 'hardware/firmware/main/CMakeLists.txt') -match '\bh11_online\.c\b' -and
    (Read-SourceFile 'hardware/firmware/main/h11_online.c')
if ($Mode -contains 'H11_INT') {
    if (-not $hasH11Int) { throw "H11_INT is unavailable at $sha. Use an approved source checkout that implements it." }
    Assert-H11Origin $H11LabOrigin
} elseif ($H11LabOrigin) {
    throw '-H11LabOrigin is only used by H11_INT.'
}
if ($Mode -contains 'H11_PRE' -and
    (Read-SourceFile 'hardware/firmware/diagnostics/h11/CMakeLists.txt') -notmatch 'project\(zhiya_h11_pre\)') {
    throw "H11_PRE is unavailable at $sha."
}
if (-not $env:IDF_PATH -or -not (Test-Path -LiteralPath "$env:IDF_PATH/tools/idf.py" -PathType Leaf)) {
    throw 'Activate the ESP-IDF v5.5.5 environment before building.'
}
$python = (Get-Command python -CommandType Application).Source | Select-Object -First 1
$cmake = (Get-Command cmake -CommandType Application).Source | Select-Object -First 1
$ninja = (Get-Command ninja -CommandType Application).Source | Select-Object -First 1
$xtensa = (Get-Command xtensa-esp32s3-elf-gcc -CommandType Application).Source | Select-Object -First 1
$pythonVersion = Read-ToolVersion $python '--version' '^Python (\d+\.\d+\.\d+)' '3.10'
$cmakeVersion = Read-ToolVersion $cmake '--version' '^cmake version (\d+\.\d+\.\d+)' '3.22'
$ninjaVersion = Read-ToolVersion $ninja '--version' '^(\d+\.\d+(?:\.\d+)?)$' '1.10'
$gccVersion = Read-ToolVersion $xtensa '-dumpfullversion' '^(\d+\.\d+\.\d+)$' '14.2.0'
if ($gccVersion -ne '14.2.0') { throw "Expected Xtensa GCC 14.2.0, got $gccVersion." }
$idf = Join-Path $env:IDF_PATH 'tools/idf.py'
$version = & $python $idf --version
if ($LASTEXITCODE -ne 0 -or ($version -join [Environment]::NewLine) -notmatch '(?m)^ESP-IDF v5\.5\.5\s*$') {
    throw 'Expected ESP-IDF v5.5.5 with its Python environment active.'
}
$version = 'ESP-IDF v5.5.5'
$packager = Join-Path $PSScriptRoot 'firmware-package.py'
$networkModes = @('H08_DIAG','DEMO_COMBINED','DEMO_PRODUCT_UI','DEMO_H12_MEDIA','H11_INT')
$audioModes = @('H07','DEMO_COMBINED','DEMO_PRODUCT_UI','DEMO_H12_MEDIA','H11_INT')
$readerModes = @('H06_SINGLE','H06_THREE','DEMO_COMBINED','DEMO_PRODUCT_UI','DEMO_H12_MEDIA','H11_INT')
if ($Mode | Where-Object { $_ -in $networkModes }) {
    if (-not $DemoCa) { throw 'Provide the public CA PEM with -DemoCa for network modes.' }
    $DemoCa = (Resolve-Path -LiteralPath $DemoCa).Path
    $null = & $python -B $packager check-ca $DemoCa
    if ($LASTEXITCODE -ne 0) { throw 'The supplied public test CA is invalid.' }
}
if ($ManagedComponents) {
    $ManagedComponents = (Resolve-Path -LiteralPath $ManagedComponents).Path
    if (-not (Test-Path -LiteralPath "$ManagedComponents/lvgl__lvgl/lv_version.h" -PathType Leaf)) {
        throw 'Managed component seed must contain lvgl__lvgl.'
    }
    if (($Mode | Where-Object { $_ -in $audioModes }) -and
        -not (Test-Path -LiteralPath "$ManagedComponents/espressif__esp_codec_dev/idf_component.yml" -PathType Leaf)) {
        throw 'Managed component seed must contain espressif__esp_codec_dev for audio modes.'
    }
}

$root = New-Item -ItemType Directory -Path $outPath
$archive = Join-Path $root.FullName 'hardware.zip'
git -C $repo archive --format=zip --output=$archive $sha hardware
if ($LASTEXITCODE -ne 0) { throw 'Cannot archive firmware inputs.' }

foreach ($entry in $Mode) {
    $dir = Join-Path $root.FullName $entry
    $src = Join-Path $dir 'src'
    Expand-Archive -LiteralPath $archive -DestinationPath $src
    $project = Join-Path $src 'hardware/firmware'
    $projectName = 'zhiya_hardware'
    if ($entry -eq 'H08_DIAG') {
        $project = Join-Path $project 'diagnostics/h08'
        $projectName = 'zhiya_h08'
    } elseif ($entry -eq 'H11_PRE') {
        $project = Join-Path $project 'diagnostics/h11'
        $projectName = 'zhiya_h11_pre'
    }
    if ($ManagedComponents -and $entry -ne 'H11_PRE') {
        $managed = New-Item -ItemType Directory -Path (Join-Path $project 'managed_components')
        Copy-Item -LiteralPath "$ManagedComponents/lvgl__lvgl" -Destination $managed.FullName -Recurse
        if ($entry -in $audioModes) {
            Copy-Item -LiteralPath "$ManagedComponents/espressif__esp_codec_dev" -Destination $managed.FullName -Recurse
        }
    }

    $build = Join-Path $dir 'build'
    $config = Join-Path $dir 'sdkconfig'
    $meta = Join-Path $dir 'artifacts.txt'
    $h12 = $entry -eq 'DEMO_H12_MEDIA'
    $h11 = $entry -eq 'H11_INT'
    $product = $entry -in 'DEMO_PRODUCT_UI','DEMO_H12_MEDIA','H11_INT'
    $cmakeMode = if ($product) { 'DEMO_COMBINED' } else { $entry }
    $defs = @('-D', "SDKCONFIG=$config", '-D', 'IDF_TARGET=esp32s3')
    if ($entry -ne 'H11_PRE') { $defs += @('-D', "ZHIYA_MODE=$cmakeMode") }
    if ($product) { $defs += @('-D', 'ZHIYA_PRODUCT_UI=ON') }
    if ($h12) { $defs += @('-D', 'ZHIYA_H12_MOCK_MEDIA=ON') }
    if ($h11) { $defs += @('-D', 'ZHIYA_H11_ONLINE=ON', '-D', "ZHIYA_H11_LAB_ORIGIN=$H11LabOrigin") }
    $modeCa = $null
    if ($entry -in $networkModes) {
        $modeCa = Join-Path $dir 'public-test-ca.pem'
        Copy-Item -LiteralPath $DemoCa -Destination $modeCa
        $null = & $python -B $packager check-ca $modeCa
        if ($LASTEXITCODE -ne 0) { throw "Invalid public CA snapshot for $entry." }
        $defs += @('-D', "ZHIYA_H08_DEMO_CA=$modeCa")
    }
    @("commit=$sha", 'source_status=clean', "idf=$version", "project=$project", "mode=$entry", "jobs=$Jobs",
      "python=$pythonVersion", "cmake=$cmakeVersion", "ninja=$ninjaVersion", "xtensa_gcc=$gccVersion",
      "configure=idf.py -B '$build' $($defs -join ' ') reconfigure",
      "build=cmake --build '$build' --parallel $Jobs") | Set-Content -LiteralPath $meta
    Push-Location -LiteralPath $project
    try {
        & $python $idf -B $build @defs reconfigure *> (Join-Path $dir 'configure.log')
        if ($LASTEXITCODE -ne 0) { throw "Configure failed for $entry. See $dir/configure.log" }
        & $cmake --build $build --parallel $Jobs *> (Join-Path $dir 'build.log')
        if ($LASTEXITCODE -ne 0) { throw "Build failed for $entry. See $dir/build.log" }

        $cache = Get-Content -LiteralPath (Join-Path $build 'CMakeCache.txt')
        $effectiveConfig = Get-Content -LiteralPath $config
        $requiredConfig = @('CONFIG_IDF_TARGET="esp32s3"', 'CONFIG_PARTITION_TABLE_CUSTOM=y',
                            'CONFIG_ESPTOOLPY_FLASHSIZE_16MB=y')
        if ($entry -ne 'H11_PRE') { $requiredConfig += 'CONFIG_SPIRAM=y','CONFIG_SPIRAM_MODE_OCT=y' }
        if ($entry -in $networkModes) {
            $requiredConfig += 'CONFIG_ESP_SYSTEM_EVENT_TASK_STACK_SIZE=4096',
                'CONFIG_MBEDTLS_EXTERNAL_MEM_ALLOC=y','CONFIG_MBEDTLS_HAVE_TIME=y',
                'CONFIG_MBEDTLS_HAVE_TIME_DATE=y','CONFIG_MBEDTLS_CERTIFICATE_BUNDLE=y'
        }
        if ($product) { $requiredConfig += 'CONFIG_FREERTOS_CHECK_STACKOVERFLOW_CANARY=y' }
        foreach ($line in $requiredConfig) {
            if ($line -notin $effectiveConfig) { throw "Missing effective config for $entry ($line)." }
        }
        if (($entry -eq 'H07') -ne ($effectiveConfig -contains 'CONFIG_ZHIYA_H07_AUDIO_DIAGNOSTIC=y')) {
            throw "Unexpected audio diagnostic selection for $entry."
        }
        $requiredConfig | Add-Content -LiteralPath $meta
        if ($entry -notin 'H08_DIAG','H11_PRE') {
            $expectedProduct = if ($product) { 'ON' } else { 'OFF' }
            $expectedH12 = if ($h12) { 'ON' } else { 'OFF' }
            $expectedCache = @("ZHIYA_CONFIGURED_MODE:INTERNAL=$cmakeMode",
                "ZHIYA_CONFIGURED_PRODUCT_UI:INTERNAL=$expectedProduct",
                "ZHIYA_CONFIGURED_H12_MOCK_MEDIA:INTERNAL=$expectedH12")
            if ($hasH11Int) {
                $expectedCache += if ($h11) { "ZHIYA_CONFIGURED_H11_ONLINE:INTERNAL=ON;$H11LabOrigin" }
                                  else { 'ZHIYA_CONFIGURED_H11_ONLINE:INTERNAL=OFF;' }
            }
            foreach ($line in $expectedCache) {
                if ($line -notin $cache) { throw "Unexpected CMake mode settings for $entry ($line)." }
            }
            $expectedCache | Add-Content -LiteralPath $meta
        }

        $description = Get-Content -Raw -LiteralPath (Join-Path $build 'project_description.json') | ConvertFrom-Json
        $expected = @()
        if ($entry -ne 'H11_PRE') { $expected += 'board_4_3c','lvgl__lvgl' }
        if ($entry -in $readerModes) { $expected += 'reader_core' }
        if ($entry -in $audioModes) { $expected += 'board_audio','espressif__esp_codec_dev' }
        if ($entry -in $networkModes -or $entry -eq 'H11_PRE') { $expected += 'device_api' }
        if ($h12) { $expected += 'media_player' }
        if ($h11 -or $entry -eq 'H11_PRE') { $expected += 'device_session' }
        foreach ($component in 'board_4_3c','lvgl__lvgl','reader_core','board_audio','espressif__esp_codec_dev',
                               'device_api','media_player','device_session','voice_session') {
            if (($expected -contains $component) -ne ($description.build_components -contains $component)) {
                throw "Unexpected component selection for $entry ($component)."
            }
        }
        "components=$($description.build_components -join ',')" | Add-Content -LiteralPath $meta
        $app = Join-Path $build "$projectName.bin"
        $partitionBin = Join-Path $build 'partition_table/partition-table.bin'
        $bootloader = Join-Path $build 'bootloader/bootloader.bin'
        if ((Get-Item -LiteralPath $app).Length -gt 4MB) {
            throw "Application does not fit the 4 MiB factory partition ($entry)."
        }
        foreach ($image in $app, $bootloader) {
            $imageInfo = & $python -m esptool --chip esp32s3 image_info $image
            $imageExit = $LASTEXITCODE
            $imageInfo | Add-Content -LiteralPath $meta
            if ($imageExit -ne 0 -or -not ($imageInfo -match 'Checksum: .*\(valid\)') -or
                -not ($imageInfo -match 'Validation Hash: .*\(valid\)')) {
                throw "Cannot verify $image."
            }
        }
        $partitions = & $python "$env:IDF_PATH/components/partition_table/gen_esp32part.py" $partitionBin
        $partitionExit = $LASTEXITCODE
        $partitions | Add-Content -LiteralPath $meta
        if ($partitionExit -ne 0 -or -not ($partitions -match '^factory,app,factory,0x10000,4M,$')) {
            throw "Unexpected factory partition for $entry."
        }

        $files = @($app, (Join-Path $build "$projectName.elf"), (Join-Path $build "$projectName.map"),
            (Join-Path $build 'flash_args'), $bootloader, $partitionBin, $config)
        $lock = Join-Path $build 'dependencies.lock'
        if (Test-Path -LiteralPath $lock -PathType Leaf) { $files += $lock }
        if ($modeCa) { $files += $modeCa }
        if ($entry -in $readerModes) {
            $files += (Join-Path $build 'reader_pack/h06_media.bin'), (Join-Path $build 'reader_pack/inputs.txt')
        }
        if ($h12) {
            $files += (Join-Path $build 'h12_https_pack/h12_https_assets.h'),
                      (Join-Path $build 'h12_https_pack/h12_https_inputs.txt')
        }
        foreach ($file in $files) {
            $item = Get-Item -LiteralPath $file
            $hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $file).Hash.ToLowerInvariant()
            "sha256=$hash bytes=$($item.Length) file=$($item.FullName)" | Add-Content -LiteralPath $meta
        }
        $record = @('record-build', '--build', $build, '--commit', $sha, '--mode', $entry, '--idf', $version)
        if ($modeCa) { $record += @('--ca', $modeCa) }
        & $python -B $packager @record *> (Join-Path $dir 'package-check.log')
        if ($LASTEXITCODE -ne 0) { throw "Delivery checks failed for $entry. See $dir/package-check.log" }
        'status=PASS' | Add-Content -LiteralPath $meta
        Write-Output "$entry $((Get-Item -LiteralPath $app).Length) B | $meta"
    } catch {
        'status=FAIL' | Add-Content -LiteralPath $meta
        throw
    } finally {
        Pop-Location
    }
}
