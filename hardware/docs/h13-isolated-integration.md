# H13-INT-C 隔离语音联调

硬件基线为 [#178](https://github.com/MumLauds/202610-zhiya/pull/178) 的 1ecfcf850c37251a6497afc961fca0063aa4dcdb，继承 [#150](https://github.com/MumLauds/202610-zhiya/pull/150) 的 019d8f63c2a6dc246509e1d237242d66ef28e653。独立后端使用 [#179](https://github.com/MumLauds/202610-zhiya/pull/179) 的 00ab7b05ccdb31d37792a50a20c3fe94b33b3421。#179 已合入 main，实验使用其测试应用工厂与临时数据库。

## 设备行为

- 从在线阅读进入「芽芽问答」。授权通过后按住说话，松手结束。模拟转写只供查看，触摸固定短题才发起 ASK。
- ASK 先更新 Assignment，再以原键查询服务端回执。读取通过后端的真实访页、能力版本和配对代次核验，并匹配本地窗口、revision 和已收到的结果事件。H11 的 lastDeviceEvent 提供设备导航证据。未知 revision 变化即使回到同一页码也更换本地访页。ASK 的单步 revision 增加只保留待核对键，仍须服务端回执验证访页。
- 「测试音」显式合成当前页的 0.5 秒 440 Hz WAV，经同源 Bearer 下载并在新 Assignment 后交给 H07。该操作与 FALLBACK 文本回答独立。GENERATED 的来源校验和正式回答朗读等待 H10-B。
- 私有正文与音频放在 RAM。配对变化、撤销、旧访页、离开或硬截止时清空视图并取消 owner。AUDIO 与 NETWORK 通过原资源门互斥。数据在持有者退出后擦除和回收。
- 504、部分发送和连接中断保留原键。原键 GET 在 10 秒内最多 3 次，服从 Retry-After，查询失败至少等 3 秒。404 保持结果未知。FAILED 与成功但 result 为 null 分别提示。新 POST 由用户显式触发。

## 宿主验证

~~~powershell
$root = 'D:\zhiya-hardware-workspace'
$fw = Join-Path $root 'worktrees\zhiya-h13-int'
$backend = Join-Path $root 'worktrees\zhiya-h13-backend'
$backendPython = Join-Path $root 'temp\h11-int-run-20aa\venv\Scripts\python.exe'
$env:IDF_PATH = 'D:\zhiya-h01-idf-proxy'
$env:PYTHONUTF8 = '1'
$env:Path = 'D:\programmming\anaconda\Library\bin;' + $env:Path

git -C $fw fetch upstream
git -C $fw fetch upstream refs/pull/178/head
git -C $fw merge --ff-only FETCH_HEAD
git -C $backend fetch upstream refs/pull/179/head
git -C $backend rev-parse HEAD FETCH_HEAD
# 如后端 SHA 改变，先核对新合同。在干净的独立工作树中更新后端。
Set-Location $fw
& $backendPython -B hardware/tests/integration/h13_loopback.py --backend $backend
python -B hardware/tests/voice_session/test_h13_coordinator.py --idf $env:IDF_PATH --cc gcc
~~~

回环用例先验证系统根拒绝测试证书，随后用指定 CA 验证 TLS。用例覆盖配对、B Assignment、合成 PCM、ASR、显式固定短题、提交后 504、原键回执、WAV、能力撤销和 401。协调器宿主用例运行实际固件 C 代码，音频和网络使用可控替身。缺少本地后端环境时，按后端仓库指定的版本与依赖在 temp 建立 Python 环境。

## 测试 CA 和 LAN

选择与 ESP32-S3 同一私网的当前接口。固定 origin 或根 CA 变化时重新构建。脚本签发私网 IPv4 SAN 叶证书，并在监听前核验证书和 SAN。

~~~powershell
Get-NetIPAddress -AddressFamily IPv4 | Format-Table InterfaceAlias,IPAddress
$ip = Read-Host '当前与开发板同私网的本机 IPv4'
if (-not (Get-NetIPAddress -AddressFamily IPv4 -IPAddress $ip -ErrorAction SilentlyContinue)) {
    throw '本机没有该 IPv4'
}
$origin = 'https://{0}:8443' -f $ip
$stage = Join-Path $root 'temp\h13-board'
$caDir = Join-Path $stage 'lab-ca'
New-Item -ItemType Directory -Force $caDir | Out-Null
$owner = [Security.Principal.WindowsIdentity]::GetCurrent().Name
& icacls.exe $caDir /inheritance:r /grant:r ('{0}:(OI)(CI)F' -f $owner)
if ($LASTEXITCODE) { throw '测试 CA 目录权限设置失败' }
& $backendPython -B hardware/tests/integration/h13_loopback.py --backend $backend --lab-ca-dir $caDir --prepare-ca
if ($LASTEXITCODE) { throw '测试 CA 准备失败' }
$ca = Join-Path $caDir 'ca.pem'
openssl x509 -in $ca -noout -dates -fingerprint -sha256
~~~

在另一个私用 PowerShell 终端加载相同变量，再执行家长控制台。合成授权有效五分钟，到期后以同一测试 CA 和 origin 重启。

~~~powershell
Set-Location $fw
& $backendPython -B hardware/tests/integration/h13_loopback.py --backend $backend --lab-ca-dir $caDir --serve --console --lan $ip --port 8443
~~~

## 构建、烧录和恢复

~~~powershell
$tools = Join-Path $root 'tools\zhiya-h01-build-tools\tools'
$env:IDF_TOOLS_PATH = 'D:\zhiya-h01-idf-tools'
$env:IDF_PYTHON_ENV_PATH = Join-Path $env:IDF_TOOLS_PATH 'python_env\idf5.5_py3.13_env'
$env:ESP_ROM_ELF_DIR = Join-Path $tools 'esp-rom-elfs\20241011'
$env:ESP_IDF_VERSION = '5.5.5'
$env:Path = ((@(
    (Join-Path $tools 'xtensa-esp-elf\esp-14.2.0_20260121\xtensa-esp-elf\bin'),
    (Join-Path $tools 'cmake\verified\cmake-3.30.2-windows-x86_64\bin'),
    (Join-Path $tools 'ninja\1.12.1'),
    (Join-Path $env:IDF_PYTHON_ENV_PATH 'Scripts')
)) -join ';') + ';' + $env:Path
$idfPython = Join-Path $env:IDF_PYTHON_ENV_PATH 'Scripts\python.exe'
$idf = Join-Path $env:IDF_PATH 'tools\idf.py'
$firmware = Join-Path $fw 'hardware\firmware'
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$build = Join-Path $stage "build-$stamp"
$config = Join-Path $stage "sdkconfig-$stamp"
$version = git -C $fw rev-parse --short=12 HEAD
& $idfPython $idf -C $firmware -B $build -D "SDKCONFIG=$config" -D "PROJECT_VER=$version" -D IDF_TARGET=esp32s3 -D ZHIYA_MODE=DEMO_COMBINED -D ZHIYA_PRODUCT_UI=ON -D ZHIYA_H11_ONLINE=ON -D ZHIYA_H13_SIMULATION=ON -D "ZHIYA_H11_LAB_ORIGIN=$origin" -D "ZHIYA_H08_DEMO_CA=$ca" build
if ($LASTEXITCODE) { throw 'H13 构建失败' }
Get-Item (Join-Path $build 'zhiya_hardware.bin'), (Join-Path $build 'zhiya_hardware.elf') | Select-Object FullName,Length
Get-FileHash -Algorithm SHA256 (Join-Path $build 'zhiya_hardware.bin'), (Join-Path $build 'zhiya_hardware.elf')
Get-Content (Join-Path $build 'flash_args')
~~~

负责人接板并按当前设备实例确认端口，再手动执行烧录和监视。

~~~powershell
Get-CimInstance Win32_SerialPort | Format-Table DeviceID,Name
[System.IO.Ports.SerialPort]::GetPortNames()
$port = Read-Host '输入已核实的 ESP32-S3 串口'
if ($port -notin [System.IO.Ports.SerialPort]::GetPortNames()) { throw '串口未枚举' }
& $idfPython $idf -C $firmware -B $build -p $port flash
if ($LASTEXITCODE) { throw '烧录失败' }
& $idfPython $idf -C $firmware -B $build -p $port monitor
~~~

1. 用私有串口终端执行 join 连接隔离 Wi-Fi。status 确认 SYNCED。进入在线阅读，在家长控制台输入板上公开配对串并核对短纹。用私有串口输入一次性领取码。
2. 进入芽芽问答，按住约 1 秒再松手。确认只有选题才触发 ASK。测试回答显示后点击测试音，核对它来自当前页合成。重复提问需服从模拟账本限额。
3. 验证提前松手、按住到自动停录、离开页面与翻页。用 off 撤销模拟能力，用 on 恢复。分别在录音和播放中测试撤销，最后用 revoke 验证 401。
4. 输入 ask504 后触发 ASK，核对 revision 只增长一次，并观察设备按原键读取结果。用 slow 注入一次长 Assignment，并断网验证独立隐私截止。记录最近成功 Assignment 的发起时间、撤销时间、画面清除和实际扬声器停止时间。用 h11stack 和 status 采样协调栈、内部内存、DMA 与 PSRAM。
5. 恢复时关闭监视器，使用已验证 H11 或 H12 构建目录的 flash_args。若重建旧模式，使用独立 build 与 sdkconfig，并明确选择 ZHIYA_H13_SIMULATION=OFF。H11 在线使用 H11 的 origin 和 CA，H12 Mock 选择 ZHIYA_H12_MOCK_MEDIA=ON 且关闭 H11 在线。

~~~powershell
$restore = Read-Host '输入已验证的 H11 或 H12 旧构建目录'
Push-Location $restore
try {
    Get-Content 'flash_args'
    & $idfPython -m esptool --chip esp32s3 -p $port -b 460800 --before default_reset --after hard_reset write_flash '@flash_args'
    if ($LASTEXITCODE) { throw '原固件恢复失败' }
} finally {
    Pop-Location
}
~~~

## 调度和内存预算

H11 授权窗口从最近一次成功 Assignment 的发起时刻起算，最多 8 秒或凭证更早到期。H13 在下一 Assignment 调度点前留 250 ms，网络请求使用不超过 3000 ms 的绝对期限。屏幕视图提前 100 ms 失效，为 LVGL 的 25 ms 轮询和下一帧预留时间。H07 在 I²S 块间检查授权，单次读写超时为 40 ms。音频 owner 单独等待驱动退出。按 3 秒轮询、最多 3 秒请求与本地调度余量推算，健康网络下的 7 秒撤销目标仍需实板验收。

16 kHz PCM16 单声道每秒 32,000 B。若 Assignment 用时 600 ms，扣除 250 ms 调度余量和 350 ms 音频准备量，录音窗口估计约 1.8 秒。录音至少 0.5 秒，上限由有效窗口推导。两秒的 64,000 B PCM 在 2.75 秒片内除去 0.4 秒握手和 0.2 秒服务时间后，需要约 30 KB/s 应用层传输速率。0.5 秒测试音在新 Assignment 后只在可播窗口充足时启动。

音频 RAM 峰值上界包含 H07 的 480,000 B PSRAM 录音分配与最大 320,000 B 的冻结 PCM。WAV 下载单槽上限 256 KiB，原地校验并切出 PCM。网络 JSON 响应至多 32769 B，multipart 逐块最多 512 B。H11 栈 8192 B、H08 12288 B、H07 工作栈 6144 B、音频 owner 4096 B。实板需记录这些任务的低水位和 DMA 余量。

Windows 回环每次新建连接的一轮测量中，TLS 握手 2.40–6.27 ms，64,000 B 合成 PCM 的 ASR 请求 57.5 ms，ASK 76.0 ms，TTS 66.3 ms，WAV 下载 27.3 ms。ASR 数据写入本机套接字耗时 0.22 ms，板载 Wi-Fi 吞吐和 TLS 握手仍需实测。Xtensa 栈报告中，H13 网络适配单帧 2304 B，H08 device_request 与 exchange 单帧分别 2464 B 和 2304 B，H13 协调完成单帧 960 B，严格 JSON 解析单帧 2096 B。实测低水位还需覆盖 TLS 库、编解码与显示任务。

真实 ASR、Agent 或 TTS 沿用同步合同的前提是服务端在剩余窗口完成请求。若实测达不到，建议由负责人审批异步接单合同，明确原键原子保留、接单状态和响应码、只读查询和 Retry-After、实时授权、能力及访页绑定、取消后的结果抑制与额度结算。调度继续使用原网络 owner 和 Assignment 优先级。生产授权、额度政策、自然语言输入及合法 GENERATED 来源证明由 H10-B 后续批准。
