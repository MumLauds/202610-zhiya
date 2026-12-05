# 知芽 H14-PRE 交付准备与演示交接

H14 从 `integration/hw-demo` 的 `5c569088ca0d2d447a87b86e06a794e23df73635` 派生。该工作树提供宿主回归、构建、打包、日志整理和 Windows 环境检查。最终验收按同一块板、同一镜像和同一次现场记录核对。历史实板结果沿用其原始固件 SHA。

## 新电脑复现

1. 获取 H14 分支，使用独立工作树。选择仓库外、短 ASCII 路径的输出根目录。报告、固件包与原始串口文件放在不同子目录。
2. 在 Windows PowerShell 7 的 ESP-IDF v5.5.5 环境确认 Xtensa GCC 14.2.0、CMake、Ninja、Git。宿主入口另需可在 Windows 运行的 MinGW GCC、Pillow 和 cryptography。网络测试只开本机回环 Mock。验证测试 CA 需要 cryptography 42 或更高版本。
3. `$Managed` 指向现有且可信的托管依赖目录，含 LVGL 9.2.0，音频模式另需 esp_codec_dev 1.6.2。已有完全相同的锁定缓存时可以作为种子只读复制，未提供种子时 ESP-IDF 组件管理器按锁解析。H09 样例来自独立批准工作树 `e7a0597fb1aaaaafec77fe37fff4d474e364279f`。若本地尚无该对象，从原仓库获取 `main` 后核对目标提交。
4. `$Work` 为新电脑上的输出根路径，`$Gcc`、`$H11Gcc`、`$Managed`、`$H09`、`$PublicCa` 按本机设置。以下各输出子目录须为新路径。公有 CA 来自对应隔离 Lab。用于仅验证构建的 CA 可以单独签发，连接 Lab 时使用与服务端证书对应的 CA。

~~~powershell
$head = git rev-parse HEAD
$lvgl = Join-Path $Managed 'lvgl__lvgl'
python -B hardware/tools/check-environment.py --lvgl $lvgl --build-root $Work --out "$Work/env"
python -B hardware/tools/run-tests.py --profile full --list
python -B hardware/tools/run-tests.py --profile quick --cc $Gcc --out "$Work/quick"
python -B hardware/tools/run-tests.py --profile full --cc $Gcc --module-cc "h11=$H11Gcc" --idf $env:IDF_PATH --lvgl $lvgl --h09-root $H09 --out "$Work/full"
python -B hardware/tools/run-tests.py --module h12 --cc $Gcc --lvgl $lvgl --out "$Work/h12-host"

./hardware/tools/build-integration.ps1 -Mode H11_PRE -Out "$Work/build-pre" -ExpectedCommit $head
./hardware/tools/build-integration.ps1 -Mode DEMO_PRODUCT_UI,DEMO_H12_MEDIA -Out "$Work/build-product" -ExpectedCommit $head -ManagedComponents $Managed -DemoCa $PublicCa
python -B hardware/tools/firmware-package.py create --build "$Work/build-product/DEMO_PRODUCT_UI/build" --out "$Work/product-bundle"
python -B hardware/tools/firmware-package.py verify $CopiedBundle
python -B hardware/tools/analyze-serial.py $SerialLog --out "$Work/serial-report"
~~~

环境工具接受 `--idf`、`--idf-tools`、`--idf-python-env`、`--python`、`--xtensa`、`--cmake`、`--ninja`、`--git`、`--lvgl` 及 `--min-free-gib`。环境清单列出检测到的 COM 端口、USB VID/PID 和当前首选 IPv4。端口盘点不打开串口。JSON/Markdown 清单留在现场，转发前确认其中的本机路径及 LAN 地址可以共享。

