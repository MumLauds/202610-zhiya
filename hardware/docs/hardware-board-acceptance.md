# 知芽硬件阶段性实板验收报告

记录日期为 2026-12-01；H12-PRE2 增补记录日期为 2026-12-02。任务采用课程项目的轻量化验收，覆盖核心阅读、录放及网络功能。板卡为 Waveshare ESP32-S3-Touch-LCD-4.3C N16R8（SKU 33799），主机为 Windows、ESP-IDF v5.5.5，显示使用 LVGL 9.2.0。证据来自硬件负责人交接的实板日志摘录及现场操作反馈。独立固件的大小和哈希此前已从原构建目录核对；H07 合并候选只做定向实板复测，未重新构建或核对镜像哈希；H08 HTTPS 候选使用独立构建目录，BIN/ELF 哈希已由负责人核对，Flash 写入校验通过。未收集到完整原始串口文件和照片。主机测试另行报告。

同一天还完成 DEMO_COMBINED、DEMO_PRODUCT_UI 和 H12-PRE 串口诊断三套镜像的实板验收，均由硬件负责人现场操作或反馈。DEMO_COMBINED 与 DEMO_PRODUCT_UI 的构建目录 `artifacts` 记录了 BIN/ELF 的 SHA-256；H12-PRE 的构建记录给出 BIN SHA-256 和启动 ELF 前缀。本轮在本机对三套镜像的 BIN 和 ELF 逐一套重新计算 SHA-256：BIN 全部与构建记录一致，两套产品镜像的 ELF 与构建记录一致，H12-PRE 的 ELF 完整哈希由本机计算、前缀 `0aa2b9592` 与记录一致。上述属于事后文件复核，不等同于烧录前哈希核对；三套镜像的烧录前完整 BIN/ELF 哈希核对输出均未提供。DEMO_COMBINED 的验收记录显示 Flash 写入校验通过；DEMO_PRODUCT_UI 仅记录启动 ELF 前缀，未单独提供 Flash 写入校验记录；H12-PRE 记录 Flash 写入校验通过。完整原始串口文件和照片仍未提供。2026-12-02 另完成 H12-PRE2 `a3e0bf0` 的定向主机回归、`DEMO_H12_MEDIA` 构建和核心实板复测；本轮证据、状态与限制见下文 H12-PRE2 专节，不能与本页 2026-12-01 的镜像证据混用。

## 固件标识

| 固件 | 实测提交 | 应用大小 | BIN SHA-256 |
| --- | --- | ---: | --- |
| H06 单本 | `72144c49dcf7b44a89c434f951395ea1bbb8a63f` | 744,288 B | `387bf5e501a3bf772d9b966c38da13f400884e914a6f14d70897e571dd059c90` |
| H06 三本 | 同上 | 1,140,688 B | `af91bce55d3a97d5535f8dd19f0e27c61cae49df20c2da42ad412e6765eaaa26` |
| H07 第三版 | `ab46d41390c406d1fccc7f0a7f0404acb428758d` | 513,632 B | `0dd67e19c1640c583709256fce1fbd705191d8476655369b186e4203d0dbcc64` |
| H07 合并候选 H02 / H06_SINGLE / H07 | `52e18b424e8a27db6cbf2a1696cfacc445aa5edd` | 见 PR #93 构建记录 | 本轮未保留 BIN 哈希 |
| H08 修复版 | `2e4bb9f9bb47be5aac5064a97582adcf55daeb42` | 1,265,616 B | `e35ba425ea6c2742c138dc0f141b7064bd928ea2e0a56b432e7abd3e75e6d063` |
| H08 HTTPS 实板候选 | `2e4bb9f9bb47be5aac5064a97582adcf55daeb42` | 1,265,616 B | `064ec96b194371db304dff02d52220ed4f130b85eb074954c63dc96352997e65` |
| DEMO_COMBINED 组合 | `204d288f9e8783a04eb9234ee2e3767698732bbd` | 1,579,680 B | `6f6296f9810450d0b2691cfc11fe7b3d1100882fb20e51dff92f855160a6b6c9` |
| DEMO_PRODUCT_UI 产品化 | `86c2d27bcf5a1a15a6065774b0ab17dc70900a20` | 1,758,496 B | `0d31383233dbe4ff88980d5e6f95f297bc8d34e6fe15947c372768211a0d2fbc` |
| H12-PRE 诊断 | `6569649715c39e5ad78cc0390bd74106dd550ce6` | 275,712 B | `bb258d3c1b1a36b00a026943d31b92ef13a955f0a1ab5b88ee38e2a03aa068e6` |
| H12-PRE2 媒体接入 | `a3e0bf0dc2b49d35f95d62dbb10110297c5e0280` | 1,767,600 B | `88ddb2be40aa2ef3de2e7bb192122456a699728ee4f91b597f60d98292650e5c` |

