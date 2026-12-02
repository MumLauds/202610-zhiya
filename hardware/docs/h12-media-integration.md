# H12-PRE2 Mock HTTPS 媒体接入（验收归档）

基线 `976cba1`。PRE2-01 增加 H08 可选响应头 gate；PRE2-02 新增独立适配器、白名单生成器和 opt-in HTTPS Lab。PRE2-03 增加独立构建开关、H08 单 owner 调度和阅读页接入。默认产品 UI、H05/H08 服务不变。2026-12-02 已完成定向主机回归、`DEMO_H12_MEDIA` 构建和核心实板复测；状态为 **HOST PASS / BUILD PASS / 核心 BOARD PASS**，其余实板项按 PARTIAL / NOT_TESTED / SKIP 分列。正式 H12 仍为 `BLOCKED_BY_BACKEND`。

- 仅接受现有 `demo_mock_origin_allowed` 判定的私网 IPv4 HTTPS origin，必须提供测试 CA。禁止正式授权、任意 URL、重定向、HTTP fallback。
- 固件与 Lab 使用同一 `pack_media_https.py` 生成 featured 绘本页图及两种封面白名单，路径为 `/__h12_mock/v1/assets/{version}/{page}/{id}/{role}`。Lab 只查内存中的精确路径字典，不按请求路径读文件。
- H08 先检查头，再调用 H12 sink；仅 200、标准化后精确 image/jpeg、已知 1～65536 B；不接受 Transfer-Encoding 或非 identity Content-Encoding。原 JSON 32 KiB 上限不变。
- 原独立 H12-PRE 默认期限为排队起 1500 ms；本次实板证据后 Mock HTTPS 候选期限改为 3000 ms，适配器使用剩余预算；H08 stream 不自动重试。H12 校验 JPEG、解码、代次发布和租约仍由原组件负责。
- 适配器和 media_pre_worker_step 在 H08 唯一网络 owner 上运行，原 JSON 队列优先。LVGL 只提交当前页、轮询状态、持有像素租约，切换场景先取消，再清理对象、drop cache、释放租约。H06/H12 共用非阻塞解码 gate，H06 工作任务等待（不阻塞 LVGL），H12 owner 仅在 gate 空闲时推进；尚待验证组合资源与时序。
- 先只使用一像素槽，不做预加载；网络/音频排他已接线，内存复测留 PRE2-06。

## 本地验证入口

以下命令为复现入口；2026-12-02 在 Windows 主机按四组定向测试执行，结果见文末“a3e0bf0 验收归档”。

```powershell
python hardware/tests/media/test_media_https.py
python hardware/tests/network/test_network.py --idf D:/zhiya-h01-idf-proxy
python hardware/tools/pack_media_https.py --out <独立输出目录>
```

在可信测试 CA、同一私网 IP 和有效 SAN 的前提下，Lab 启动参数追加 `--h12-media`。默认 Lab 不提供媒体路由，且禁止无 TLS 启用。测试故障头仅在 Mock 路由使用 H12_MISSING、H12_SLOW、H12_BAD_MIME、H12_OVERSIZE、H12_TRUNCATED。设备默认不发送故障头。

正式 H12 仍为 BLOCKED_BY_BACKEND；真实授权、正式 URL、在线会话均未实现；Mock UI 代码已接线并完成第 5/6 页实板显示，正式授权与在线阅读联调仍不在本轮范围。

## PRE2-03 可选产品 UI 构建

在原 DEMO_COMBINED + ZHIYA_PRODUCT_UI=ON 的独立 build / sdkconfig 上增加 `-D ZHIYA_H12_MOCK_MEDIA=ON`，要求显式提供 H08 测试 CA。默认 OFF，主机产品预览不启用此宏。Lab 启动后串口 join，等 clock=SYNCED，再执行 `media https://私网IP:8766`，进入阅读页或翻页。仅内页走 HTTPS；书架和封面仍为 Flash，正文仍为本地 Mock 绘本，不表示在线会话。首次启用的 origin 固定至重启。media off 在 LVGL 锁下禁用并清空代次，下一次页面导航恢复本地图片；已经显示的公开 Mock 图片租约保留至导航，不会被当作私有数据。cancel 清空媒体代次，leave 禁用媒体。失败保留正文和占位，下一次导航可重新请求。单槽、不预加载。

