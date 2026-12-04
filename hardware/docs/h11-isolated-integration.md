# H11 在线阅读、H12 授权图片和开发板验收

本轮以硬件集成 `5c569088ca0d2d447a87b86e06a794e23df73635` 为基线，包含 #136、#144 和 #145。后端在独立 main 工作树 `7e838fa9d0ae9b3594ba55eaf606a6a9d26051c5` 运行，使用已合并的 #141 H10-A 和合成夹具。[H09 最终审批](https://github.com/MumLauds/202610-zhiya/pull/100#issuecomment-7311457518) 确认 A 阶段及能力隔离。硬件 ASK、ASR、TTS 维持 `UNAVAILABLE`。

## 固件和调度

- H11 产品触摸录音与串口共用 AUDIO 资源门。NETWORK 占用即拒绝初始化，下一次录音需再次点击。初始化失败解除占用。音频 owner 等 worker 退出后才释放资源门。
- 协调任务与 H08 owner 分开。界面进出代次关联操作、取消和发布。清除时同步擦除发布的私有视图，LVGL 读取另按单调时间和连接状态判断。翻页 POST 的绝对期限同时受请求预算和当前授权截止约束。硬截止仍从最近有效 Assignment 的**发起时刻**起算，最多 8 秒。
- 仅通过相同固定私网 HTTPS origin，使用 Bearer 读取 Assignment 当前 `imageRef`。HTTP 层校验路径、TLS、缓存与 nosniff 响应头、MIME 和固定 Content-Length。媒体任务在下一轮 Assignment 或可见截止前 100 ms 结束，仍受 3000 ms 页图总期限约束。媒体失败或合法空引用保持占位。401 使当前授权失效。
- H12 复用 JPEG 校验、解码和单槽像素租约。H11 将合法快照的配对代次、会话、书和版本、页、revision 及媒体引用投影为本地访页令牌。换页、退出、断网和截止撤销旧令牌。LVGL 先分离图像并清除缓存条目，再释放租约。回收时擦除网络 JPEG、工作区和退役像素。H11 采用现有实测的 64 KiB 压缩防护和 400×300 RGB565 像素上界。256 KiB 合同候选值待实板及签批。
- 后续 H13 可复用 H11 当前授权投影、清除通知和单 owner 仲裁。H13 实际录放、音频上传、付费收据和 B 阶段 HTTP 仍由获批适配负责。

## 回环和合同探针

工作树分别位于 `D:\zhiya-hardware-workspace\worktrees\zhiya-h11-int` 和 `D:\zhiya-hardware-workspace\worktrees\zhiya-h11-backend-main`。默认 HTTPS 只监听回环。测试用临时 SQLite、独立测试 CA、合成家长与设备和绘本。领取、Assignment 和两张授权 JPEG 的实际响应通过固件 C 解码。验证双向翻页、201/200/409、旧媒体 404、合法空引用、撤销后 Assignment 和媒体均返回 401、系统根证书拒绝测试 CA。真实供应商调用为 0。

```powershell
$root = 'D:\zhiya-hardware-workspace'
$fw = Join-Path $root 'worktrees\zhiya-h11-int'
$backend = Join-Path $root 'worktrees\zhiya-h11-backend-main'
$stage = Join-Path $root 'temp\h11-h12-20261202'
$backendPython = Join-Path $root 'temp\h11-int-run-20aa\venv\Scripts\python.exe'
$gcc = 'D:\programmming\Dev-Cpp\MinGW64\bin\gcc.exe'
$lvgl = 'D:\h11-int-fw-candidate\src\hardware\firmware\managed_components\lvgl__lvgl'
$env:IDF_PATH = 'D:\zhiya-h01-idf-proxy'
$env:Path = 'D:\programmming\anaconda\Library\bin;' + $env:Path
New-Item -ItemType Directory -Force $stage | Out-Null
Set-Location $fw
$wire = Join-Path $stage 'h11_wire_jpeg.dll'
python -B hardware/tests/session/test_session.py --cc $gcc --idf $env:IDF_PATH --lvgl $lvgl --wire-library $wire
& $backendPython -B hardware/tests/integration/h11_loopback.py --backend $backend --wire-library $wire
```

空正文兼容在独立 main 复现。当前页空正文会导致签发 422、已签发后领取 404 且配对撤销、已领取后的 Assignment 422。后继空正文使 Assignment 隐藏后继，同时直接写该后继返回 422，进度和 revision 保持原值。后端最小修复建议是让 `projectable_text` 接受零字节合法 UTF-8，保留 NUL 禁止与 768 B 上限，并为上述四个入口加正反边界。固件继续按已批准 DTO 和失败关闭规则处理。详见 [H11-PRE 审查记录](h11-reading-sync-predevelopment.md)。