H08 修复版 ELF SHA-256 为 `1d2dfa12b93f0ad0affd1ca0614a0a1b1df1943404c281eb5f3879ae999df497`。原镜像 `0a3ec84` 的 ELF SHA-256 前缀为 `cb2da90d6`。

DEMO_COMBINED 的 ELF SHA-256 为 `4bacd6bbb2232842c2e6827402064d2646291c4cec68af10c503f9b668a4e51e`，启动 ELF 前缀 `4bacd6bbb` 与核对值一致，构建目录为 `D:\zhiya-hardware-workspace\temp\h08-https-47fdef2a\integration-demo\DEMO_COMBINED\build`。DEMO_PRODUCT_UI 的 ELF SHA-256 为 `e0e3f12cbe1c1627a5ef75a30650b66ed6a7980997546214bd0de24bd8277357`，启动前缀 `e0e3f12cb` 一致，构建目录为 `D:\zhiya-hardware-workspace\temp\product-86c2d27\DEMO_PRODUCT_UI\build`。H12-PRE 的 ELF SHA-256 为 `0aa2b95925671f3f71113b59208b5d8fd293f78c3f7110e0a3601f7134974dcd`，启动前缀 `0aa2b9592` 一致，构建目录为 `D:\zhiya-hardware-workspace\temp\h12-media-pre-fix-20261201\build`，应用文件为 `zhiya_h12_media_pre.bin`。

H08 HTTPS 实板候选与修复版源码相同，但为另一次独立构建，构建目录 `D:\zhiya-hardware-workspace\temp\h08-https-47fdef2a\build`。其 ELF SHA-256 为 `e750440bebcdb7e52eb0edac7180a618902e682f533388cef0f70a88a0020cd7`，启动 ELF 前缀 `e750440be` 与核对值一致；BIN/ELF 哈希已由负责人实际核对，Flash 写入校验全部通过。

H12-PRE2 的构建目录为 `D:\zhiya-hardware-workspace\temp\h12-media-timeout-20261202-0001\DEMO_H12_MEDIA\build`，ELF 14,445,808 B，SHA-256 `39227257dd3f8600f6ac693fb46bd3f5851e2f78215da955c40f7a907bba86b3`；测试 CA 607 B，SHA-256 `4871074742ead39a234e8307f1e71f70364b82bf55ed47361ca5fc42a3a29a09`。烧录记录为 COM5、三个文件 `Hash of data verified`、启动 ELF 前缀 `39227257d`；完整烧录前 SHA-256 对比输出未提供，不能将构建哈希或 Flash 写入校验写成烧录前哈希核对。

H07 合并候选把 H02 默认界面、H06 单本阅读和 H07 音频诊断合入同一个公共启动入口，合并 `#98` 后的 main。PR #93 记录的构建大小为 H02 463,248 B、H06 单本 744,576 B、H07 513,648 B；本轮只做定向实板复测，未重新构建或核对镜像哈希。

## 核心功能矩阵

