[CmdletBinding()]
param(
    [ValidateSet('H02','H06_SINGLE','H06_THREE','H07','H08_DIAG','DEMO_COMBINED')]
    [string[]]$Mode = @('H02','H06_SINGLE','H06_THREE','H07','H08_DIAG','DEMO_COMBINED'),
    [Parameter(Mandatory)] [string]$Out,
    [string]$DemoCa,
    [ValidateRange(1,64)] [int]$Jobs = 4
)

$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path -LiteralPath "$PSScriptRoot/../..").Path
$python = (Get-Command python -ErrorAction Stop).Source
$cmake = (Get-Command cmake -ErrorAction Stop).Source
$idf = Join-Path $env:IDF_PATH 'tools/idf.py'
$version = & $python $idf --version
if ($LASTEXITCODE -ne 0 -or $version -notmatch 'ESP-IDF v5\.5\.5$') { throw "Expected ESP-IDF v5.5.5: $version" }
if (($Mode -contains 'H08_DIAG' -or $Mode -contains 'DEMO_COMBINED') -and -not $DemoCa) {
    throw 'Provide the public CA PEM with -DemoCa for network modes.'
}
if ($DemoCa) { $DemoCa = (Resolve-Path -LiteralPath $DemoCa).Path }

$sha = git -C $repo rev-parse --verify HEAD
if ($LASTEXITCODE -ne 0) { throw 'Cannot resolve the source commit.' }
if (git -C $repo status --porcelain -- hardware) { throw 'Commit hardware changes before taking a reproducible snapshot.' }

$root = New-Item -ItemType Directory -Path $Out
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
    }
    $build = Join-Path $dir 'build'
    $config = Join-Path $dir 'sdkconfig'
    $meta = Join-Path $dir 'artifacts.txt'
    $defs = @('-D', "SDKCONFIG=$config", '-D', 'IDF_TARGET=esp32s3', '-D', "ZHIYA_MODE=$entry")
    if ($entry -in 'H08_DIAG','DEMO_COMBINED') { $defs += @('-D', "ZHIYA_H08_DEMO_CA=$DemoCa") }
    @("commit=$sha", "idf=$version", "project=$project", "mode=$entry", "jobs=$Jobs",
      "configure=idf.py -B `"$build`" $($defs -join ' ') reconfigure",
      "build=cmake --build `"$build`" --parallel $Jobs") | Set-Content -LiteralPath $meta
    Push-Location -LiteralPath $project
    try {
        & $python $idf -B $build @defs reconfigure *> (Join-Path $dir 'configure.log')
        if ($LASTEXITCODE -ne 0) { throw "Configure failed for $entry. See $dir/configure.log" }
        & $cmake --build $build --parallel $Jobs *> (Join-Path $dir 'build.log')
        if ($LASTEXITCODE -ne 0) { throw "Build failed for $entry. See $dir/build.log" }

        $description = Get-Content -Raw -LiteralPath (Join-Path $build 'project_description.json') | ConvertFrom-Json
        $expected = @('board_4_3c', 'lvgl__lvgl')
        if ($entry -in 'H06_SINGLE','H06_THREE','DEMO_COMBINED') { $expected += 'reader_core' }
        if ($entry -in 'H07','DEMO_COMBINED') { $expected += 'board_audio','espressif__esp_codec_dev' }
        if ($entry -in 'H08_DIAG','DEMO_COMBINED') { $expected += 'device_api' }
        foreach ($component in 'board_4_3c','lvgl__lvgl','reader_core','board_audio','espressif__esp_codec_dev','device_api') {
            if (($expected -contains $component) -ne ($description.build_components -contains $component)) {
                throw "Unexpected component selection for $entry ($component)."
            }
        }
        "components=$($description.build_components -join ',')" | Add-Content -LiteralPath $meta
        $app = Join-Path $build "$projectName.bin"
        $partitionBin = Join-Path $build 'partition_table/partition-table.bin'
        $files = @($app, (Join-Path $build "$projectName.elf"), (Join-Path $build "$projectName.map"),
            (Join-Path $build 'flash_args'), (Join-Path $build 'bootloader/bootloader.bin'), $partitionBin, $config,
            (Join-Path $build 'dependencies.lock'))
        if ($entry -in 'H08_DIAG','DEMO_COMBINED') { $files += $DemoCa }
        if ($entry -in 'H06_SINGLE','H06_THREE','DEMO_COMBINED') {
            $files += (Join-Path $build 'reader_pack/h06_media.bin'), (Join-Path $build 'reader_pack/inputs.txt')
        }
        foreach ($file in $files) {
            $item = Get-Item -LiteralPath $file
            $hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $file).Hash.ToLowerInvariant()
            "sha256=$hash bytes=$($item.Length) file=$($item.FullName)" | Add-Content -LiteralPath $meta
        }
        $imageInfo = & $python -m esptool --chip esp32s3 image_info $app
        $imageInfo | Add-Content -LiteralPath $meta
        if ($LASTEXITCODE -ne 0 -or -not ($imageInfo -match 'Checksum: .*\(valid\)') -or
            -not ($imageInfo -match 'Validation Hash: .*\(valid\)')) {
            throw "Cannot verify the image for $entry."
        }
        $partitions = & $python "$env:IDF_PATH/components/partition_table/gen_esp32part.py" $partitionBin
        $partitions | Add-Content -LiteralPath $meta
        if ($LASTEXITCODE -ne 0 -or -not ($partitions -match '^factory,app,factory,0x10000,4M,$')) {
            throw "Unexpected factory partition for $entry."
        }
        Write-Output "$entry $( (Get-Item -LiteralPath $app).Length ) B | $meta"
    } finally {
        Pop-Location
    }
}