H08 owner 每约20ms空闲轮询 H12，旧 JSON 任务可能占满 3000ms 排队预算，超时则占位，不重试。H06 和 H12 不并行使用 ROM 解码器。PRE2-04/05 增加取消与资源互斥代码；已完成实际构建和核心实板复测，但指定页流中取消、404 降级、音频互斥等仍按文末状态表保留。保持 Draft。

## PRE2-04/05 取消和资源占用

- media off 在 LVGL 锁下使 H12 当前代次失效，重新启用不会恢复旧任务；锁忙时命令报告重试。翻页仍先取消、删除 LVGL 对象、drop cache、释放租约，再提交新页。cancel 清空当前媒体，leave 禁用。已显示的公开 Mock 图片留到下次导航才移除，不作为正式私有数据撤销机制。
- 新模式启用时，原子 resource gate 在 H08 JSON、H12 worker 与 H07 音频生命周期之间排他。音频从 init 前持有至 release/join 后，包含录音、回放及缓存。若网络占用，串口 audio init 返回 INVALID_STATE，触摸录音进入可重试错误；不排队延迟录制。音频占用时 JSON 返回 RESOURCE（attempts=0），H12 等待剩余总期限，超时占位；翻页自动释放旧音频。
- 资源门限覆盖 TLS/下载/解码与音频驱动生命周期，不保证 Wi-Fi 后台任务与音频完全无并发；H06 Flash 解码仍独立，与 H12 ROM 解码互斥。暂无实板数据支持新增固定堆阈值；需记录内部堆、DMA、PSRAM 与网络 owner 栈余量。
- 新增 gate 和 owner bridge 主机测试；gate 独立测试已通过，owner bridge 已由 `test_media_https.py` 覆盖。正式授权和私有媒体撤销仍不在范围内。

H08 的空闲轮询仅在 H12 show/clear/release 的 wake 标志置位时尝试资源门，争用失败保留标志供后续轮询；不在无任务时抢占音频资源。

## PRE2-06 构建与轻量验收准备

新增构建脚本模式 `DEMO_H12_MEDIA`，默认构建矩阵不变。使用独立输出路径，确保已检出 PR #136 的明确最新提交且 hardware 工作区干净：

```powershell
python hardware/tests/integration/test_modes.py
python hardware/tests/media/test_media_https.py
python hardware/tests/network/test_network.py --idf $env:IDF_PATH
# 用实际 LVGL 9.2.0 目录执行原 H12 回归
python hardware/tests/media/test_media.py --lvgl <LVGL目录>
.\hardware\tools\build-integration.ps1 -Mode DEMO_H12_MEDIA -Out <新目录> -DemoCa <公开CA路径> -Jobs 4
```

新增模式核对组件 media_player、产品开关和 H12 开关，并记录白名单头及输入哈希。2026-12-02 已在 Windows/ESP-IDF v5.5.5 完成实际构建；下方保留复现命令，本轮不重复构建。

轻量实板检查：本轮已执行启动、本地阅读、join/status、正常 HTTPS 第 5/6 页图片加载和屏幕显示；快速切页出现两次切页取消，随后请求恢复；media off 后恢复本地阅读。指定页 4 秒慢 body 流中取消、404 缺图降级、音频互斥及长期压力未执行。使用 `--h12-media --h12-fault H12_MISSING` 或 `H12_SLOW` 重启同地址 Lab 的步骤保留为后续复测入口；不继续放宽 3000 ms，不做长期压力。

### 已执行的有限主机证据