| 项目 | 实板状态 | 证据 |
| --- | --- | --- |
| H06 单本书架、详情、6 页图文、按钮及滑动翻页、结束、小结和再读 | PASS | 现场操作和两轮串口统计摘要 |
| H06 三本 17 页、书架分页、进书、翻页、返回及保留分组 | PASS | 现场操作反馈。三本性能统计为 NOT_TESTED |
| H06 精确手势时间边界、特殊损坏资源 | NOT_TESTED | 相关主机测试单独记录 |
| H07 测试音、录音、真实人声回放、双 slot、音量、静音、停止、取消和清除 | PASS | 第三版现场操作反馈 |
| H07 增益寄存器、RMS、峰值、物理麦克风映射 | NOT_TESTED | 第三版完整测量未留档 |
| H07 合并候选 H02：屏幕、文字及颜色、触摸，无卡死或异常重启 | PASS | 2026-12-01 现场操作反馈 |
| H07 合并候选 H06_SINGLE：书架、六页图文、按钮及滑动翻页、结束返回，无卡死或异常重启 | PASS | 2026-12-01 现场操作反馈 |
| H07 合并候选 H07：音频诊断界面、测试音、真实人声录放、回放音量、停止与清除，无卡死或异常重启 | PASS | 2026-12-01 现场操作反馈 |
| H07 合并候选 H06_THREE | NOT_TESTED | 本轮未做三本定向复测；独立三本固件结果仍见上表 |
| H08 取 IP、SNTP、主动断开和重新加入、事件栈溢出修复 | PASS | 两次入网与一次 leave 的串口统计摘要 |
| H08 HTTP 书架、详情及认证异常 | PASS | 200、200、401 的串口响应摘要 |
| H08 可信 HTTPS 书架、详情、不同 CA 拒绝、恢复可信证书及热点关闭重开后的自动恢复 | PASS | 2026-12-01 现场操作与串口响应摘要；完整断网事件轨迹未留档 |
| H08 可选 POST 504 实板测试 | NOT_TESTED | 保留既有主机测试证据，本轮未做实板 504 |
| DEMO_COMBINED 启动、I05 离线阅读、I06 录放、播放中翻页及释放 | PASS | 2026-12-01 负责人现场操作与串口摘要 |
| DEMO_COMBINED I07 可信 HTTPS 请求与阅读协同 | PASS | 负责人实际操作反馈，未单独保留完整串口日志 |
| DEMO_COMBINED I07 异常断网降级及恢复 | NOT_TESTED | 本轮未专项验证 |
| DEMO_COMBINED I08 长期压力 | SKIP | 本轮按轻量化标准省略 |
| DEMO_PRODUCT_UI 启动、首页、中文字体、封面、六页阅读及再读 | PASS | 2026-12-01 负责人现场操作 |
| DEMO_PRODUCT_UI 触摸录放、翻页停止播放、设备状态与绑定入口 | PASS | 负责人现场反馈；绑定页为占位功能 |
| DEMO_PRODUCT_UI 阅读小结、联网状态实时显示、请求期间翻页 | NOT_TESTED | 未单独确认 |
| H12-PRE 诊断 JPEG 解码、等比缩放、占位、取消、释放及 PSRAM | PASS | 独立 Flash Mock 串口诊断摘要 |
| H12-PRE 屏幕图片显示、真实 HTTPS 图片、产品 UI 接入、组合负载 | NOT_TESTED | 本轮仅有串口诊断 |
| H12-PRE2 新固件烧录、启动、本地阅读、Wi-Fi 及 SNTP | PASS | COM5 写入校验、启动 ELF 前缀一致；本地前三页 361/241/251 ms；RSSI=-22、SYNCED、retries=0 |
| H12-PRE2 正常 HTTPS 网络图片核心链路 | PASS | 第 5/6 页三次完整接收并显示；33,842/31,840 B，单次尝试 |
| H12-PRE2 3000 ms 超时修复核心目标 | PASS | 第 6 页 HTTP 200、33,842 B、elapsed_ms=2043、budget_ms=2986；成功加载已复现 |
| H12-PRE2 普通切页取消与后续恢复 | PARTIAL | 两次 DEVICE_CANCELED 在切页时、收到正文前发生，后续请求正常完成 |
| H12-PRE2 指定页 4 秒慢 body 流中取消 | NOT_TESTED | 取消发生在收到正文前，不能作为指定页部分 body 后取消验收 |
| H12-PRE2 404 缺图降级及恢复 | NOT_TESTED | 本轮未执行 |
| H12-PRE2 音频网络资源互斥实板测试 | NOT_TESTED | 本轮未执行 |
| H12-PRE2 屏幕错位及闪烁 | OBSERVED，根因待确认 | 联网媒体期间出现；关闭媒体后负责人反馈恢复；最终成功加载后是否完全无闪烁未明确确认 |
| H12-PRE2 关闭媒体后的恢复 | PARTIAL | 旧版有明确 Flash ready 日志；新版主要依据负责人反馈 |
| H12-PRE2 长期压力测试 | SKIP | 按轻量化验收标准省略 |
| 正式设备授权与业务联调 | BLOCKED_BY_BACKEND | 依赖 H09/H10 的团队评审与后端关口 |
| 长时间压力与长期内存趋势 | SKIP | 本轮按课程项目轻量化标准省略 |

## 实测数据与缺陷

### H06 离线阅读

《小狐狸的雨伞》完成两轮，6 页均正常显示。正文 JPEG 解码约 162–186 ms，LVGL 提交约 231–251 ms。两轮结束的 PSRAM 均为 7,616,752 B，内部堆均为 231,503 B，DMA 堆均为 223,715 B。两轮之间未观察到持续内存损失。上述计时和堆统计仅来自单本固件。

### H07 录放

前两版实录回放偏小。第三版在保持板级接线的前提下修正 ADC 增益恢复与 I²S 初始化核对，并改进真实回放补偿。现场确认回放声音明显增大，可以听清，核心操作正常。第三版的 ADC、DAC 和音频统计未留完整实板记录。

### H07 合并候选定向验收

2026-12-01 对 PR #93 合并候选 `52e18b4` 做了三套固件定向复测，均由硬件负责人实际操作确认：

- H02 模式：屏幕显示、文字及颜色、触摸正常，无卡死或异常重启。
- H06_SINGLE：绘本书架、《小狐狸的雨伞》六页图文、按钮及滑动翻页、结束阅读和返回书架正常，无卡死或异常重启。
- H07：音频诊断界面、测试音、真实人声录制及回放、回放音量、停止播放及清除录音正常，无卡死或异常重启。

上述为现场操作反馈，本轮未单独保留完整串口日志和性能统计。A01–A14 中未复测的专项、H06_THREE、寄存器/RMS/峰值测量和 20 轮压力仍按原表保持 NOT_TESTED 或 SKIP，不改写为 PASS。

### H08 网络