回归工具生成 `test-report.json`、`test-report.md` 与每个入口的日志。退出码 0 表示已选测试均通过或适用项跳过，1 表示至少一项失败，2 表示仅有依赖阻塞。`--module` 可重复指定，覆盖 profile 选择。既有 H11 夹具对 GCC 16.2.0 的格式截断诊断敏感，本机用 GCC 4.9.2 单独运行 H11，并用 GCC 16.2.0 运行其他 C 入口。`--cmake` 可提供宿主模式测试所用的 CMake。H09 缺少独立检出时为 BLOCKED。

构建工具在每个模式中归档同一干净 SHA。正式交付路径使用该次构建的 `build-receipt.json`。每个模式的 `configure.log`、`build.log`、`artifacts.txt` 与 `package-check.log` 留在本机。目标输出已存在时另选新路径。H11-PRE 是串口合成诊断，仅有 ESP-IDF 内置依赖，因此收据使用 `dependency_lock: idf-only`。H13-PRE 的证据是宿主回归。含 H11-INT 的独立候选可用 `-SourceRepo $Candidate -ExpectedCommit $CandidateSha -Mode H11_INT -H11LabOrigin $LabOrigin -DemoCa $PublicCa`，其中 `$LabOrigin` 为获准隔离网的固定私有 IPv4 HTTPS origin。

交付包只复制指定固件、有效配置与锁、公开 CA 和清单。使用 Git 快照及来源已知的托管依赖。内置课程 Mock 绘本是固件固有数据，真实账号的正文、录音、库、凭据与原始日志留在私有环境。清单验证传输完整性，跨电脑核对清单自身的 SHA-256 应走可信渠道。同一 Git SHA 使用不同配置、证书或工具环境可生成不同二进制。

串口分析需要负责人提供原始日志。报告仅投影结构化观测，状态为空时为 NOT_RUN。报告内的 ELF 前缀与包的 ELF 哈希核对。应用启动、单次堆观测和清除事件分别只能证明相应日志事实。屏幕显示及撤销、长时间资源趋势和正式业务状态由负责人另记。

## 本轮验证记录

- 宿主全量在提交 `9018284de7917763a3063aa738fd5b7aafb84be1` 执行，23 个入口 PASS，FAIL、SKIP、BLOCKED 各 0。包含产品 UI 单本及三本的 Windows LVGL 预览断言。同时执行 145 次 Python unittest 执行、H09 75 个 HTTP 样例与 15 个负向控制、H11 14 个 C 场景组和其他 C 回归、40 张封面及 104 张内页资产核验。GCC 16.2.0 运行一般宿主，H11 单项使用 GCC 4.9.2。另验证 H09 缺依赖时返回 BLOCKED 与退出码 2。
- Windows 环境检查 12 项 PASS。串口 CLI 使用合成样例验证，报告中记录 H12 慢 body 的媒体超时及 transport 状态，业务和物理屏幕为 NOT_RUN。
- `H11_PRE` 的构建源 `248cb33b11019be12d7c023d5624432c4d5b4356`，应用 235,616 B，收据与复制后的 7 个文件核验通过。
- 独立 `H11_INT` 的构建源为 #150 `282f3b71b6b90d70905a426758d40b42a75186af`，应用 1,775,872 B，收据与复制后的 9 个文件核验通过。基线执行 `H11_INT` 预检会拒绝并且不创建构建目录。候选只使用构建用公有测试 CA，实板及后端为 NOT_RUN。
- `DEMO_PRODUCT_UI` 首轮配置完成，Xtensa GCC 14.2.0 在 ESP-IDF 的 `esp_lcd_panel_rgb.c:722` 发生编译器内部错误，构建日志保留。产品重建和独立 H12 Mock 构建均通过。两者分别核对组件、sdkconfig、4 MiB factory、bootloader 和 app 镜像。