## 首次实板准备

这组命令使用上节已经定义的工作树变量。烧录和 LAN 监听由负责人显式执行。

```powershell
Get-NetIPAddress -AddressFamily IPv4 | Format-Table IPAddress, InterfaceAlias
$ip = Read-Host '输入与 ESP32-S3 同私网的本机 IPv4'
if (-not (Get-NetIPAddress -AddressFamily IPv4 -IPAddress $ip -ErrorAction SilentlyContinue)) {
    throw '该 IPv4 当前不在本机网卡上'
}
$origin = "https://${ip}:8443"
$caDir = Join-Path $stage 'lab-ca'
New-Item -ItemType Directory -Force $caDir | Out-Null
$owner = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
& icacls.exe $caDir /inheritance:r /grant:r "${owner}:(OI)(CI)F"
if ($LASTEXITCODE) { throw '测试 CA 目录权限设置失败' }
Set-Location $fw
& $backendPython -B hardware/tests/integration/h11_loopback.py --backend $backend --lab-ca-dir $caDir --prepare-ca
if ($LASTEXITCODE) { throw '测试 CA 准备失败' }
$ca = Join-Path $caDir 'ca.pem'
openssl x509 -in $ca -noout -dates -fingerprint -sha256
```

CA 仅用于隔离联调，根有效期 14 天。每次启动服务使用同一根签发有当前 IPv4 SAN 的两天叶证书。根密钥只在受控目录，叶密钥及临时数据库随服务清理。重启或夹具近期认证失效时复用现有 CA 与 origin。根剩余不足两天时准备新受控目录并重建固件。LAN 地址变更也需要重新构建固定 origin。

在构建终端保留前面定义的变量。首次构建或变更 origin/CA 时使用独立 build 和 sdkconfig。

```powershell
$tools = Join-Path $root 'tools\zhiya-h01-build-tools\tools'
$env:IDF_TOOLS_PATH = 'D:\zhiya-h01-idf-tools'
$env:IDF_PYTHON_ENV_PATH = Join-Path $env:IDF_TOOLS_PATH 'python_env\idf5.5_py3.13_env'
$env:ESP_ROM_ELF_DIR = Join-Path $tools 'esp-rom-elfs\20241011'
$env:PYTHONUTF8 = '1'
$toolPaths = @(
    (Join-Path $tools 'xtensa-esp-elf\esp-14.2.0_20260121\xtensa-esp-elf\bin'),
    (Join-Path $tools 'cmake\verified\cmake-3.30.2-windows-x86_64\bin'),
    (Join-Path $tools 'ninja\1.12.1'),
    (Join-Path $env:IDF_PYTHON_ENV_PATH 'Scripts')
)
$env:Path = ($toolPaths -join ';') + ';' + $env:Path
$idfPython = Join-Path $env:IDF_PYTHON_ENV_PATH 'Scripts\python.exe'
$idf = Join-Path $env:IDF_PATH 'tools\idf.py'
$firmware = Join-Path $fw 'hardware\firmware'
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$build = Join-Path $stage "board-$stamp"
$sdkconfig = Join-Path $stage "sdkconfig-board-$stamp"
Set-Location $firmware
& $idfPython $idf -B $build -D "SDKCONFIG=$sdkconfig" -D IDF_TARGET=esp32s3 -D ZHIYA_MODE=DEMO_COMBINED -D ZHIYA_PRODUCT_UI=ON -D ZHIYA_H11_ONLINE=ON -D "ZHIYA_H11_LAB_ORIGIN=$origin" -D "ZHIYA_H08_DEMO_CA=$ca" build
if ($LASTEXITCODE) { throw '在线固件构建失败' }
Get-Content (Join-Path $build 'flash_args')
Get-CimInstance Win32_SerialPort | Format-Table DeviceID, Name
[System.IO.Ports.SerialPort]::GetPortNames()
$port = Read-Host '输入当前开发板串口，例如 COM5'
if ($port -notin [System.IO.Ports.SerialPort]::GetPortNames()) { throw '串口未枚举' }
& $idfPython $idf -B $build -p $port flash
if ($LASTEXITCODE) { throw '烧录失败' }
& $idfPython $idf -B $build -p $port monitor
```

本轮预构建产物可在固定 origin 与 CA 指纹相符时直接使用。将上段的 `$build` 指向 `D:\zhiya-hardware-workspace\temp\h11-h12-20261202\build-online`，从串口枚举开始执行。

## 隔离台和轻量实板验收