原固件成功获 IP 后发生 `sys_evt` 栈溢出并因 PANIC 重启。修复版的事件栈配置为 4096 B，实际分配 4608 B。两次获 IP 后均完成 SNTP，同期任务历史最小剩余栈均为 1600 B，重试数与原因码均为 0，SDK 错误为 `ESP_OK`。主动 leave 后进入 `STOPPED`，IP 清零，时钟变为 `UNSYNCED`。首次入网、断开及再次入网的内部堆分别为 102,887 B、142,791 B、102,871 B。两次连接相差 16 B，期间未再次发生栈溢出或异常重启。

| HTTP 实板请求 | 状态及尝试次数 | 响应与耗时 | 网络任务剩余栈 |
| --- | --- | --- | ---: |
| 书架 | 200、OK、1 次 | 16,398 B、150 ms。20 本，首版本 2，书架页 1 | 2480 B |
| 详情 | 200、OK、1 次 | 5,600 B、58 ms。版本 2、6 页、首页 1 | 2384 B |
| 认证异常 | 401、UNAUTHORIZED、1 次 | 127 B、44 ms，`AUTH_REQUIRED` | 2384 B |

三次 HTTP 请求结束后 PSRAM 均为 7,616,520 B，期间内部堆历史最低值为 39,828 B。此为短程采样。HTTPS 和非主动断网恢复已在独立构建上另行完成定向验收，见下节。

### H08 HTTPS 与断网恢复定向验收

2026-12-01 对提交 `2e4bb9f` 的独立 H08 诊断固件完成 HTTPS 与断网恢复定向验收，板卡为 ESP32-S3-Touch-LCD-4.3C N16R8，ESP-IDF v5.5.5。构建目录、BIN/ELF 大小与哈希见“固件标识”表。五项请求按顺序执行，均为单次尝试。

| 请求 | 结果 | 响应与耗时 | 结论 |
| --- | --- | --- | --- |
| 可信 HTTPS 书架 | 200 OK，`tls=0`，attempts=1 | 16,398 B，1708 ms，20 本绘本 | PASS |
| 可信 HTTPS 详情 | 200 OK，`tls=0`，attempts=1 | 5,600 B，1204 ms，版本 2、6 页 | PASS |
| 相同 IP/SAN、不同 CA 签发的证书 | `status=TLS`，HTTP 0，`tls=9984`，attempts=1 | 0 B，446 ms，mbedTLS `-0x2700`，SDK `32794` | PASS |
| 恢复可信证书后书架 | 200 OK，`tls=0`，attempts=1 | 16,398 B，1455 ms | PASS |
| 热点关闭再打开后自动恢复 | 200 OK，`tls=0`，attempts=1 | 16,398 B，1674 ms，自动恢复 IP 与 SNTP | PASS |

不可信证书请求的 `cert_flags=0x0`，但握手错误明确为证书验证失败。现有诊断字段不足以说明具体证书标志，记录为非阻塞性诊断信息不足，不据此宣称具体证书标志校验通过。

热点关闭再打开期间未手动输入 `join`，开发板自动恢复 IP 和 SNTP 后书架请求成功。非主动断网的完整事件轨迹未留档，现有证据为用户操作确认、重新获取 IP 的日志及恢复后的请求成功；不推断断线原因或重试过程。

内存与稳定性：`sys_evt` 配置 4096 B，实际分配 4608 B，最小剩余栈 1472 B；网络任务最小已观测剩余栈 2240 B。PSRAM 在请求前和结束时均为 7,616,520 B；内部堆初始 102,887 B、最终 102,479 B、历史最低 39,828 B；DMA 堆历史最低 32,040 B。本轮未观察到异常重启、栈溢出或明显持续性资源泄漏。长期压力测试为 SKIP，结果为短程采样。

### DEMO_COMBINED 组合固件

2026-12-01 对 `integration/hw-demo` 提交 `204d288` 的 DEMO_COMBINED 镜像做轻量化实板验收，板卡和 ESP-IDF 同上。该镜像来自 `D:\zhiya-hardware-workspace\temp\h08-https-47fdef2a\integration-demo\DEMO_COMBINED\build`，验收记录显示 Flash 写入校验全部通过，启动 ELF 前缀与构建记录一致。构建报告的 BIN/ELF SHA-256 与本机事后重算一致；烧录前完整哈希核对输出未提供。

| 用例 | 结果 | 说明 |
| --- | --- | --- |
| I05 组合离线阅读 | PASS | 六页绘本、触摸翻页、结束及再次阅读正常 |
| I06 音频初始化与测试音 | PASS | 板载音频初始化正常，测试音可闻 |
| I06 人声录音及回放 | PASS（近距离） | 距麦克风约 10–15 cm 重录后可听到人声 |
| I06 播放期间翻页 | PASS | 串口记录 `cancelled=1`、`error=ESP_OK` |
| I06 翻页自动停止并释放 | PASS | `page changed, release=ESP_OK`，释放后 PSRAM 恢复至 7,374,968 B |
| I07 可信 HTTPS 请求与阅读协同 | PASS | 负责人实际操作反馈；仅覆盖可信 Mock HTTPS GET 与同时翻页 |
| I07 异常断网降级及恢复 | NOT_TESTED | 本轮未做专项验证，恢复后新请求未单独记录 |
| I08 长期压力 | SKIP | 本轮按轻量化标准省略 |