2026-12-01：在 ChatGPT Linux 容器按 GitHub 文件内容恢复 `demo_resource_gate.h`、`demo_resource_gate.c`、`resource_gate_test.c`，git hash-object 分别与 PR HEAD a8cbc49 的 blob 2f3e5572909f4761fde50f307643f417b0f21d5b、cc73484b301d3bc4536eb78f98cb323c49210ea9、f327eec005f32bca06cb19f856acc2ea8ffbc9f1 完全一致。gcc -std=c11 -Wall -Wextra -Werror 编译并运行，输出 PASS resource gate single owner, fail-fast contention, wrong-owner release and recovery。此为单线程门状态机测试，不代表多任务时序、TLS、完整主机回归或实板验证。容器 git ls-remote 因 GitHub DNS 无法解析失败，完整工程需本地执行。

## 自审 P1 修正

- 每次显式 join 在收完 SSID/密码后、调用 start_network / device_wifi_join 前尝试 NETWORK 资源门，忙时拒绝；退出时释放门并沿用凭据清零路径。覆盖同步 Wi-Fi/任务初始化，不声称覆盖后续异步 DHCP/SNTP 或后台自动重连。使用者仍应先 join 并等待 SYNCED，再进行录音。旧默认模式不受影响。
- [H12 NET] 记录白名单版本/页/素材 ID、H08 status/cause、HTTP、已接收/声明字节、elapsed_ms、剩余预算、attempts、SDK/TLS/证书 flags、sink error。status/cause 为 device_status_t 数字，media_error 为 media_pre_error_t 数字，0 表示 OK；证书 flags 为 0 不单独证明证书有效。H12 owner step_ms 是完整 worker step 耗时（含回收、网络、解码），UI ready 延迟包含排队；不是单独 decode_ms，不记录 URL/正文/凭据。H08 某些前置拒绝的 elapsed_ms=0。
- --h12-fault-page N 将 CLI 故障限定为白名单中指定内页。--h12-media --h12-fault H12_SLOW_BODY --h12-fault-page 1 先发 1024 B（或不足时小于整图），打印 partial 标记再等待 4 s（原为 2 s）。第 2 页仍正常。主机新增中断旧 TLS 响应、读取下一页完整字节的测试；设备端需在 partial 标记后翻页、检查旧页取消日志与第 2 页图，等待旧服务端延迟结束确认无旧图覆盖。若 TLS 在 partial 前已超时，本次不能判定流中取消 PASS，应调整测试环境并重试，不继续放宽 3000 ms。无需压力测试。
- P2 解码锁范围及单槽延迟回收暂保留，待实板数据后决定是否优化。

补充回归：H08 transport 主机 fake 在首块含响应头及 1 B body 后取消，断言 attempts=1、已接收1 B、连接关闭；再发新请求并验证完整3 B及回调计数。Lab 测试用 Event 固定旧页停顿，要求下一页在解除旧页停顿前完成，并检查故障仅触发一次。本轮 `test_media_https` 与 `test_network` 的实际 PASS 已覆盖相应主机用例，但不能代替实板 LVGL 代次测试。

## PRE2-06 首轮实板失败与有界期限修复

实测固件：`04c036e549b0de8a113f7f8463b53fb128072999`（本地报告 185 项主机 PASS、两个构建 PASS，BIN 1767584 B，报告 SHA256 137d16cf5999419ee69ecde73cceb07b558160c084c7f7e3263befc37a58546d，启动 ELF 前缀 8ce01ede8；烧录三个文件 write hash verified，完整烧录前 SHA 对比未提供）。ESP32-S3 rev0.2、8 MiB PSRAM、16 MiB Flash、H01/H02 正常；离线阅读用户确认正常。

| 页 | HTTP | declared/received B | network ms | request budget ms | H08 status | owner step ms | UI |
|---|---|---|---|---|---|---|---|
| 1 | 200 | 23734/23734 | 1443 | 1493 | 0 OK | 1493 | FAILED/TIMEOUT |
| 2 | 200 | 24803/0 | 1496 | 1483 | 11 CANCELED | 1499 | FAILED/TIMEOUT |
| 3 | 200 | 33827/0 | 1485 | 1474 | 11 CANCELED | 1488 | FAILED/TIMEOUT |

