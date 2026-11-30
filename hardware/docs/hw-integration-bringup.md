# H06–H08 集成构建及实板验收

## 构建模式

| 用途 | 入口 | 兼容命令 |
| --- | --- | --- |
| 默认显示与触摸 | 主工程，`H02` | 不传模式 |
| 单本离线读六页 | 主工程，`H06_SINGLE` | `-D ZHIYA_H06=ON -D ZHIYA_H06_BOOKS=1` |
| 三本离线读 17 页 | 主工程，`H06_THREE` | `-D ZHIYA_H06=ON` 默认三本，也可显式选 3 |
| 板载音频诊断 | 主工程，`H07` | `-D 'SDKCONFIG_DEFAULTS=sdkconfig.defaults;sdkconfig.h07'` |
| 网络诊断 | `hardware/firmware/diagnostics/h08`，`H08_DIAG` | 可省略模式，测试 CA 参数保持 `ZHIYA_H08_DEMO_CA` |

主工程使用 `-D ZHIYA_MODE=<模式>`。每个模式使用新的 build 和 sdkconfig。旧手工写入的 H07 sdkconfig 请改用表中的入口。CMake 检测到模式冲突、未知值或错误的 H07 Kconfig 标记会中止配置。

在激活 ESP-IDF v5.5.5 的 PowerShell 从仓库根目录运行。请把 `$out` 指向短的纯 ASCII 新目录。CA 嵌入项使用公开证书，私钥留在 PC 测试目录。

```powershell
$out = Join-Path $env:TEMP ('zhiya-int-' + [Guid]::NewGuid().ToString('N').Substring(0, 8))
& ./hardware/tools/build-integration.ps1 -Out $out -DemoCa $publicCa
```

脚本从当前 Git 提交提取源码，每个模式独立配置和构建。成功时 `artifacts.txt` 包含实际命令、版本、应用、ELF、MAP、分区、烧录参数和 SHA-256。H08 实板 HTTPS 在实板负责人的授权网络内执行。生成测试 CA 和配置 Mock 服务的步骤见 [H08 独立验收](h08-bringup.md)。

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
git diff --check
```

触摸和阅读主机测试读取工作目录的真实 LVGL 9.2.0。可从某个已构建的矩阵快照 `<out>/<mode>/src` 运行，避免在原任务工作树生成缓存。

## 实板顺序及回退

第一步只核对 SKU、PCB 修订和串口。插拔数据线前后各运行一次 `[System.IO.Ports.SerialPort]::GetPortNames()`，记录新增端口及当前固件版本。保留现有 H02 回退目录中同次构建的应用、引导程序、分区表、`flash_args` 和 ELF。

确认端口后，以下命令在激活的 IDF v5.5.5 PowerShell 使用。将 `$mode`、`$out` 和 `$port` 设为该轮的确认值。

```powershell
$case = Join-Path $out $mode
$project = Join-Path $case 'src/hardware/firmware'
if ($mode -eq 'H08_DIAG') { $project = Join-Path $project 'diagnostics/h08' }
$build = Join-Path $case 'build'
Push-Location $project
try {
    idf.py -B $build -D "SDKCONFIG=$case/sdkconfig" -p $port flash monitor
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
| I05 组合离线 | 断网完整读完六页，页面及失败降级 | NOT_TESTED |
| I06 组合音频 | 主动开始录放，切页或离开停止旧音频 | NOT_TESTED |
| I07 组合网络 | 同时翻页与可信 Mock GET，恢复后新请求 | NOT_TESTED |
| I08 资源及故障 | 20 轮混合、10 次断网恢复、30 分钟趋势 | NOT_TESTED |

正式服务联动为 **BLOCKED_BY_BACKEND**。