首次录音幅度明显偏低：录音长度 240,000 samples（15 s），slot0 RMS=10、peak=127，slot1 RMS=11、peak=64，软件放大 16 倍，默认播放音量 20%，DAC 配置 -18 dB，mute=0，最终播放 RMS=34。负责人确认测试音正常；约 10–15 cm 距离重录后确认人声可以听见。**不能据此宣称正常使用距离下的听感已经解决**，已登记为 P1。音频任务剩余栈为 1,548 B。

证据限制：I07 依据负责人反馈，未单独保留完整串口日志；该镜像源码为 `204d288`，Git 核对显示它不是 `#98` 合并提交 `267e200` 的祖先（但包含 `#98` 分支头 `1bd4be6`），二者位于不同父线，提交时间较晚不等于包含关系；该镜像也不含 `#124` 的 H12 组件，因此不代表最新集成分支；未提供烧录前完整 BIN/ELF 哈希核对输出。

### DEMO_PRODUCT_UI 产品化 UI

2026-12-01 对提交 `86c2d27` 的 DEMO_PRODUCT_UI 镜像完成离线与联网实板验收。镜像大小、BIN/ELF 哈希和配置见“固件标识”表与构建记录；构建报告的 BIN/ELF SHA-256 与本机事后重算一致，烧录前完整哈希核对输出未提供。构建配置包含 `sys_evt` 4096 B、栈溢出 canary、mbedTLS 外部内存分配及时间校验、`ZHIYA_CONFIGURED_PRODUCT_UI=ON`、H08 测试 CA 和 4 MiB factory 分区。

| 项目 | 结果 | 说明 |
| --- | --- | --- |
| 启动及产品化首页 | PASS | 冷启动进入产品化首页 |
| 中文字体、绘本封面和图文显示 | PASS | 现场显示正常 |
| 六页绘本完整阅读及重复阅读 | PASS | 完成两轮 |
| 触摸控制录音及播放 | PASS | 负责人现场反馈，近距离人声可闻 |
| 翻页停止播放 | PASS | 负责人现场反馈 |
| 设备状态页面及绑定入口 | PASS | 负责人现场反馈；绑定页为占位 |
| 可信 HTTPS 书架请求 | PASS | 200 OK、16,398 B、20 本 DTO；仅证明请求与解析成功 |
| 网络变化期间阅读协同 | NOT_TESTED | 未单独确认 |
| 阅读小结专项检查 | NOT_TESTED | 未单独确认 |
| 联网状态实时显示、请求期间翻页 | NOT_TESTED | 未单独获得明确确认 |
| 真实设备绑定 | BLOCKED_BY_BACKEND | 依赖 H09/H10 |
| 长期压力 | SKIP | 本轮省略 |

阅读性能：完成两轮六页阅读，JPEG 解码约 162–187 ms，页面图片就绪 241 ms，JPEG 工作任务剩余栈 1,064 B。两轮结束后的资源余量均为 PSRAM 7,616,636 B、内部堆 151,723 B、DMA 堆 143,935 B。

HTTPS 实板：Wi-Fi `ESP_OK`、SNTP `SYNCED`、书架请求 OK/HTTP 200、响应 16,398 B、耗时 1,415 ms、attempts=1、tls=0、`cert_flags=0x0`，DTO 解析 20 本绘本；`sys_evt` 最小剩余栈 1,608 B，网络任务剩余栈 2,288 B。请求结束后 PSRAM 7,616,520 B、内部堆 82,947 B、DMA 堆 75,195 B。历史最低余量为 PSRAM 7,374,968 B、内部堆 29,388 B、DMA 堆 21,600 B；未观察到异常重启或内存分配失败。

证据限制：触摸录放及部分界面依据负责人现场反馈，未保留完整串口日志；联网状态实时显示、请求期间翻页和网络变化期间阅读协同未单独确认；阅读小结未单独确认；未提供烧录前完整哈希核对输出；未做长期压力测试；绑定页面为占位功能，不代表 H09/H10 已实现。

### H12-PRE 独立串口诊断

2026-12-01 对提交 `6569649` 的 H12-PRE 独立诊断镜像完成 Flash Mock 串口验收，应用为 `zhiya_h12_media_pre.bin`（275,712 B），ESP-IDF v5.5.5，4 MiB factory 分区。镜像校验和与内部校验哈希均有效，启动 ELF 前缀与构建记录一致；构建记录给出 BIN SHA-256，ELF 完整哈希由本机事后计算且前缀一致，烧录前完整哈希核对输出未提供，Flash 写入校验依据验收记录为通过。