第1页完整接收后未在总期限内发布；第2/3页在媒体超时后取消，非404。无报告 TLS/SDK 错误，不能由此断言所有网络延迟来源；没有独立解码耗时。第3页照片确认正文/页码保留并显示图片暂不可用。RSSI -23、clock SYNCED、retries=0；采样 PSRAM free 7616520/min 6890532/largest 7340032，internal 82575/40664/31744，DMA 74787/32876/31744；H12 owner stack_free 2936、sys_evt low water 1600。历史最低包含其他操作，不归因于单次图片请求。media off 后第4页本地 JPEG ready 351ms（日志）；未做长期泄漏判断。

首轮 BOARD：启动 PASS，离线阅读 PASS（用户确认），正常网络图 FAIL，超时占位 PASS，关闭媒体恢复 Flash 路径 PASS（日志），指定页流中取消/404恢复/音频互斥 NOT_TESTED。

用户同意针对该失败修改期限。media_pre_config_t 新增不可变 timeout_ms，零值保持 1500 ms，超过 3000 ms 拒绝创建。Mock product_media 显式配置 3000 ms；适配器请求最多 3000 ms 且不超过剩余预算，H08 自身连接/请求上限不变。所有 UI 轮询、worker 检查、剩余预算和锁内发布均使用同一实例期限。禁止重试/HTTP 降级，64 KiB、单槽、无预取、安全校验不变。仅 H12 慢故障延迟改为 4 s（H08 故障不变）。默认 H12-PRE 诊断及正式协议期限不改。资源门可能因候选期限延长而延长占用，保留忙时拒绝，实板检查。

新增默认/自定义期限边界、排队扣减、流中超时、取消后新代次、超上限拒绝、适配器 2500/3000/3500 ms 剩余预算和 Mock 延迟回归。2026-12-02 已完成新版定向主机回归、`DEMO_H12_MEDIA` 构建和核心实板复测，详见下节；此前 185 项 PASS 仅适用于 04c036e。保持 Draft、不合并、不做压力测试。

## PRE2-06 a3e0bf0 验收归档（2026-12-02）

归档固件为提交 `a3e0bf0dc2b49d35f95d62dbb10110297c5e0280`。构建目录为 `D:\zhiya-hardware-workspace\temp\h12-media-timeout-20261202-0001\DEMO_H12_MEDIA\build`，BIN 1,767,600 B，SHA-256 `88ddb2be40aa2ef3de2e7bb192122456a699728ee4f91b597f60d98292650e5c`；ELF 14,445,808 B，SHA-256 `39227257dd3f8600f6ac693fb46bd3f5851e2f78215da955c40f7a907bba86b3`；测试 CA 607 B，SHA-256 `4871074742ead39a234e8307f1e71f70364b82bf55ed47361ca5fc42a3a29a09`。烧录记录为 COM5、ESP32-S3 rev0.2、Bootloader 22,288 B、App 1,767,600 B、Partition table 3,072 B，三个文件均出现 `Hash of data verified`，启动 ELF SHA256 前缀 `39227257d`；ESP-IDF v5.5.5、16 MB Flash、8 MB PSRAM 自检通过，H01/H02 正常，LCD 800×480 RGB565、GT911 0x5D、LVGL 9.2.0。**完整烧录前 SHA-256 对比输出未提供**；本文件记录的构建哈希和 Flash 写入校验，不能写成已经取得完整烧录前哈希核对证据。

### 主机与构建证据

| 测试组 | 用例组成 | 结果 |
|---|---:|---|
| `test_media_https.py` | 2 Python + 3 C PASS | PASS，exit 0 |
| `test_media.py --lvgl ...` | 5 Python + 6 C PASS | PASS，exit 0 |
| `test_network.py --idf ...` | 7 Python + 15 C PASS | PASS，exit 0 |
| `test_modes.py` | 13 Python | PASS，exit 0 |

合计 27 项 Python 用例和 24 个 C 宿主 PASS 段；`DEMO_H12_MEDIA` 构建 PASS。旧版 04c036e 的 185 项主机测试证据继续保留，但不能直接算作新版完整回归结果；本轮未重复全部 185 项，也未做长期压力测试。