| 模式 | 实际构建源 | BIN 字节 | BIN SHA-256 | 复制后校验 |
| --- | --- | ---: | --- | --- |
| `DEMO_PRODUCT_UI` | `4a830f372a7cde7916b58053a8ee3ef5f069cb49` | 1,758,720 | `ea173b815624d3c19ce55c3346a06337455e884ed9c1c0c5e6484ebcf093169e` | PASS，9 文件 |
| `DEMO_H12_MEDIA` | `4a830f372a7cde7916b58053a8ee3ef5f069cb49` | 1,767,552 | `3247761d0a04bab6bf2eed70a5b757d76205d811287d9b15c4390210169ea786` | PASS，9 文件 |
| `H11_PRE` | `248cb33b11019be12d7c023d5624432c4d5b4356` | 235,616 | `c508b8f7c205ce0f0b2dbf014880ce016336019ab85812ebab849a6325e494ed` | PASS，7 文件 |
| `H11_INT` | `282f3b71b6b90d70905a426758d40b42a75186af`（#150） | 1,775,872 | `aef11a2139ae9e22e32a60c08923b112e6938a4fc93e59904fd9bb15390ea40d` | PASS，9 文件 |

四个包均在同一台电脑复制到不同目录后验证。实际跨电脑复现、烧录、实板与后端联调留待负责人执行。

## H00–H14 验收矩阵

“已开发”指仓库中可用的预开发、设计、诊断或功能，以该行范围为准。“历史”指已归档另一镜像。状态 PASS、PARTIAL、BLOCKED、NOT_RUN 只适用于各证据列。实板历史及本轮分别列出，正式业务开通以团队批准为前提。

| 阶段 | 已开发范围 | 宿主 | 构建 | 历史实板 | H14 实板 | 隔离后端 | 正式业务 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| H00 | 选型与接口决策 | NOT_RUN | 不适用 | 板型已核对 | NOT_RUN | 不适用 | 不适用 |
| H01 | N16R8 启动与 USB 串口 | PASS，集成启动桩 | 历史 PASS | 历史冷启动 PASS | NOT_RUN | 不适用 | 不适用 |
| H02 | 800×480、GT911、LVGL | PASS | 历史 PASS | 历史 PASS | NOT_RUN | 不适用 | 不适用 |
| H03 | 本地封面及内页资源 | PASS，40 封面、104 内页 | 随阅读模式 | 随历史 H06 | NOT_RUN | 不适用 | 不适用 |
| H04 | 交互设计、原型与产品 UI | 触控及阅读核心 PASS | 产品 PASS | 历史主路径 PASS | NOT_RUN | 不适用 | 不适用 |
| H05 | 本机 Mock 合同 | PASS | 不适用 | NOT_RUN | NOT_RUN | 不适用（本机 Mock PASS） | 不适用 |
| H06 | 单本、三本离线阅读 | PASS，含 LVGL 与组合 hook | 历史 PASS | 历史核心 PASS | NOT_RUN | 不适用 | 不适用 |
| H07 | 本地录放、取消与资源回收 | PASS | 历史 PASS | 近距离核心 PASS，正常距离待复验 | NOT_RUN | 不适用 | 不适用 |
| H08 | 入网、SNTP、Mock HTTPS | PASS | 历史 PASS | 可信/异 CA 项历史 PASS | NOT_RUN | 不适用（本机 Mock PASS） | BLOCKED |
| H09 | A 阶段设备合同 | 批准树校验 PASS | 不适用 | NOT_RUN | NOT_RUN | 不适用 | BLOCKED |
| H10 | 后端 A 阶段，B 阶段待审批 | 本轮 NOT_RUN | 不适用 | NOT_RUN | NOT_RUN | 见 #150 历史合成库证据 | BLOCKED |
| H11 | PRE 诊断，INT 在独立候选 | PRE 14 场景 PASS | PRE PASS，INT 见候选证据 | 诊断与物理屏幕结果分开 | NOT_RUN | #150 历史回环 PASS，本轮 NOT_RUN | BLOCKED |
| H12 | PRE2 Mock 媒体 | PASS | Mock PASS | 核心 PASS，部分 body 后主动取消 PARTIAL | NOT_RUN | 正式媒体 NOT_RUN | BLOCKED |
| H13 | PRE 状态机、音频与资源所有权 | PASS | 无固件入口 | NOT_RUN | NOT_RUN | BLOCKED | BLOCKED |
| H14 | 工具、报告与交接 | PASS | 4 组构建与复制校验 PASS | 不适用 | NOT_RUN | NOT_RUN | BLOCKED |

