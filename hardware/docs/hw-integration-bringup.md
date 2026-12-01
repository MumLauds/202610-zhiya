# H06–H08 集成构建及实板验收

## 构建模式

| 用途 | 入口 | 兼容命令 |
| --- | --- | --- |
| 默认显示与触摸 | 主工程，`H02` | 不传模式 |
| 单本离线读六页 | 主工程，`H06_SINGLE` | `-D ZHIYA_H06=ON -D ZHIYA_H06_BOOKS=1` |
| 三本离线读 17 页 | 主工程，`H06_THREE` | `-D ZHIYA_H06=ON` 默认三本，也可显式选 3 |
| 板载音频诊断 | 主工程，`H07` | `-D 'SDKCONFIG_DEFAULTS=sdkconfig.defaults;sdkconfig.h07'` |
| 单本组合演示 | 主工程，`DEMO_COMBINED` | 使用新模式参数 |
| 产品化离线演示 | 主工程，`DEMO_COMBINED` 加 `-D ZHIYA_PRODUCT_UI=ON`，矩阵入口 `DEMO_PRODUCT_UI` | 必须配 `DEMO_COMBINED`，切换后需新的 build 和 sdkconfig |
| 网络诊断 | `hardware/firmware/diagnostics/h08`，`H08_DIAG` | 可省略模式，测试 CA 参数保持 `ZHIYA_H08_DEMO_CA` |

主工程使用 `-D ZHIYA_MODE=<模式>`。每个模式使用新的 build 和 sdkconfig。旧手工写入的 H07 sdkconfig 请改用表中的入口。CMake 检测到模式冲突、未知值、错误的 H07 Kconfig 标记或产品 UI 与 `DEMO_COMBINED` 不匹配会中止配置。`ZHIYA_PRODUCT_UI` 切换同样要求新的 build 和 sdkconfig。

在激活 ESP-IDF v5.5.5 的 PowerShell 从仓库根目录运行。请把 `$out` 指向短的纯 ASCII 新目录。CA 嵌入项使用公开证书，私钥留在 PC 测试目录。

```powershell
$out = Join-Path $env:TEMP ('zhiya-int-' + [Guid]::NewGuid().ToString('N').Substring(0, 8))
& ./hardware/tools/build-integration.ps1 -Out $out -DemoCa $publicCa
```

脚本从当前 Git 提交提取源码，每个模式独立配置和构建。成功时 `artifacts.txt` 包含实际命令、版本、应用、ELF、MAP、分区、烧录参数和 SHA-256。H08 和组合实板 HTTPS 在实板负责人的授权网络内执行。生成测试 CA 和配置 Mock 服务的步骤见 [H08 独立验收](h08-bringup.md)。

## 主机回归

```powershell
python hardware/tools/validate_assets.py --json
python hardware/tools/validate_page_assets.py --json
python hardware/mock/build_fixtures.py --check
python -m unittest discover -s hardware/tests/mock -v
$cc = (Get-Command gcc).Source
python hardware/tests/board/test_touch.py --cc $cc
python hardware/tests/reader/test_reader.py --cc $cc
python hardware/tests/audio/test_audio.py --cc $cc
python hardware/tests/network/test_network.py --cc $cc --idf $env:IDF_PATH
python hardware/tests/integration/test_boot.py --cc $cc
python hardware/tests/integration/test_modes.py
python hardware/tests/integration/test_demo.py --cc $cc
python hardware/tests/reader/test_reader.py --cc $cc --combined
git diff --check
```

触摸和阅读主机测试读取工作目录的真实 LVGL 9.2.0。可从某个已构建的矩阵快照 `<out>/<mode>/src` 运行，避免在原任务工作树生成缓存。

## 实板顺序及回退

H06、H07 独立镜像和 H08 HTTP 阶段的已有实板 PASS 记录在 [阶段性实板验收报告](hardware-board-acceptance.md)。以下表格记录本集成分支实际镜像的单独验收状态。H08_DIAG 和 DEMO_COMBINED 的 `sys_evt` 配置均为 4096 B。入网后用串口 `status` 记录事件任务历史最小余栈和内部堆。

第一步只核对 SKU、PCB 修订和串口。插拔数据线前后各运行一次 `[System.IO.Ports.SerialPort]::GetPortNames()`，记录新增端口及当前固件版本。保留现有 H02 回退目录中同次构建的应用、引导程序、分区表、`flash_args` 和 ELF。

确认端口后，以下命令在激活的 IDF v5.5.5 PowerShell 使用。将 `$mode`、`$out` 和 `$port` 设为该轮的确认值。

```powershell
$case = Join-Path $out $mode
$project = Join-Path $case 'src/hardware/firmware'
if ($mode -eq 'H08_DIAG') { $project = Join-Path $project 'diagnostics/h08' }
$build = Join-Path $case 'build'
Push-Location $project
try {
    Push-Location $build
    try {
        python -m esptool --chip esp32s3 --port $port write_flash '@flash_args'
        if ($LASTEXITCODE -ne 0) { throw 'Flash failed' }
    } finally {
        Pop-Location
    }
    idf.py -B $build -D "SDKCONFIG=$case/sdkconfig" -p $port monitor
} finally {
    Pop-Location
}
```