### 实板验收状态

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
| 屏幕错位及闪烁 | OBSERVED，根因待确认 | 联网媒体期间出现；关闭媒体后负责人反馈恢复；最终成功加载后是否完全无闪烁尚未明确确认 |
| 关闭媒体后的恢复 | PARTIAL | 旧版有明确 Flash ready 日志；新版主要依据负责人反馈，未单独保留 ready 日志 |
| 长期压力测试 | SKIP | 按轻量化验收标准省略 |

核心功能验收成功，不等于全部实板验收项目通过。正式 H12 媒体授权与真实在线阅读联调继续等待 H10-A、H11 及正式协议接入，仍为 `BLOCKED_BY_BACKEND`。

### 正常 HTTPS 成功日志

| 页面 | HTTP | 接收/声明 B | elapsed_ms | budget_ms | attempts | UI ready |
|---|---:|---:|---:|---:|---:|---:|
| 6 | 200 | 33,842/33,842 | 2,043 | 2,986 | 1 | 2,301 ms |
| 5 | 200 | 31,840/31,840 | 1,711 | 2,984 | 1 | 1,991 ms |
| 6 | 200 | 33,842/33,842 | 1,615 | 1,874 | 1 | 3,021 ms |

三次请求均为 `status=0 cause=0 http=200 tls=0 cert_flags=0x0 media_error=0 attempts=1`，确认为单次尝试；下载、JPEG 解码、像素发布及 LVGL 显示链路已在实板运行。最后一次 UI ready 3,021 ms 包含 UI 刷新等待，不能单凭此值判定媒体核心违反 3000 ms 发布期限，也不能宣称所有期限边界均已实测。第 1～3 页尚无网络图片成功显示的独立日志。

两次 `status=11 cause=11 http=0 bytes=0` 发生在第 4、5 页切页过程中，均在收到 HTTP 正文之前取消；后续第 5、6 页请求正常完成。这两次只能计入“普通切页取消与后续恢复 PARTIAL”，不能作为指定页部分 body 后取消的验收结果。

### 中间故障与屏幕异常

首次新版网络媒体测试出现 `mbedtls_ssl_handshake returned -0x004E`，`status=8 cause=8 http=0 bytes=0 elapsed_ms=414 budget_ms=2976 tls=78`。电脑端 `curl` 随后确认 Mock 不可达：`HTTP=000 bytes=0`。重新启动 Mock 后，Windows Schannel 报告本地测试证书吊销状态未知；仅在电脑端诊断命令使用 `--ssl-no-revoke`，保留 CA 与服务端身份校验，得到 `HTTP=200 bytes=23734 time=0.035521s`。未修改设备 TLS 配置，未关闭设备证书验证。该 PC 端诊断参数不代表设备 TLS 策略。

同一阶段观察到屏幕闪烁及画面错位。项目负责人反馈关闭媒体后不再错位和闪烁，`leave` 后恢复正常。屏幕漂移的具体根因尚未确定；本轮不修改 LCD PCLK、Bounce Buffer 或其他驱动配置，也不宣称闪烁问题已彻底修复。

### 内存采样

新版启动后：PSRAM free 7,616,636 B；Internal free 170,055 B；DMA free 162,267 B；Internal largest 94,208 B。成功复测前、Wi-Fi 已连接时：RSSI=-22 dBm；clock=SYNCED；retries=0；sys_evt stack low water 1,604 B；PSRAM free 7,374,852 B、min 7,374,612 B、largest 7,340,032 B；Internal free 82,663 B、min 46,408 B、largest 31,744 B；DMA free 74,875 B、min 38,620 B、largest 31,744 B；成功媒体任务栈余量 2,796 B。

上述采样发生在成功媒体请求之前，不能冒充成功请求后的回收证据，也不能据此证明不存在内存泄漏。长期压力测试为 SKIP。

### 归档边界

本轮状态为 **HOST PASS / BUILD PASS / 核心 BOARD PASS**；普通切页取消与关闭媒体恢复为 PARTIAL，指定页 4 秒流中取消、404 缺图、音频互斥为 NOT_TESTED，屏幕错位及闪烁为 OBSERVED，长期压力为 SKIP。归档提交仅修改文档，不修改固件源码、不重新构建、不自动烧录、不合并 PR、不强制推送、不继续放宽 3000 ms。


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