历史详情见 [阶段实板验收](hardware-board-acceptance.md)、[H12 Mock 归档](h12-media-integration.md)、[H13 关口](h13-voice-predevelopment.md)、[发布审查](h14-release-review.md) 和 [#150 独立审查](h14-pr150-review.md)。

## 轻量演示顺序

| 顺序 | 操作与现场证据 | H14 初始状态 |
| --- | --- | --- |
| 1 | 负责人用已验证包上电，记录模式、应用与 ELF 指纹前缀，核对首页。 | NOT_RUN |
| 2 | 离线打开课程 Demo 绘本，触摸翻页、返回与继续阅读。 | NOT_RUN |
| 3 | 正常演示距离用获准的合成语音或成年人演示短句，录制、停止、回放、翻页并核对清除。 | NOT_RUN |
| 4 | 在私有终端禁回显和录制后输入 Wi-Fi，核对取 IP、SNTP 和重连。 | NOT_RUN |
| 5 | 在批准的隔离后端用合成家长绑定设备，核对一次性码的接受和拒绝。 | BLOCKED，等待候选修复和负责人授权 |
| 6 | 打开在线当前页，核对页面版本与权限。 | BLOCKED，依赖 H11 |
| 7 | 设备和家长端各翻一次，核对双方读回的 revision。 | BLOCKED，依赖 H11 |
| 8 | 授权后仅下载当前访页的受控图片。另可独立展示 H12 的公开 Mock HTTPS。 | 正式 BLOCKED，Mock 待本轮实板复验 |
| 9 | 家长撤销，核对后端拒绝、旧画面从物理屏幕消失、录放停止。记录实际截止时间。 | BLOCKED |
| 10 | 回首页并重开本地绘本。H12 Mock 用 `media off` 后翻页，必要时 `leave`。 | NOT_RUN |
| 11 | 待 H10-B 与对应能力获批后演示语音，审批前停在本地录放。 | BLOCKED |

轻量验收用少量正常、404、慢 body、快速切页和恢复动作。进入请求、收到部分 body 后的主动取消与超时分别记录。采集前、过程中、回收后的堆与栈余量。时间跨度限于功能操作与短恢复观察。

## 故障恢复与固件回退

- HTTPS 失败先核对 Lab、主机名或 IP SAN、测试 CA 有效期和 SNTP。回到已知可信配置后重开请求。显示异常时暂停联网媒体并回到首页。恢复后由负责人复核物理屏幕与音频。
- 隔离在线异常时先由家长撤销，退出在线页，待资源回收后用独立离线镜像恢复。保留本次失败报告和原镜像的已验哈希。
- 固件回退由负责人手工执行。在目标电脑再次校验上一份已验收包，确认连接的是目标板卡并关闭可能占用端口的监视器。以下仅在做回退时由负责人执行。

~~~powershell
python -B hardware/tools/firmware-package.py verify $RollbackBundle
if ($LASTEXITCODE -ne 0) { throw 'Rollback bundle verification failed' }
Push-Location -LiteralPath $RollbackBundle
try {
    python -m esptool --chip esp32s3 --port $Port write_flash '@flash_args'
    if ($LASTEXITCODE -ne 0) { throw 'Flash write failed' }
} finally {
    Pop-Location
}
~~~

重新上电后，用串口 ELF 标识和离线阅读、短录放确认回退。现场记录实际端口、镜像哈希、操作人和时间。原始串口日志限私有留档。