```text
page=1 RGB565=400x300 checksum=5ec2b259
page=2 RGB565=176x132 checksum=996fb3f0
JPEG worker stack_free=2832
H12-PRE PASS first=1 missing=1 cancel_in_flight=1 second=1 released=1 psram=1 largest=8257536
```

| 项目 | 结果 | 说明 |
| --- | --- | --- |
| 第一页 JPEG 解码 | PASS | 400×300，校验和 `5ec2b259` |
| 第二页 JPEG 解码及等比缩放 | PASS | 输出 176×132，校验和 `996fb3f0` |
| 缺图占位 | PASS | `missing=1` |
| 加载期间取消 | PASS | `cancel_in_flight=1` |
| 图片资源释放 | PASS | `released=1`，PSRAM 恢复 |
| PSRAM 与 JPEG 任务栈 | PASS | 最大可分配块 8,257,536 B，任务栈剩余 2,832 B |
| 实际屏幕图片显示 | NOT_TESTED | 本轮只有串口诊断 |
| 真实 HTTPS 图片下载 | NOT_TESTED | 网络适配未接入 |
| 产品 UI 媒体组件接入 | 未完成 | 仅诊断工程引用该组件 |
| 组合负载 | NOT_TESTED | 未与音频、网络并发验证 |
| 正式设备媒体权限 | BLOCKED_BY_BACKEND | 依赖 H09/H10 与 API-024 评审 |

证据限制：本轮为独立 Flash Mock 串口诊断，未提供烧录前完整 BIN/ELF 哈希核对输出；屏幕显示和真实传输不能据此判定通过。

### H12-PRE2 Mock HTTPS 媒体接入

2026-12-02 对提交 `a3e0bf0` 的 `DEMO_H12_MEDIA` 镜像完成新版核心实板复测，板卡与 ESP-IDF 同上。固件大小、BIN/ELF 哈希和构建目录见“固件标识”表；烧录记录为 COM5、ESP32-S3 rev0.2、Bootloader 22,288 B、App 1,767,600 B、Partition table 3,072 B，三个文件均出现 `Hash of data verified`，启动 ELF 前缀 `39227257d`。ESP-IDF v5.5.5、16 MB Flash、8 MB PSRAM 自检通过，H01/H02 正常，LCD 800×480 RGB565、GT911 0x5D、LVGL 9.2.0。完整烧录前 SHA-256 对比输出未提供，不能把构建哈希或 Flash 写入校验当作烧录前核对证据。

| 验收项目 | 状态 | 证据与边界 |
|---|---|---|
| 新固件烧录及启动 | PASS | COM5 写入校验通过；启动 ELF 前缀一致；H01/H02、PSRAM、LCD、GT911、LVGL 正常 |
| 本地阅读回归 | PASS | 联网媒体未开启时本地前三页 ready 361/241/251 ms |
| Wi-Fi 及时间同步 | PASS | 成功复测前 RSSI=-22 dBm、clock=SYNCED、retries=0 |
| 正常 HTTPS 网络图片核心链路 | PASS | 第 5/6 页三次完整接收并显示，见下表 |
| 3000 ms 超时修复核心目标 | PASS | 第 6 页 HTTP 200、33,842 B、elapsed_ms=2043、budget_ms=2986；成功加载已复现 |
| 普通切页取消与后续恢复 | PARTIAL | 两次 DEVICE_CANCELED 发生在切页时，后续请求正常完成；未做完整专项矩阵 |
| 指定页 4 秒慢 body 流中取消 | NOT_TESTED | 两次取消均在收到正文前，不能冒充指定页部分 body 后取消验收 |
| 404 缺图降级及恢复 | NOT_TESTED | 本轮未执行 |
| 音频网络资源互斥实板测试 | NOT_TESTED | 本轮未执行 |
| 屏幕错位及闪烁 | OBSERVED，根因待确认 | 联网媒体期间出现；关闭媒体后负责人反馈恢复；最终成功加载后是否完全无闪烁未明确确认 |
| 关闭媒体后的恢复 | PARTIAL | 旧版有明确 Flash ready 日志；新版主要依据负责人反馈，未单独保留 ready 日志 |
| 长期压力测试 | SKIP | 按轻量化验收标准省略 |

正常 HTTPS 成功加载记录：

| 页面 | HTTP | 接收/声明 B | elapsed_ms | budget_ms | attempts | UI ready |
|---|---:|---:|---:|---:|---:|---:|
| 6 | 200 | 33,842/33,842 | 2,043 | 2,986 | 1 | 2,301 ms |
| 5 | 200 | 31,840/31,840 | 1,711 | 2,984 | 1 | 1,991 ms |
| 6 | 200 | 33,842/33,842 | 1,615 | 1,874 | 1 | 3,021 ms |

