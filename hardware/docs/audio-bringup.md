# H07 构建、烧录与实板验收

## Windows 构建与烧录

在已安装 ESP-IDF v5.5.5 的知芽本地工作区中执行。首次使用的 H07 worktree 应在 `D:\zhiya-hardware-workspace\worktrees\zhiya-h07`。

```powershell
Set-Location D:\zhiya-hardware-workspace
.\tools\Build-ZhiyaFirmware.ps1 -Hardware h07
# 也可在同一分支复核当前 H02 默认模式
.\tools\Build-ZhiyaFirmware.ps1 -Hardware h07 -H02Baseline
```

或在已激活的 ESP-IDF PowerShell 中构建。每次在工作区 `temp` 下选择新的绝对构建地址。

```powershell
Set-Location D:\zhiya-hardware-workspace\worktrees\zhiya-h07\hardware\firmware
idf.py --version
$scratch = Join-Path 'D:\zhiya-hardware-workspace\temp' ('h07-board-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
$build = Join-Path $scratch 'build'
$config = Join-Path $scratch 'sdkconfig'
idf.py -B $build -D "SDKCONFIG=$config" -D IDF_TARGET=esp32s3 -D 'SDKCONFIG_DEFAULTS=sdkconfig.defaults;sdkconfig.h07' build
if ($LASTEXITCODE -ne 0) { throw 'H07 build failed' }
Get-CimInstance Win32_SerialPort | Select-Object DeviceID, Name
$port = Read-Host '输入已核实的板卡 USB Serial/JTAG COM 口'
idf.py -B $build -D "SDKCONFIG=$config" -D IDF_TARGET=esp32s3 -D 'SDKCONFIG_DEFAULTS=sdkconfig.defaults;sdkconfig.h07' -p $port flash monitor
```

若通过本地脚本构建，使用该次成功输出的 cache 目录指派 `$build`，取其父目录下的 `sdkconfig` 作为 `$config`。串口日志保存到工作区 `logs`。开始前确认板卡为 SKU 33799，记录 PCB 修订、SPK 连接、提交 SHA、镜像大小和 COM 口。退出监视器使用 Ctrl+]。

## H06 合并后的 H07 候选

候选从包含 #98 的 `267e200` 合入 H06。H02、H06 和 H07 共用 H01 自检和一次 BSP 初始化。独立音频模式保留 H07 的 ADC、I²S、软件限制及功放路径，并显式链接原 H02 标题字体。每个模式使用一个独立 build 与 sdkconfig。默认 H02，`-D ZHIYA_MODE=H06_SINGLE`、`H06_THREE`、`H07` 用于其余三种模式。原 H06 参数和 `sdkconfig.h07` 命令保留。

下面的实板记录对应原 H07 第三版。2026-12-01 已完成候选 `52e18b4` 的定向实板复测：H02 显示与触摸、H06_SINGLE 离线阅读、H07 测试音与真实人声录放均为 **PASS**，无卡死或异常重启。H06_THREE、候选上的专项统计和 20 轮压力未复测。三本的构建与使用验收证据分别记录。

## 实板验收

第三版 `ab46d41` 核心功能实板 **PASS**。现场确认测试音、录音、真实人声回放、双 slot、音量、静音、停止、取消及清除正常，回放明显增大并可听清。以下表格保留专项用例及证据限制。操作使用非敏感测试语音。[阶段性验收报告](hardware-board-acceptance.md)

### 合并候选 `52e18b4` 定向验收

2026-12-01 对 PR #93 合并候选做三套固件定向复测，硬件负责人实际操作确认：

- H02：屏幕显示、文字及颜色、触摸正常，无卡死或异常重启。
- H06_SINGLE：书架、《小狐狸的雨伞》六页图文、按钮及滑动翻页、结束阅读和返回书架正常，无卡死或异常重启。
- H07：音频诊断界面、测试音、真实人声录制及回放、回放音量、停止播放及清除录音正常，无卡死或异常重启。

本轮为现场操作反馈，未保留完整串口日志及性能统计。A01–A14 的其余专项、H06_THREE 和 20 轮压力未复测，仍按原表保持 NOT_TESTED 或 SKIP。