在第二个私有交互 PowerShell 终端运行。只在准备进行实板测试时启动 LAN。若夹具家长的五分钟近期认证已过，退出并重启同一命令，保持原 CA 和 origin。服务重启会重建合成库，旧凭证经 Assignment 返回 401 后，在板上点“重试”获取新的公开配对串。

```powershell
$root = 'D:\zhiya-hardware-workspace'
$fw = Join-Path $root 'worktrees\zhiya-h11-int'
$backend = Join-Path $root 'worktrees\zhiya-h11-backend-main'
$backendPython = Join-Path $root 'temp\h11-int-run-20aa\venv\Scripts\python.exe'
$caDir = Join-Path $root 'temp\h11-h12-20261202\lab-ca'
$env:Path = 'D:\programmming\anaconda\Library\bin;' + $env:Path
Get-NetIPAddress -AddressFamily IPv4 | Format-Table IPAddress, InterfaceAlias
$ip = Read-Host '输入和固件 origin 一致的本机私网 IPv4'
Set-Location $fw
& $backendPython -B hardware/tests/integration/h11_loopback.py --backend $backend --lab-ca-dir $caDir --serve --console --lan $ip --port 8443
```

1. 在关闭本地回显和终端录制的串口输入 `join`，按屏幕提示键入隔离 Wi-Fi 参数。`status` 核对连接成功和 `SYNCED`，然后打开首页的“在线阅读”。在家长控制台输入板上的公开配对串，核对短纹后输入 `yes`。家长在私有串口执行 `claim` 加八位一次性码。
2. 这套夹具的合法路径是第 1、2、3 页。保持 Web 在第 1 页，板上点“下一页”，家长控制台用 `state` 核对 Web 第 2 页和 revision 推进，再用 Web `next` 到第 3 页，观察设备随 Assignment 更新。第 3 页是末页，图片显示占位，下一页不可用。检查画面和触控，记录是否闪烁或错位。
3. 重开一轮合成环境后，可用 `media404` 或 `mediaslow` 为下一张**已授权** JPEG 注入一次 404 或 4 秒延迟，然后推进到有图页。应保留合法正文与占位，后续 Assignment 继续，旧图不可恢复。
4. 用 `revoke` 撤销或保持在线页面并断开设备网络。以实际屏幕以及任何正在运行的音频输出为准，核对私人正文、图片与录放停止。健康连接下记录撤销发起时间和屏幕清除时间。独立失败注入场景从最后一次成功 Assignment 发起计时，使用脱敏服务时间与实物录像核对 8 秒硬截止。恢复合法网络后必须读到新 Assignment 才显示。
5. 从有图页点“返回首页”，确认正文和图像已移除，后台停止轮询。保持同一设备启动及授权，重新进入后应先请求新 Assignment，再恢复当前页，无需绑定。用 `mediaslow` 重复并快速退出、重进，确认旧访页的图像不会迟到覆盖。另在首页停留时从家长端撤销，再进入应收到 401 并保持内容隐藏，点“重试”才开始新绑定。凭证只保留在本次设备运行的 RAM 中，到期或重启后需重新绑定。
6. 在线页退出时故意保持一个慢请求，立刻进入本地绘本点击录音。NETWORK 持门时应忙且无迟到录音，完成取消后再次点击才开始。AUDIO 持门时网络联调不启动，音频实际停止及释放后再检查网络。用 `status` 记录 internal/DMA/PSRAM 的 free/min/largest，用 `h11stack` 读取协调栈低水位、最近有效 Assignment 发起与截止时间、LVGL 摘除时间。用 `[H11 media]` 记录网络栈低水位。
7. 停止联调使用家长控制台 `revoke` 后按提示退出，或 Ctrl+C 清理合成库。板上返回首页即可恢复公开离线阅读。若需更换为正常离线固件，在构建终端执行下段，从新目录手动烧录。

```powershell
$offlineBuild = Join-Path $stage "offline-$stamp"
$offlineConfig = Join-Path $stage "sdkconfig-offline-$stamp"
Set-Location $firmware
& $idfPython $idf -B $offlineBuild -D "SDKCONFIG=$offlineConfig" -D IDF_TARGET=esp32s3 -D ZHIYA_MODE=DEMO_COMBINED -D ZHIYA_PRODUCT_UI=ON -D ZHIYA_H11_ONLINE=OFF build
if ($LASTEXITCODE) { throw '离线固件构建失败' }
& $idfPython $idf -B $offlineBuild -p $port flash
```

宿主、回环和编译通过后仍需负责人的物理屏幕、音频、栈和内存验收。本轮没有执行烧录。