每轮只开一个监视器。用 Ctrl+] 退出，再按 RST 后重新打开监视器，必要时重新插拔 USB 并复核 COM。回退时把 `$mode` 改为 `H02` 并重复命令。只有保留的 H02 已通过上板验证时才把它作为回退产物。全程保留现有分区。

| 用例 | 证据 | 本轮 |
| --- | --- | --- |
| I01 H02 | 自检、四角和中心触摸、背光、RST、冷启动 | NOT_TESTED |
| I02 H06 单本及三本 | 六页和 17 页，中文、图色、触摸、首尾、缺图、再读 | NOT_TESTED |
| I03 H07 | PGA 读回、双 slot、固定距离听感、半双工、功放 | NOT_TESTED |
| I04 H08 独立诊断 | 2.4 GHz、TLS 信任与错证书、取消、断线恢复、Mock 504 | NOT_TESTED |
| I05 组合离线 | 断网完整读完六页，页面及失败降级 | PASS（`204d288`） |
| I06 组合音频 | 主动开始录放，切页或离开停止旧音频 | PASS（`204d288`，近距人声；正常距离音量偏低登记 P1） |
| I07 组合网络（可信 HTTPS） | 同时翻页与可信 Mock GET、阅读协同 | PASS（`204d288`，负责人反馈，未单独保留串口日志） |
| I07 组合网络（异常断网） | 断网降级、恢复后新请求 | NOT_TESTED；本轮未专项验证 |
| I08 资源及故障 | 20 轮混合、10 次断网恢复、30 分钟趋势 | SKIP；长期压力未执行 |

上表 I05–I07 的 PASS 对应 DEMO_COMBINED 的 `204d288` 镜像，不是当前集成分支；其中 I07 的 PASS 仅指可信 HTTPS 请求与同时翻页的阅读协同，异常断网降级和恢复为 NOT_TESTED。I08 长期压力未执行。产品化 UI 的 `DEMO_PRODUCT_UI` 另行做了一轮离线与可信 HTTPS 验收，结论和证据限制见 [产品 UI 文档](product-ui.md) 与 [阶段性实板验收报告](hardware-board-acceptance.md)。

## 产品化 UI 模式

`DEMO_PRODUCT_UI` 复用 `DEMO_COMBINED` 的公共启动入口，配置为 `-D ZHIYA_PRODUCT_UI=ON`。构建矩阵入口为 `DEMO_PRODUCT_UI`，脚本把产物放在独立的 `DEMO_PRODUCT_UI` 目录。界面规格、预览和实板步骤见 [产品 UI](product-ui.md)。

2026-12-01 对提交 `86c2d27` 的镜像完成一轮实板验收：启动、首页、中文字体、封面与图文、六页阅读及重复阅读 PASS；触摸录放、翻页停止播放、设备状态页和绑定入口依据负责人现场反馈 PASS；阅读小结、联网状态实时显示和请求期间翻页 NOT_TESTED；真实绑定 BLOCKED_BY_BACKEND；长期压力 SKIP。该镜像的固件源码与合并后的集成分支一致（合并只新增未被产品 UI 引用的 H12 组件），但合并基线尚未重新构建，发布前建议按需重建并做冒烟复测。

## 组合诊断

- 断开 Wi-Fi 后冷启动。从欢迎页进入书架，打开《小狐狸的雨伞》，读完六页并再读。确认 DEMO 标签一直可见。
- 停在同一页，通过串口执行 `audio init`，等 `audio status` 显示空闲。使用经同意的成人声音录制。依次用 `audio record`、`audio stop`、`audio replay`、`audio clear`。用 `audio tone` 对照功放输出。录音或回放期间翻页，核对串口的 `page changed, release`、听感、无旧录音回放。需要再次录放时重新执行 `audio init`。
- 用户确认 PC 的私网 IPv4、2.4 GHz 网络和防火墙后，用该 IP 生成测试服务证书的 SAN，并将同轮公开 CA 传给 `-DemoCa`。启动 Mock 后在设备串口执行 `join`，等 `status` 显示 `clock=SYNCED`。用 `shelf https://PC_IP:8766`，再用 `detail https://PC_IP:8766 VERSION`，以实际地址和 shelf 的版本号替换占位符。将 `H08_SLOW` 加在命令末尾验证延时和取消。断网时持续阅读，用 `leave`、`join` 后发新 GET。完成后撤销临时放行。
- 串口记录启动、图片加载、录放、IP、请求、取消和释放后的堆与任务栈数据。记录真实轮次和用时。本轮已记录 DEMO_COMBINED 的启动、录放、翻页释放和堆栈数据；完整原始串口文件和照片未留档，板上听感、无线长期时序和组合负载仍需复测。

正式服务联动为 **BLOCKED_BY_BACKEND**。