| 编号 | 操作与预期 | 状态 |
| --- | --- | --- |
| A01 | 上电启动，H01 自检通过，H07 页面能触控，状态从初始化进入 Ready。无自动播放。 | NOT_TESTED |
| A02 | 点「测试音」，低音量短鸣后自动结束。检查无明显启动/关闭爆音。 | 测试音 PASS。爆音专项 NOT_TESTED |
| A03 | 两次测试音之间调节音量，确认相对音量变化。静音后播放应无输出，点恢复后正常。 | 音量、静音现场反馈 PASS |
| A04 | 录制约 5 秒，状态、样本数、峰值/RMS 随采集更新。分别靠近 MIC1、MIC2 轻声测试并记录有效来源。 | 录音与双 slot 现场反馈 PASS。物理映射和统计 NOT_TESTED |
| A05 | 点回放，在离板约 30–50 cm 处能清楚听到同一段实际录音。再次播放确认录音仍可用。 | 真实人声回放现场反馈 PASS。距离、RMS 和峰值专项 NOT_TESTED |
| A06 | 连续录至自动停止，时长不越 15 秒，样本数不超过 240,000。 | NOT_TESTED |
| A07 | 录音不足 0.5 秒即停止，提示过短、回放禁用。 | NOT_TESTED |
| A08 | 录音取消后内容清除。录音回放中取消能够停止，已有有效录音仍可重放。 | 取消及清除操作现场反馈 PASS。组合状态专项 NOT_TESTED |
| A09 | 快速点击互斥控制，核对无重复任务、重启或同时录放。 | NOT_TESTED |
| A10 | 连续 20 轮录音、回放、清除，检查按钮恢复、无卡死。 | SKIP（20 轮） |
| A11 | 录放期间检查背光、画面更新和异常花屏。 | NOT_TESTED |
| A12 | 录放期间操作滑块、取消和停止，确认触摸仍响应，按需要回归 H02 四角触控。 | 停止与取消现场反馈 PASS。四角触摸专项 NOT_TESTED |
| A13 | 比对初次分配后的各轮 PSRAM、内部及 DMA 堆 free/min/largest。复用缓冲造成的起始下降需与持续下降区分。 | NOT_TESTED |
| A14 | 按 RST，再断电重启各一次，H07 能重新进入 Ready，录音不会跨重启保留。 | NOT_TESTED |

若启动停在 Audio error，先记录 `audio_hw` 和 `board_audio` 中错误阶段及错误码，再点重试。探测失败优先核对板卡修订、GPIO8/9 共享总线和 codec 7 位地址。录音有时长但为恒定或全零时，先观察不同 MIC 和音源位置，再核查 RX 时钟、slot 和 ADC 增益。安静输入不等同于硬件故障。无声或爆音时降低音量并停止，核对 SPK、EXIO3 和 DAC 状态。遇到 LCD/触摸异常先保存同一轮音频及 H02 日志，再用默认 H02 模式对照。

### 回放音量复测

1. 保持音量 20% 且确认未静音。选 Slot 0，在距板约 30–50 cm 处录正常语句约 5 秒。保存 `record-slot0`、`record-slot1`、`record-psram` 和 `PSRAM after capture` 日志。靠近 MIC1、MIC2 各做一段独立录音，比较双 slot 的 `ac_rms` 和峰值来核对物理映射。若 Slot 1 有更强的有效信号，切换 `Use slot` 后重新录音比较。
2. 同一录音完成后依次点「测试音 → 回放 → 测试音」。记录 30–50 cm 的实际主观听感、`PSRAM before replay`、`Replay compensation`、`play-before-volume`、`play-compensated`、`play-scaled`、`play-tx-slot0/1` 与 `Playback end`。音量 20% 无法听清时逐步调至 30%、40% 并留存结果。校验和 TX 进展正常仍须听到真实录音，才能判定 A05。
3. 完成真实录音试听并保存统计后，点「清除」，保持音量不变，对比内置「测试音」与 `PSRAM tone`。两者应同样可听，`play-scaled` 与两个 TX 汇总应一致。若两者相同而实录仍过轻，对比实录的输入交流 RMS、补偿倍率和实际 TX 交流 RMS。
4. 重测静音、15 秒自动停止、LCD/GT911 与至少 20 轮录放切换。留下被测提交和串口日志。日志汇总无需上传或保存录音内容。

### 第三版增益调试

1. 以 **20%** 音量、ADC **+18 dB**、DAC **−18 dB** 开始。每次固定板卡、音源、说话方式和 30–50 cm 距离。每段约 5 秒，开头留约 1.2 秒安静时段用于估计底噪，避免触碰板卡。分别录 Slot 0 和 Slot 1，用交流 RMS、有效帧、削波及听感比较。
2. 固定胜出的 slot、DAC 和软件音量。空闲时点 ADC，依次试 +24/+27/+30 dB，每档重新录音。对照串口 `ADC requested`、`previous_gain_code`、`ADC MIC1/MIC2 ... verified=1` 和 `record-slot0/1`。如果底噪、削波或失真明显上升，回到上一档。界面所示是待应用档位，串口读回反映本次录音的应用结果。
3. 选取同一段已录语音，固定 ADC、slot 和软件音量。空闲时点 DAC，在 −18/−12/−6 dB 逐级回放。比较 `DAC requested`、`DAC volume ... verified=1`、`Replay frames`、`play-tx-slot0/1` 与 30–50 cm 听感。DAC 高档位须保持无明显爆音、失真和持续杂音。升档前先停止播放。
4. 对比两种测试音。即使所选 DAC 为 −6 dB，内置测试音和 `PSRAM tone` 的串口也应显示 DAC −18 dB，主观音量应相近。40% 对照值为 Peak 1310、RMS 879、8640 帧。若只出现大尖峰，使用 `peak_ms` 和 `transient` 区分它是否发生在启动阶段，并记下当时动作。尖峰样本仍在原录音内。
5. 找到清晰档位后重复录放、静音和上限测试，再确认 H01/LCD/GT911。第三版烧录后，A05 仍需按实物试听填写。