三次请求均为 `status=0 cause=0 http=200 tls=0 cert_flags=0x0 media_error=0 attempts=1`，确认为单次尝试；下载、JPEG 解码、像素发布和 LVGL 显示链路已在实板运行。最后一次 UI ready 3,021 ms 包含 UI 刷新等待，不能单凭此值判定媒体核心违反 3000 ms 发布期限；第 1～3 页尚无网络图片成功显示的独立日志。

中间故障：首次新版测试出现 `mbedtls_ssl_handshake returned -0x004E`，`status=8 cause=8 http=0 bytes=0 elapsed_ms=414 budget_ms=2976 tls=78`；电脑端 `curl` 确认 Mock 不可达 `HTTP=000 bytes=0`。重启 Mock 后 Windows Schannel 报告本地测试证书吊销状态未知，仅在电脑端诊断命令使用 `--ssl-no-revoke`，保留 CA 与服务端身份校验，得到 `HTTP=200 bytes=23734 time=0.035521s`；未修改设备 TLS 配置，未关闭设备证书验证。同一阶段出现屏幕闪烁及画面错位，负责人反馈关闭媒体后恢复、`leave` 后正常；根因尚未确定，本轮不修改 LCD PCLK、Bounce Buffer 或其他驱动配置，不宣称闪烁已彻底修复。

内存采样：启动后 PSRAM free 7,616,636 B、Internal free 170,055 B、DMA free 162,267 B、Internal largest 94,208 B。成功复测前 Wi-Fi 已连接时，PSRAM free/min/largest 7,374,852/7,374,612/7,340,032 B，Internal 82,663/46,408/31,744 B，DMA 74,875/38,620/31,744 B，媒体任务栈余量 2,796 B，sys_evt low water 1,604 B。上述采样在成功请求之前，不能作为成功请求后的回收证据，也不能证明不存在内存泄漏。

证据限制：核心功能验收成功不等于全部实板验收项目通过；普通切页取消与关闭媒体恢复仅 PARTIAL，指定页 4 秒流中取消、404 缺图、音频互斥为 NOT_TESTED，屏幕错位及闪烁为 OBSERVED，长期压力为 SKIP。正式 H12 授权与真实在线阅读联调继续等待 H10-A、H11 及正式协议接入，状态为 `BLOCKED_BY_BACKEND`。归档提交只修改文档，不改固件源码；实板证据对应固件提交 `a3e0bf0`。

## 组合与产品化镜像结论

各独立固件的 PASS 只对应“固件标识”表中指定镜像。2026-12-01 的三套镜像状态如下：

- DEMO_COMBINED `204d288`：I05、I06（近距离人声）、I07 可信 HTTPS 请求与阅读协同 PASS，I07 异常断网降级及恢复 NOT_TESTED，I08 SKIP。Git 核对：`204d288` 不是 `#98` 合并提交 `267e200` 的祖先，但包含 `#98` 分支头 `1bd4be6`，二者为不同父线；`204d288` 是 `#124` 合并的祖先但不含其 H12 组件，因此不是最新集成分支。
- DEMO_PRODUCT_UI `86c2d27`：启动、首页、字体、封面、六页阅读及再读、触摸录放、翻页停止、设备状态、可信 HTTPS 请求 PASS；阅读小结、联网状态实时显示、请求期间翻页及网络变化期间阅读协同 NOT_TESTED；长期压力 SKIP；真实绑定 BLOCKED_BY_BACKEND。
- H12-PRE `6569649`：核心解码、缩放、占位、取消、释放和 PSRAM 诊断 PASS；屏幕显示、真实 HTTPS、产品 UI 接入和组合负载 NOT_TESTED。
- H12-PRE2 `a3e0bf0`：烧录启动、本地阅读、Wi-Fi/SNTP、正常 HTTPS 第 5/6 页图片链路 PASS；普通切页取消与关闭媒体恢复 PARTIAL；指定页 4 秒慢 body 流中取消、404 缺图、音频互斥 NOT_TESTED；屏幕错位及闪烁 OBSERVED；长期压力 SKIP。正式授权与在线联调 BLOCKED_BY_BACKEND。

合并后的 `integration/hw-demo`（含 `#124` 与 `#125`）尚未重新构建这三套镜像。产品 UI 的固件源码与 `86c2d27` 一致（合并只新增了未被引用的 H12 组件）。`204d288` 不是 `#98` 合并提交 `267e200` 的祖先（其包含 `#98` 分支头 `1bd4be6`），也不含 `#124` 组件；集成分支还包含后续组合启动入口改动，建议对合并基线做一次按需重建和 I05–I07 冒烟复测后再作为发布候选。

## 遗留问题登记（2026-12-01）

本轮只登记，不开发修复。

