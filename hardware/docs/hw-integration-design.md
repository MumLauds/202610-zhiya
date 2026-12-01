# H06–H08 基础固件集成设计

## 来源与 Git 策略

集成分支 `integration/hw-demo` 从 `cd9640aa6b62d7ac46c4649059f62b6db2bcd854` 建立。按 H06、H07、H08 顺序保留源提交和父提交关系。H09 草案 `c088338f2dd956305c51059c4a77bc6538acd70b` 仅供对照。

| 来源 | HEAD | 原基线 |
| --- | --- | --- |
| [H06 #98](https://github.com/MumLauds/202610-zhiya/pull/98) | `72144c49dcf7b44a89c434f951395ea1bbb8a63f` | `48844b2` |
| [H07 #93](https://github.com/MumLauds/202610-zhiya/pull/93) | `ab46d41390c406d1fccc7f0a7f0404acb428758d` | `a0ce8c2` |
| [H08 #99](https://github.com/MumLauds/202610-zhiya/pull/99) | `0a3ec8404ba80bd41894874ee24b21941989fe2d` | `48844b2` |

使用独立临时 Git 对象库依次模拟合入。H06 成功，H07 在 `hardware/README.md`、`firmware/main/CMakeLists.txt` 和 `firmware/main/app_main.c` 冲突。为这三处各用一侧作为模拟占位，两套候选树继续合入 H08 都成功。正式解决方案保留两项文档说明、按模式选择源与组件，并提取 `zhiya_board_boot()`。模拟和实际集成树的变化限于 `hardware/`。

若保留原 PR，建议按 H06、H07、H08 顺序评审合并，然后在最新 main 上重放集成特有变更并重跑矩阵。若团队批准由集成 PR 替代三个源 PR，先约定源 PR 的处置并完成实板验收。两条路径都需要硬件负责人和团队审查。

## 启动与构建模式

- `zhiya_board_boot()` 核对芯片、Flash 和 PSRAM，保留复位日志。每个入口调用一次 BSP。自检或 BSP 失败会中止应用工作。H08 直接链接共用的 `board_boot.c`，并检查返回状态。
- 主工程在 IDF 组件发现前解析 CMake 模式，按模式选取依赖、源码、资源和入口。H02 仅启动基线 UI。H06 不选入音频和网络。H07 保留 H02 标题字体、音频增益和功放保护。H08 入口保留独立工程及旧串口命令。
- H06 与独立 H07 在 LVGL 锁内只发布 worker 的队列或同步对象，避免 UI 定时器抢先读到部分初始化状态。JPEG 解码、音频 IO 和等待 worker 退出都在锁外。
- 主工程按模式复制已提交的 LVGL 或 LVGL+codec 锁到各自 build，H08 复制其独立锁。构建拒绝组件管理器改变锁。矩阵为每个模式提取独立源码快照，隔离 SDK 配置、托管组件和生成数据。
- H06 依赖 H03 JPEG 清单、H05 fixture 和打包器 `inputs.txt`。保留 SOF0、尺寸和哈希校验及原字体许可。资源随应用嵌入，factory 继续使用 4 MiB。

## 组合演示

- `DEMO_COMBINED` 使用原 H06 单本真实资源和状态机。每个页面保留 DEMO 标记，离线仍可从欢迎页完整读完《小狐狸的雨伞》。原朗读、提问的未就绪状态保持原样。
- USB Serial/JTAG 命令与触屏分开。音频 owner 只在手工输入 `audio init` 时创建。它串行持有 H07 API，GPIO、I²C 和功放沿用既有 BSP。页面切换只发布 generation，owner 丢弃过期操作，取消旧录放并释放组件及录音。释放失败时额外发出一次强制关功放请求，日志保留原失败。测试音没有正文含义。录音由操作者主动开始，采用本机采集、停止、回放、清除。
- 组合网络任务懒启动，`join` 之前无 Wi-Fi 和 HTTP owner。没有内嵌测试 CA 时，`join` 在串口提示并返回。只允许经该 CA 验证的 RFC 1918 IPv4 HTTPS Mock `shelf` / `detail` GET，状态独立输出。可用 `H08_SLOW` 验证等待期间翻页。正式会话、业务写入和用户凭证均未开放。H08 独立诊断保留原测试命令和 Mock 写入故障用例。
- JPEG、录放和网络任务都在 LVGL 任务之外。音频 owner 在单独任务等待释放，控制队列满时拒绝新操作。HTTP 结果按请求编号配对，使用现有取消和 leave/rejoin 语义，回复仅输出 DTO 摘要。读取失败、取消及过期结果不改变阅读器的活动页或资源。

## 预算和实测

| 对象 | 源码预算 |
| --- | ---: |
| H02 RGB565 扫描帧缓冲 | 768,000 B PSRAM |
| H02 RGB bounce / LVGL 绘制 | 各 32,000 B |
| H06 图片批次，含正在显示、待取和解码中 | 合计至多 720,000 B PSRAM |
| H06 解码工作区 / worker 栈 | 8 KiB / 4 KiB |
| H07 最长 15 秒录音 | 480,000 B PSRAM |
| H07 I²S DMA / worker 栈 | 5,120 B / 6 KiB |
| H08 JSON 响应 | 32,769 B PSRAM，含结尾零字节 |
| H08 HTTP / DNS 任务栈 | 12 KiB / 4 KiB |
| H08_DIAG 与 DEMO_COMBINED 的系统事件任务 | 配置 4096 B，当前 SDK 实际分配 4608 B |
| 组合诊断音频 owner 任务栈 | 4 KiB，首次显式初始化后分配 |

内部 DMA 堆属于内部堆。实际空闲、最低水位、最大连续块、任务栈、JPEG 解码与 TLS 请求时延，分别在启动、翻页、录放、入网、握手、并发和释放后采样。板上峰值及长期趋势须由串口实测。

## 软件边界与交接

- H09/H10/H11 沿用正式模式默认拒绝和设备凭证接缝。当前 Web 家长 Cookie、CSRF、儿童 grant 与逐档案芽芽 2.0 授权有各自的服务端校验。端侧分开保存绘本、版本、版本号、阅读会话、revision 和页码。H06 离线上一页沿用本地历史。
- H12 继续使用有界 stream 接口。H06 用本地 Baseline JPEG，Web API-024 可根据实际资源返回不同媒体类型，客户端须按 Content-Type 判断。
- H13 复用半双工 16 kHz 单声道 PCM16。外部样本需在任务消费完成前保持有效。录音安全读取、弱语音增益复核和 TTS 待独立任务。
- H14 使用构建矩阵与 I01–I08 作为前置证据，继续执行全产品验收。