| 轮次 | Slot | ADC 请求 / MIC1、MIC2 读回 | DAC 请求 / 读回 | 音量 | 输入交流 RMS / 底噪 / 有效帧 | Peak / 时间 / 削波 | 补偿倍率 / TX RMS | 30–50 cm 听感及结论 |
| --- | --- | --- | --- | ---: | --- | --- | --- | --- |
| 默认对照 0 | 0 | +18 / 待测 | −18 / 待测 | 20% | 待测 | 待测 | 待测 | 待测 |
| 默认对照 1 | 1 | +18 / 待测 | −18 / 待测 | 20% | 待测 | 待测 | 待测 | 待测 |
| ADC 分档 | 实测 | +24、+27、+30 / 分行记录 | −18 / 待测 | 20% | 待测 | 待测 | 待测 | 待测 |
| DAC 分档 | 固定 | 固定 / 已录取值 | −12、−6 / 分行记录 | 20% | 同段录音 | 同段录音 | 待测 | 待测 |

## 主机回归

```powershell
Set-Location D:\zhiya-hardware-workspace\worktrees\zhiya-h07
python hardware/tests/audio/test_audio.py --cc 'D:\programmming\Dev-Cpp\MinGW64\bin\gcc.exe'
python hardware/tests/board/test_touch.py --cc 'D:\programmming\Dev-Cpp\MinGW64\bin\gcc.exe'
```

主机用模拟 I/O 驱动生产状态转换、样本和扩展器掩码逻辑。真实任务调度、板载麦克风、功放、DMA 以及屏幕共存结果以 A01–A14 为准。

## 软件验证记录

2026-11-25，ESP-IDF v5.5.5、ESP32-S3、独立构建目录。H02 默认模式与 H07 音频模式的构建退出码均为 **0**，镜像校验和、验证哈希及 4 MiB 应用分区容量检查通过。

| 模式 | 应用镜像大小 | 工作区相对构建路径 |
| --- | ---: | --- |
| H02 默认界面 | 463,232 B | `temp/h07-20261125-003611-1743/build` |
| H07 音频界面 | 507,088 B（比默认模式大 43,856 B） | `temp/h07-20261125-003611-1504/build` |

H07 主机测试和 H02 板级回归退出码均为 **0**。H02 共 13 项，覆盖触摸和刷新；H07 覆盖 WAV 解析、录音边界、实际采样回放、模拟故障、功放时序和共享资源所有权。日志位于工作区的 `logs/h07-audio-host.log`、`logs/h07-h02-touch.log` 和两份 `logs/h07-migration-build-20261125-003611-*.log.build`。H07 实板仍待验收。

### 回放音量修订的验证

ESP-IDF v5.5.5 下 H07 和 H02 默认模式的独立干净构建均退出 **0**，并通过 4 MiB 应用分区容量检查。

| 模式 | 应用镜像大小 | 工作区相对构建路径 |
| --- | ---: | --- |
| H07 音频界面 | 510,608 B | `temp/h07-20261125-112001-1296/build` |
| H02 默认界面 | 463,232 B | `temp/h07-20261125-112001-1592/build` |

H07 主机试验逐样本核对直出和 PSRAM 测试音，覆盖两路 slot 的选取、静音、指纹异常拒播、限幅和 20 轮录放切换。H02 的 13 项回归通过。日志位于 `logs/h07-replay-audio-host.log`、`logs/h07-replay-h02-touch.log` 及对应的 `*112001-*.log.build`。本轮 A04/A05 待人工复测。

### 第三版软件验证

| 模式 | 应用镜像大小 | 工作区相对构建目录 |
| --- | ---: | --- |
| H07 音频界面 | 513,632 B | `temp/h07-20261125-125506-9150-81bcdd8c/build` |
| H02 默认界面 | 463,232 B | `temp/h07-20261125-125506-9109-b1de8fcf/build` |

ESP-IDF v5.5.5 的 H07 构建和 H02 复建均成功。H02 初次编译在 SDK 的 LCD 文件中遇到 GCC 内部崩溃，用 `ninja -j 4` 完成原配置余下步骤。两个镜像的校验和、验证哈希及 4 MiB 分区容量检查均通过。第三版主机测试包含基于实板峰值 16089/7853 的合成波形、弱信号、静音、增益读回故障、PSRAM 对照及 20 轮切换。H02 的 13 项回归通过。工作区 `logs/h07-gain-v3-*` 与 `logs/*125506-*.log.build` 保存本轮测试和构建记录。第三版现场操作确认真实人声回放可听，专项音频统计仍为 NOT_TESTED。