| 级别 | 问题 | 影响与后续 |
| --- | --- | --- |
| P1 | 组合固件正常使用距离录音音量偏低 | 需优化麦克风增益、输入通道和听感；当前仅近距离可听 |
| P1 | 产品 UI 联网时内部堆最低 29,388 B、DMA 堆最低 21,600 B | 图片解码与 AI 语音接入前需控制并发资源占用 |
| P1 | H12-PRE 未接入产品 UI，也未做真实 HTTPS 图片传输 | 正式 H12 依赖 H09/H10 与 API-024 权限评审 |
| P1 | H12-PRE2 联网媒体期间出现屏幕错位/闪烁 | 关闭媒体后负责人反馈恢复；根因未确认；暂不修改 LCD PCLK、Bounce Buffer，需定向复测 |
| P2 | 产品 UI 联网状态实时更新及联网期间翻页未单独确认 | 需定向复测 |
| P2 | 组合固件异常断网降级未专项验证 | 需按 H08 断网流程补测 |
| P2 | TLS 证书失败时 `cert_flags` 诊断信息不完整 | 诊断字段不足，不影响已记录的证书拒绝结论 |
| P2 | I2C 上拉电阻警告仍存在 | 目前未观察到初始化失败，保留观察 |
| P2 | 产品 UI 可继续美化 | 增强知芽角色表现及儿童交互亲和力 |

## 索引

- H06 [PR #98](https://github.com/MumLauds/202610-zhiya/pull/98) · [设计](h06-reader-design.md) · [构建与实板指南](h06-bringup.md)
- H07 [PR #93](https://github.com/MumLauds/202610-zhiya/pull/93) · [设计](https://github.com/MumLauds/202610-zhiya/blob/feat/hw-audio/hardware/docs/audio-design.md) · [构建与实板指南](https://github.com/MumLauds/202610-zhiya/blob/feat/hw-audio/hardware/docs/audio-bringup.md)
- H08 [PR #99](https://github.com/MumLauds/202610-zhiya/pull/99) · [设计](https://github.com/MumLauds/202610-zhiya/blob/feat/hw-network/hardware/docs/h08-network-design.md) · [构建与实板指南](https://github.com/MumLauds/202610-zhiya/blob/feat/hw-network/hardware/docs/h08-bringup.md)
- 产品化 UI [PR #125](https://github.com/MumLauds/202610-zhiya/pull/125) · [界面规格与验收](product-ui.md)
- H12-PRE [PR #124](https://github.com/MumLauds/202610-zhiya/pull/124) · [有界媒体预开发与诊断](h12-media-predevelopment.md)
- H12-PRE2 [PR #136](https://github.com/MumLauds/202610-zhiya/pull/136) · [Mock HTTPS 媒体接入与验收](h12-media-integration.md)


## 2026-12-02 补充实板验收与收尾判断（固件 a3e0bf0）

重新插板后启动 ELF 前缀 `39227257d`，H01/H02、Wi-Fi、SNTP 正常（RSSI -45 dBm）。未重新烧录。正常 HTTPS 成功复测期间负责人确认无闪烁或错位；历史异常保留，根因未定，不修改 LCD 驱动。

| 场景 | 实测 | 结论 |
|---|---|---|
| 第1页 4 s 慢 body（两次） | HTTP 200，received=1024/declared=23734，elapsed=2984 ms，budget=2974/2975 ms，status=11，media_error=3；UI state=3 error=3 | 超时退出 PASS，不是期限内主动取消 |
| 慢故障后第2/3页 | 完整 24803/33827 B，ready 1831/1981/1861 ms | PASS |
| 第4/5/6页 | 完整 32375/31840/33842 B，ready 1861/1661/2241 ms | PASS |
| 第1页缺图 | HTTP 404，status=19，bytes=0，elapsed=1305 ms，UI state=3 error=6 | PASS |
| 缺图后第2页 | HTTP 200，24803 B 完整，ready 1791 ms | PASS |
| 快速切页 | 第5/4/2页 status=11、media_error=4、http=0，之后第1页404及第2页成功 | 普通取消与恢复有证据；部分正文后主动取消仍 PARTIAL |
| 录放、资源互斥、释放后网络恢复、media off 后本地图 | 负责人对整组操作反馈“都正常”，未提交逐条串口结果 | 现场反馈 PASS；RESOURCE/attempts=0 等详细断言未独立核验 |

新一轮成功页覆盖第2–6页；第1页仍无新版正常网络成功独立日志（故障测试有意失败）。网络 owner 栈余量 2796 B；联网初始 PSRAM free/min/largest 7616520/7616280/7602176 B，internal 83155/48988/31744 B，DMA 75367/41200/31744 B，sys_evt low water 1604 B。最终请求结束后的 status 未提供，不证明长期内存趋势。长期压力 SKIP。

轻量课程验收结论：核心 Mock 功能通过，建议在负责人接受主动流中取消证据不足、现场反馈级音频互斥及历史显示异常未定根因等残余风险后合并；不宣称全矩阵通过。正式媒体授权及在线阅读仍 BLOCKED_BY_BACKEND/H11。固件证据仅对应 a3e0bf0；后续文档提交不改变固件。保持 Draft，未合并。
