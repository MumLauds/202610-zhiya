# H13-PRE 设备语音交互设计与验收计划 v0.1

日期：2026-12-02。状态：DESIGN_DRAFT / BLOCKED_BY_H10_B / BLOCKED_BY_H11_INT。本文仅设计，不授权真实录音上传、付费调用、正式路由或生产发布。H09-12/13、H09-11 Agent 出站部分仍未获批准；批准记录：[H09 #100](https://github.com/MumLauds/202610-zhiya/pull/100#issuecomment-7311457518)。所有 B 参数沿用候选或明确标为本设计建议，不替代审批。

## 1. 基线和已核实缺口

硬件 integration/hw-demo：`506caccd49efa98fdfbf019602639346e32de5b1`（#136 已合并）；后端 main：`b935d7383edbf979745ec83eaf3b995a4b37a2e1`；H11-PRE #144 审查快照 `917de053bfe4fe8774a892a088af495dcb330e50` 仍 Draft；H10-A #141 快照 `3e4029d591d38d151e18d8d7ce12d6d56196c370`，A2–A7 尚未完成最终合并审查。本设计不改上述分支，接线时重新 fetch、审查实际合同和代码。

| 来源（相对路径，除后端外均为硬件基线） | 实际能力与缺口 |
|---|---|
| [board_audio.h](../firmware/components/board_audio/include/board_audio.h)、[board_audio.c](../firmware/components/board_audio/board_audio.c) | 16 kHz/PCM16 单声道，8000–240000 样本，480000 B PSRAM 缓冲；公开接口有 record/stop/cancel/replay/clear/play_pcm/play_wav/wav_header，无安全录音导出接口。worker 退出清除有效录音并 free，release 等待队列和 worker_done（portMAX_DELAY）；播放输入需保持至 pending 清除且退出 PLAYING。 |
| [audio-design.md](audio-design.md)、[audio-bringup.md](audio-bringup.md) | I²S 单次 IO 最长40 ms，160帧；音频 worker 6144 B 栈、DMA 5120 B（不含描述符）；音量默认20%、上限40%；已完成本地录放实板核心验收，不代表上传通过。 |
| [demo_audio.c](../firmware/main/demo_audio.c)、[product_device.c](../firmware/main/product_device.c) | 现有音频 owner 持有生命周期；page generation 防过时命令；STARTING 可延迟提交录音，STOP 当前仅在 RECORDING 生效。按住说话必须另行处理提前松手/触摸丢失，不能直接把现有按钮映射为自动录音。 |
| [demo_resource_gate.c](../firmware/main/demo_resource_gate.c)、[h12-media-integration.md](h12-media-integration.md) | NETWORK/AUDIO 原子排他；音频 init 到 release/join 持门；H12 唯一网络 owner、单槽图像、Mock 3000 ms、64 KiB。录音或播放持续占门会挡住 H11 轮询，非简单加大缓冲可解。 |
| [device_api.h](../firmware/components/device_api/include/device_api.h)、[transport.c](../firmware/components/device_api/transport.c) | JSON POST 2048 B，JSON 响应32768 B，POST 硬编码 application/json；固定长度下载 gate 已有，上传流 source 尚无；send_bytes 在 TLS write 之前置 sent=true，适合保守判定未知；device_authorize_formal 返回 false。不能借用 Mock 或 Web 路由绕过。 |
| [H11-PRE session.c](https://github.com/MumLauds/202610-zhiya/blob/917de053bfe4fe8774a892a088af495dcb330e50/hardware/firmware/components/device_session/session.c) | 权威快照、3秒请求/轮询、8秒隐私截止、原键翻页恢复；只在 RAM，仍待真实协调任务/UI，#144 限流退避 P1 待修。H10-A 能力全 UNAVAILABLE，capabilityRevision=0；B 独立批准后才扩展。 |
| [Web voice.py](https://github.com/MumLauds/202610-zhiya/blob/b935d7383edbf979745ec83eaf3b995a4b37a2e1/backend/app/api/v1/voice.py#L77-L159) | Web Cookie/CSRF 语音接口，先限量读 multipart 再检查会话，调用前后 refresh；使用 UploadFile/spool 机制。设备 B 不可直接复用此路由/认证/临时文件策略。TTS 目前返回 Web /api/v1/media/，不属于设备媒体合同。 |
| [Web guidance.py](https://github.com/MumLauds/202610-zhiya/blob/b935d7383edbf979745ec83eaf3b995a4b37a2e1/backend/app/api/v1/guidance.py#L147-L303) | 现有 Web principal、request_executions、Agent 工作流及历史逻辑；设备必须独立 scope、来源、出站许可与持久付费收据，不能伪造家长 principal。 |
| [H09 合同](https://github.com/MumLauds/202610-zhiya/blob/b935d7383edbf979745ec83eaf3b995a4b37a2e1/docs/design/hardware-api-contract-draft.md) | B 的 ASK/ASR/TTS、付费查询、受控媒体、预算与恢复均是待批候选。Web 的 4 MiB/120秒、语音缓存、错误码不可当设备协议。 |

## 2. 首版产品交互（建议，未批准 B）

面向家长监督的共读。默认仅阅读和 A 阶段功能；B 按 ask/asr/tts 独立 capability 显示，不以本地开关假造 AVAILABLE。无权限按钮隐藏或灰显，提示家长处理。禁止常开麦、唤醒词、后台录音、自动提问、自动朗读、预取合成、连续对话、自由提问或任意文本 TTS。保留 H07 离线诊断，与线上授权及模拟成果隔离。

优先把两个批准后才开放的固定短题做成触控入口：『这一页发生了什么？』『故事里有谁？』。这可先测试 ASK 的业务链路，不必让 ASR 成为唯一输入方式。语音按钮采用按住开始、松手停止；录音开始须确认仍按住、同访页、许可有效；初始化失败或资源门忙直接提示稍后再试，不排队延迟录音。早松手/失去触摸/切页取消 STARTING 意图，迟到 init 完成立即收尾，绝不启动麦克风。录音显示真实状态与时长、取消入口；0.5 秒以下丢弃，不上传。初期短录音窗口由当前安全预算决定，不自动把录音上限从 H07 的15秒延伸到网络。松手只提交给本地待确认；家长确认发送识别，转写结果仅本机短时展示；低可信、空、非两句短题均不自动 ASK。高可信也必须显式确认允许的固定短题，不能任意修改后直接上传。ASK 完成后先读回权威 Assignment；仅当服务端允许当前访页的同代次合法来源，用户另点朗读才 TTS。TTS 可在有效授权、相同来源的受控音频仍可用时重播，禁止缓存失效自动合成。

## 3. 状态机与任务边界

```mermaid
stateDiagram-v2
    [*] --> Disabled
    Disabled --> Ready: 新合法快照且相关能力可用
    Ready --> Starting: 按住录音
    Starting --> Recording: 确认按压且音频就绪
    Recording --> Recorded: 松手/安全时限
    Recorded --> ASR: 家长确认且重新核权
    ASR --> Confirm: 合法转写
    Confirm --> ASK: 明确确认固定短题
    Ready --> ASK: 明确点击固定短题
    ASK --> Refresh: 合法事件回执
    Refresh --> Answer: 新快照和同访页来源复核
    Answer --> TTS: 明确点击朗读
    Ready --> TTS: 明确点击当前页朗读
    TTS --> Fetch: 合法受控引用
    Fetch --> Playing: 完整有效 WAV 并复核
    Playing --> Ready: 完成或取消
    ASR --> Unknown: 结果不明
    ASK --> Unknown: 结果不明
    TTS --> Unknown: 结果不明
    Unknown --> Ready: 只读核对及明确新操作条件
    Starting --> Disabled: 失效/取消
    Recording --> Disabled: 失效/取消
    Playing --> Disabled: 失效/取消
```

图仅展示主路径；所有状态均有统一失效/撤销/退后台/断线/换页/许可变化边，取消后不可由旧 callback 复活。普通取消且授权仍有效可回 Ready，但已派发的原键保留未知标志，不得自动重新派发。一次只允许一个语音业务操作；每次显式操作有本地 operation_id、pairing_generation、ticket_id、会话/书/版本、page/revision、capabilityRevision、本地 visit epoch（真实服务端访页标识由合同决定，不新增线上字段）、原键和 deadline。任何回调先比较身份、许可、代次、操作/访页、时限。ASK 自身造成 revision 增长不是普通翻页：先隐藏/刷新，只有获批回读语义证明仍是同次访页且来源可播，才可展示/播放对应结果；否则丢弃。不能用页码相同推断未离页再回。

协调任务串行决定动作与授权状态，独立 tick 不被 DNS/TLS、音频 IO、worker join、LVGL 资源清理或网络队列阻塞。UI 只消费脱敏状态和当前授权投影，不保留旧页面指针；优先清屏再绘制合法新快照。音频 owner 独占硬件与录音，网络 owner 独占 TLS；不增加第二个 HTTPS owner。取消走独立原子失效标记/通知，不依赖普通队列空位；音频 owner 负责及时静音、停录停播并确认、释放/清零；网络 owner 负责停止发送、关闭 TLS、确认缓冲不再借用；协调任务不得同步调用阻塞的 board_audio_release。销毁失败时维持禁止再用，尝试 PA off、记录脱敏错误并恢复到安全状态；物理功放失联不声称已静音。硬截止以实板清除图文及停止输出为验收，不以发出动作代替。

## 4. 关键时序与资源仲裁

```mermaid
sequenceDiagram
    participant U as 家长/设备 UI
    participant C as H11/H13协调任务
    participant A as H07音频owner
    participant N as H08网络owner
    participant B as 获批后H10-B
    U->>C: 明确按住
    C->>N: 优先取得合法Assignment（无资源竞争）
    N-->>C: 快照/剩余可见期限
    C->>A: 短窗口录音（持AUDIO）
    U->>C: 松手/确认
    C->>A: 停录、冻结有效PCM、释放硬件及门
    A-->>C: 归属明确的RAM录音
    C->>N: 重新Assignment/许可核对
    N-->>C: 同访页合法快照
    C->>N: 一次获准的ASR（持NETWORK）
    N->>B: 固定端点/原键/有界multipart
    B-->>N: 结果/未知
    N-->>C: 原票据和安全投影
    Note over C,N: 独立tick始终运行；到期取消并清除
    C->>N: Assignment与必要的原键只读查询
    N-->>C: 权威结果
    C-->>U: 合法转写，等待确认
```

H11 硬截止是最近有效 Assignment **发起时刻** +8秒与 token 到期取较早；健康链路撤销发现目标7秒。不能用音频、Wi-Fi、媒体成功或待确认结果续期。A 阶段已批准3秒轮询/3秒请求候选；未来 B 必须留出其预算。不能把一个8秒计时从录音结束重新算起，也不能把20秒供应商等待放在唯一 owner 上并宣称授权健康。

建议的保守第一版：录音/播放与网络严格排他，先确认最新 Assignment，取消/让出图片；短录音/短播放预算取“下一轮授权轮询必须让出时间、可见截止剩余时间减预留收尾/请求/UI预算、批准时长上限”最小值。建议从2秒左右合成音频验证，具体调度需测量后审批，不是固定可用2秒或保证10秒。剩余不足0.5秒则拒绝开始；收尾时限提前于可见截止。音频每次释放后先取得新合法 Assignment，校验原访页和能力再允许发送或播放。无法保证足够窗口时失败关闭，不默默暂停授权计时。长录音/播放可用性需在实测内存/DMA/屏幕基础上单独批准门粒度改造；不并行两套 TLS，不无证据取消资源门，不修改 LCD 参数。

长耗时供应商尤其是 ASR/ASK/TTS：现有 Web 语音供应商等待可达20秒（历史交接）且合同 B 是同步结果候选。单 owner + 3/3/7/8 秒可能无法稳定支撑。**P1 审批关口**：先测量短 Mock/隔离延迟，无法在 H11 调度窗口完成时必须安全取消、隐藏、按未知结果处理，绝不自动重发。如果确实需要异步接单/只读结果轮询来释放 owner，提交 H10-B 合同变更申请（状态/响应码/持久接单、权限、收据、退避、预算），不能自行新增202或改变现有201/200语义。未获批准时长操作保持 BLOCKED，不承诺完整语音链路。此处是设计风险，不是已复现故障。

## 5. 音频数据与内存方案

H07 现有单声道 PCM 数据每秒 32000 B。H09 B 候选为 0.5–10秒（16000–320000 B PCM，16044–320044 B 标准 WAV），384 KiB 文件防护上限、400 KiB multipart 总上限均待批；H07 本地仍支持15秒/480000 B，不改现有常量。首版建议独立参数且验证样本、实际字节、时长三者一致，超限拒绝整段而非上传截断；本地自动结束必须让用户确认有效录音。仅接受16 kHz mono PCM16 LE；不将回放增益处理擅自写入 ASR 原始数据，不录音落盘、不做 Base64 JSON。

| 内存对象 | 设计估算（非实测） | 生命周期 |
|---|---:|---|
| H07 录音分配（现有） | 480000 B PSRAM | AUDIO init/首次录音至 release |
| 10秒导出 PCM 上界 | 320000 B PSRAM | 停录后短时冻结；只一个传输槽 |
| WAV头 | 44 B | 按样本生成，无需整包复制 |
| multipart 头/字段与块 | 建议 <=2 KiB 元数据，1 KiB 块/暂存；待测 | 发送期间有界，分段计算总长度 |
| H12 当前 RGB565 像素 | 400×300×2=240000 B PSRAM | 当前访页单槽 |
| H12 正式 JPEG 候选 | <=262144 B | 仅有批准及测试时才分配，与音频调度互斥 |
| TTS PCM WAV | 候选 <=480044 B（现有 H07 15秒 PCM 480000 B 的兼容上界；须单独审批） | 完整验证后播放；短片、单槽，不与上传同时保留 |
| 音频 DMA | 5120 B + 描述符（内部） | AUDIO 生命周期 |
| TLS/JSON/RTOS/栈 | 未测，不能由 PSRAM 推算 | 网络 owner 和 H11 协调 |

第一版建议 bounded copy（由 audio worker 在确认已录制且无 pending/play 后拷到协调任务拥有的单槽 PSRAM），避免把内部录音裸指针送给网络；拷贝完成/校验后清除原始录音、release 并确认释放资源门。最坏瞬时仅录音+导出约800000 B（0.763 MiB，不含其他对象），释放音频后仅保留320000 B；可以优化为经审查的所有权转移，非本轮必要。若失效发生在拷贝、上传或播放借用期间，逻辑立即不可读/不可发送、取消并等待借用结束再清零并释放；禁止 use-after-free，禁止因先 free 而宣称隐私清除。擦除全部敏感有效范围及已写入临时缓冲，必要时清零整槽；断电不持久化。TTS PCM/WAV 由网络验证完整后转交 audio owner，播放 lease 结束才擦除。不能把未验证的网络字节直接交 I²S。

H12 实板联网初始 internal free 83155 B、min 48988 B、largest 31744 B，DMA free75367 B、min41200 B；PSRAM free7616520 B（2026-12-02 #136 补测，非 H13 峰值）。内部 DMA 是内部堆子集，不能相加；PSRAM充足不证明 TLS+音频并发安全。对照采样：启动、联网、录音前/中/后、冻结拷贝峰值、TLS上传/读取、播放、释放后的 free/min/largest、owner/协调栈水位、显示稳定和触控；只做少量正常/异常演示，不编造最低阈值或泄漏结论。若内存不足，取消操作并提示，先回归 H02/H07/H12，不加大 DMA 或 LCD 时钟。

## 6. 传输、接口与安全审批

仅列 H09 B 候选路径，未获批不得注册真实路由或派发。H10-A 的 capabilities 保持 UNAVAILABLE。

| 动作 | 候选请求与结果 | 约束 |
|---|---|---|
| ASR | POST /api/v1/devices/me/voice/transcriptions；multipart file/readingSessionId/pageNumber/revision，Idempotency-Key；200 text/status=RECOGNIZED/reliable | RAM 原音，授权及来源核对，识别不是 ASK；无自动重录或重发 |
| ASK | POST /api/v1/devices/me/questions；pageNumber/expectedRevision/clientEventId/inputText；201 interactionEventId/revision/status/outputText | 仅固定短题，经家长确认；GENERATED 且来源获准才候选可播；回执不是新快照 |
| TTS | POST /api/v1/devices/me/voice/syntheses；Idempotency-Key；仅 interactionEventId 或 readingSessionId/pageNumber/revision；201 audioUrl/expiresAt | 拒绝任意 text、preload、readReply、客户端声线/模型；仅同次访页及许可 |
| 音频 GET | /api/v1/devices/me/media/{resource_key} | 受控相对路径、固定 origin、Bearer/media:audio、正确 MIME/大小/PCM/WAV 校验、private/no-store/nosniff；不得自动重新合成 |
| 只读回执 | GET /api/v1/devices/me/paid-operations/{operation}，原 Idempotency-Key | 仅 ask/asr/tts；先 Assignment 再查同键；仅合法来源、同代次；不调用供应商 |

上传适配独立 opt-in 类型，不能提升全局 JSON 2048 B 或破坏旧 POST。已冻结源的长度明确、算术溢出检查，multipart 固定字段、严格十进制及边界；安全随机 boundary 或验证与内容无冲突；Content-Length 由 header+WAV+trailer 精确求和，固定长度分段读取，拒绝提前 EOF/超长/重复字段/注入，按单调绝对期限检查每个分块并支持取消。TLS write 前即保守标记可能已发送；不得自动重试付费 POST；安全验证包括固定域/端口/路径、可信 CA 和时钟、禁止重定向/跨域/明文、严格包络和 no-store；正式与测试 CA/Mock 分离。不得发送 Cookie 或把凭证/录音/转写/正文、原键、媒体引用写入日志。诊断只输出枚举、大小、耗时、脱敏计数。测试只用合成波形和合成身份；真实儿童数据、供应商留存、地域/出站、预算及成人试听须另行审批。

TTS 下载复用固定长度 stream gate，只接受经批准的规范 WAV，严格 RIFF chunk/长度/PCM 格式/采样率/声道/位深/样本范围/完整接收；拒绝不受控 URL、HTML、压缩音频、截断和超长。不自动拆分文本或多次合成来规避上限。WAV 最大长度和实际可播放时长待 H10-B/H13 验证批准，480044 B 不是获批传输上限。

## 7. 付费幂等及未知结果（H09 待批边界）

硬件只负责一次显式操作、原键、结果状态与只读恢复；服务器才是出站和费用权威。候选持久状态 RESERVED→DISPATCHED→SUCCEEDED/FAILED/UNKNOWN；发送前提交持久发送权并扣额，不能靠 Web 缓存/内存锁替代。按配对代次、适用出站代次、操作、原键、来源和访页绑定，原键异体冲突；Agent 稳定 call_id 关联权威账本，ASR/TTS 独立计量。取消可能已计费，不宣称 exactly-once 外部发送。

- 设备收到504、断线、TLS写后失败、取消或无法证明未送达，视为 UNKNOWN，禁止重发原 POST、自动新键或续跑；先新 Assignment，再原键只读查询，遵守 Retry-After；候选10秒最多3次查询（待批），无法核对时提示家长。404不是未发送证明。
- 409 REQUEST_IN_PROGRESS / 429 限流保留服务器重试下限；#144 的重连退避 P1 必须先解决。409 PAID_RESULT_UNAVAILABLE 不重新生成；成功但临时结果 null 提示不可用。
- 翻页纯写有限原键恢复与付费动作严格区分。即使收据显示 FAILED，也不自动创建新付费操作；必须家长明确触发且服务器来源/预算/未知阻断允许。401/过期/撤销擦除 RAM；重启丢原键后不补发，家长查看已提交记录或按获准流程人工核对。
- H09 B 候选预算为会话累计12、ASR4/ASK4/TTS6、家庭滚动小时40等，不在固件硬编码，不宣称已批准。后端开发线负责治理、持久账本、访问日志、恢复、取消及出站复核，H13 不绕过。

## 8. 开发拆分与进入关口

| 编号 | 可交付 | 当前状态/依赖 |
|---|---|---|
| H13-PRE-01 | 本设计、接口差异、验收矩阵 | DESIGN_DRAFT（本 PR） |
| H13-PRE-02 | 独立纯 C 状态机和可控时钟宿主测试 | DONE，见第 11 节 |
| H13-PRE-03 | WAV、分段 multipart 和单槽缓冲，使用合成 PCM 宿主验证 | DONE，见第 12 节 |
| H13-INT-01 | H11 + H08 + H07 协调/资源仲裁与授权截止实板 | H11-INT 验收及 H10-B 合同批准后 |
| H13-INT-02 | 固定短题 ASK / 受控 TTS（分项启用） | 对应 B 能力、持久收据、来源/计费审核通过 |
| H13-INT-03 | ASR 与家长确认，语音交互完整联调 | 对应许可与语音出站批准、上传安全测试 |
| H14 | 演示/交付矩阵，恢复离线与撤销演示 | 实板及后端实际验收 |

PRE 独立组件候选名 voice_session，宿主 tests/voice_session，独立 MOCK 诊断，实际命名遵循仓库。不添加生产模式或引用真实设备 endpoint；不抢占正在开发的 H11 分支。先完成状态机/格式的无副作用宿主验证，再评估是否需要独立 ESP 构建。B 未批准期间不开发真实适配器、付费账本或 Agent 出站。

## 9. 定向验收矩阵

当前全部为 NOT_RUN（设计），禁止以设计或宿主测试替代实板。轻量验收每个实板场景一次必要复测，不要求压力测试。

| ID | 验收 | 证据与通过标准 |
|---|---|---|
| V01 | 默认/未授权 | H10-A能力全关闭；零麦克风、零付费调用，离线阅读正常 |
| V02 | 按压、早松手/失触、初始化失败 | 可控事件序列；迟到 init 不录音，无排队潜在录音 |
| V03 | 0.49/0.5/10秒边界、有效样本数 | 合成 PCM/WAV 头与长度一致；过短/超批准限制拒绝，旧H07 15秒保持 |
| V04 | 导出、取消、释放、借用 | 模拟 worker/owner；无悬空指针、无双重 free，敏感有效区清零 |
| V05 | multipart 严格字节与截断 | 本地合成收端，长度等于实发；重复/非法字段、溢出、短读、取消拒绝 |
| V06 | TLS/HTTP | 错CA、超时、断网、错 MIME、绝对URL/3xx、坏包均安全拒绝；无付费 POST 重试 |
| V07 | ASR 低可信/非固定短题 | 无 ASK 派发；高可信仍等明确确认 |
| V08 | ASK 回执及并发翻页 | 不直接重绘；新 Assignment 及来源核对；旧代次/旧访页/迟到丢弃 |
| V09 | TTS 音频 | 正常 WAV 完整后播放；坏头/超长/截断/过期拒播；重复读取不合成 |
| V10 | 资源冲突 | 录放与 TLS 不重叠；释放/取消后恢复；图片占用不潜在录音 |
| V11 | 独立隐私截止 | 可控时钟及板上无回调/慢网络/录放占门；8秒硬截止清屏并停止录放写入，健康撤销目标7秒；记录实际端到端时刻 |
| V12 | 撤销/换页/许可变化 | UI 立即失效，停录停播、清缓存，迟到响应不能恢复；同页不同访次拒绝旧媒体 |
| V13 | 付费未知与收据 | 合成服务计数：一次派发，504/掉线/重启/404无自动重发或换键；只读核对零供应商调用 |
| V14 | 退避及大时值 | 429/409、合法 Retry-After、重连/前后台/到期；#144 修复后回归 |
| V15 | 内存/屏幕/触控 | 真实板各阶段采样，任务栈、DMA、PSRAM、触控与显示正常；录音/音频不落盘 |
| V16 | 恢复与回滚 | 新合法快照恢复；无离线私有数据；退出回公开 DEMO，不重置费用或旧授权 |

建议先运行新增纯 C 宿主测试，随后按修改范围复用 hardware/tests/audio/test_audio.py、network/test_network.py、session/test_session.py（#144 合并后）、media/test_media_https.py、integration/test_modes.py 和 H09 validate_examples.py。路径需实际基线验证，不强行重跑全后端。所有运行记录保留提交、命令、退出码、实际计数、build/ELF/BIN哈希；真板由负责人手动烧录，禁止自动上传/部署。正式测试用合成身份及成年人授权测试音，不收集儿童录音。

## 10. 本轮结论与待决

可以立即在独立环境进行纯 Mock 状态机和数据格式预开发；不应在 H11-INT 前接真实 owner 或改资源门。P1：长同步请求与8秒隐私窗、录放占门的时间预算、录音安全所有权、设备出站/费用治理；P2：TTS 兼容上限、短录音实际可用性、UI 文案及内存余量。待 H10-B 审批明确 ASR/ASK/TTS 分项、音频格式、超时及收据语义、语音许可与费用策略后再开发真实联调。设计没有编译、测试、实板、真实供应商调用或生产启用；没有修改任何功能源码。


## 11. H13-PRE-02 独立状态机交付（2026-12-02）

新增纯 C `hardware/firmware/components/voice_session/` 与 `hardware/tests/voice_session/`。不注册 ESP-IDF 组件、不连接 H07/H08/H11、无生产入口、无真实数据和供应商。协调器须串行调用，只接受 H11 新验收快照的单调序号及本地访页/能力代次；外部适配负责验证来源、明确用户确认、所有权、真实硬截止和先清再绘。状态机无私有正文/音频缓冲；驱动完成代表 owner 已停止借用且已擦除不再需要的数据。清理 ticket 未确认前禁止新操作。终态拒绝旧配对代次恢复。超时保守视为可能已派发，保留原键，仅允许最多3次、10秒候选窗内的只读核对，服从 Retry-After；不重发付费 POST。跨访页/能力代次丢弃旧键，服务端持久账本仍必须阻断未结算来源；本地退避采用保守全局下限，正式作用域待 H10-B 审批。已验证 ASK 同访页 revision+1 后需要独立来源确认，ASR 低可信不能自动 ASK，TTS 需完整有效 WAV 投影与新快照后才可请求播放。真正 PCM/WAV 校验、multipart、缓冲租约/清零、网络和实板仍 NOT_RUN。

宿主复验（从仓库根目录）：

```sh
python hardware/tests/voice_session/test_voice_session.py
python hardware/tests/voice_session/test_voice_session.py --cc clang
gcc -std=c11 -Wall -Wextra -Werror -pedantic -O1 -g -fsanitize=address,undefined -fno-omit-frame-pointer -Ihardware/firmware/components/voice_session/include hardware/firmware/components/voice_session/voice_session.c hardware/tests/voice_session/voice_test.c -o /tmp/h13test && /tmp/h13test
```

网页端 Linux 环境三次均退出0，各11组 PASS（不是33个独立场景）。覆盖默认关闭、早松手、录音边界、ASR确认、ASK读回、TTS播放门、硬截止/时钟倒退、未知结果/退避、撤销/超时、访页/能力代次与查询窗口、非法输入。未运行 ESP-IDF 构建、Windows 回归、旧组件全量回归或真实板验收；未证明实际 UI/音频能在8秒内隐藏/停止。H13-PRE-03 仍待开发，B 仍 BLOCKED。

## 12. H13-PRE-03 音频数据与所有权（2026-12-02）

- **PRE-03A** 复用 H07 的 `board_audio_wav_header` 和 `audio_wav_parse`。录音导出校验样本数和真实有效 PCM 长度，接受 8000～160000 样本，标准 WAV 最大 320044 B。网络侧 WAV 试验收紧为 44 B 规范布局，检查完整 RIFF、fmt、data 及接收长度。预开发播放上限由测试调用方显式给出，受 H07 解析器上限约束。H07 原有 15 秒行为及扩展 chunk 兼容保留，H10-B 的 TTS 上限仍待审批。
- **PRE-03B** 分四段读出固定表单元数据、WAV 头、PCM、结束边界。字段只接受规范十进制，两个 ID 从 1 开始，revision 可为 0，最大值均为 9007199254740991。boundary 限 1～70 个 ASCII 字母、数字、下划线或连字符。初始化用 256 B 暂存扫描整个 WAV，拒绝与分隔符冲突的内容，扫描后清零暂存。计算精确 Content-Length，不分配整包缓冲。320044 B 的 WAV 上界已低于 384 KiB 候选防护值。400 KiB 检查仅用于 PRE。幂等键由将来的请求头适配负责，编码器不接收该键。
- **PRE-03C** 录音与播放共用一个 RAM 槽。开始、冻结有界副本、生产者释放 owner 和资源门后发布，之后才允许消费者借用。借用通过与配对生命周期相容的单调票据分段复制，调用方串行访问槽。取消即拒绝新读取，已借出的槽等消费者停止并擦除暂存后确认，再全量擦除有效区并释放。生产者负责擦除原始缓冲，消费者负责擦除读取暂存和包含表单字段的游标。过期票据、分配失败和重复释放均有宿主负例。TTS 只有完整 WAV 校验通过才可冻结 PCM；未来实板仍需验证播放器自身的借用和停播行为。

本次使用 Windows MinGW GCC 4.9.2 和 Python 3.13.5。旧状态机测试的计数输出改用 MinGW 兼容的格式，状态机源码保留原样。三条命令均退出 0。

```powershell
python -B hardware/tests/voice_session/test_voice_session.py
python -B hardware/tests/voice_session/test_voice_audio.py
python -B hardware/tests/audio/test_audio.py
```

PRE-02 复验 11 组通过。PRE-03 的 9 组 C 场景和 1 组 Python 独立解析验证通过，H07 有 5 组通过。PRE-03 的 `--sanitize` 在本机 GCC 链接时缺少 ASan/UBSan 运行库，退出 1，未执行 sanitizer 测试。本机未找到 Clang。所有输入为合成数据，实际音频与网络 owner、实板和 8 秒隐私截止仍待联调。

## 13. 资源交接宿主验证与联调关口（2026-12-02）

PRE-03 提交后新增 1 组宿主场景，总计 10 组 C 场景和 1 组 Python 解析验证。用实际 H12 资源门、H13 状态机和模拟 owner 验证短录音占用 AUDIO、冻结后释放、刷新 Assignment 后才能发起模拟 ASR。NETWORK 占用期间不能获取 AUDIO。模拟 owner 持续占门超过请求期限时，协调器时钟驱动 I/O 取消，停止读取并保留原键。最近成功 Assignment 发起后第 8000 ms 清掉授权，拒绝旧响应。消费者停止并擦除暂存后才确认释放，之后只有新 Assignment 和原键只读查询可以核对未知结果。

本轮另用本机 CMake 3.30.2 运行 `python -B hardware/tests/integration/test_modes.py --cmake <本机 cmake>`，13 项通过，退出 0。在 H09 审批工作树 `e7a0597` 运行 `python -B hardware/tests/contract/device-draft/validate_examples.py`，校验 75 个 HTTP 样例及 15 个负向控制，退出 0。所有 H13 场景的真实网络请求和供应商调用均为 0。本轮未生成 H13 固件。

**H13-INT-01 真接线仍 BLOCKED。** [H11-INT #150](https://github.com/MumLauds/202610-zhiya/pull/150) 的 `282f3b7` 已提供独立协调任务。`h11_link` 在该任务中更新授权，UI 还按单调时间判定可见性，H08 owner 独立处理隔离 HTTPS。H11 的物理屏幕截止、H07 停止及 #141 空正文兼容仍待验收。本轮资源门测试使用可控时钟，实际录放、TLS 和物理清除待验证。

**H13-INT-02/03 仍 BLOCKED。** [H09 最终审批](https://github.com/MumLauds/202610-zhiya/pull/100#issuecomment-7311457518) 覆盖 A 阶段与能力隔离。H10-A #141 `3e4029d` 的设备 ASK/ASR/TTS 均投影为 `UNAVAILABLE`。ASK、ASR、TTS、受控音频 GET、付费收据、独立许可及数据出站和正式上限待 H10-B 审批。当前 Web 语音配置默认允许 20 秒供应商等待。设备单 owner 的 3 秒请求预算和 8 秒授权截止下，宿主演练结果为取消并按未知处理。如果未来隔离后端证实不能按时完成，应先评审释放 owner 的协议方案及持久收据语义，再推进设备付费操作。
