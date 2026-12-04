# H13-INT-A：B6a 设备语音协议适配（独立宿主候选）

INT-C 的固件接线、Windows 测试入口和实板交接见 [H13 隔离语音联调](h13-isolated-integration.md)。本文保留 INT-A/B 当时的范围。

硬件父提交 #150 019d8f63c2a6dc246509e1d237242d66ef28e653，依赖后端 #175 0c2b97096860129b530803020551c26a56db20e0（测试专用 FastAPI）。本分支堆叠在 #150 上，不修改 #150，不注册组件、不调用网络/真实供应商。已批准 A 设备能力仍全部 UNAVAILABLE。B6a 只有 B 测试路由，不提供 B Assignment；不能把模拟策略或测试凭证作为生产许可。

## 本轮实现
- `voice_wire_plan.c` 生成固定 ASK、ASR、当前页 TTS、原键 GET receipt、设备 WAV GET 路径；严格 ID、key 和 boundary 校验；ASR 复用既有单槽借用与分段 multipart，不扩大 JSON 上限。计划对象需由调用者擦除。禁止别名输入指向正在重建的 plan。
- `voice_wire_decode.c` 复用 H08 有界严格 JSON，检查精确形状、HTTP 成功状态、整数、布尔、UTC 时间及 B6a audio-32 字符句柄。768 B 是本地宿主文本暂定上限，不是新增正式后端合同。成功/失败/已成功但 RAM 结果丢失分别处理；404/504 等不证明未扣费，不能自动重派。ASR reliable=false 保持不可信，须用户明确确认；FALLBACK/BLOCKED 不当作 GENERATED 或可朗读回答。解析器不授予权限；响应正文由调用者擦除，临时树成功解析后擦除。解析失败时 H08 内部临时树清理路径需专项核查，不宣称端到端零残留。
- `test_voice_wire.py` 提供四组 C 定向断言，复用 ESP-IDF 5.5.5 cJSON。运行：`python -B hardware/tests/voice_session/test_voice_wire.py --idf $env:IDF_PATH --cc gcc`；另可加 --sanitize。源码已提交，运行状态见 PR，未运行不得标 PASS。

## 尚未接线
1. H11 独立协调任务应从真实新 Assignment 取得 capabilityRevision/visit/截止、操作 scope 和 ticket；B6a 不提供真实 B Assignment，因此先使用显式合成快照做宿主接线，不能放宽 A 解码器。H11/H12 #150 仍待实板。
2. H08 当前仅接受 A 路径、JSON POST 和 JPEG。后续隔离 B transport 需显式 opt-in、单 owner、固定 origin、multipart 分段发送、Idempotency-Key、WAV 头及长度门、取消及发送前重核权限，默认 A 行为不变。
3. B6a 模拟 TTS 只允许当前页，测试音不是回答；FALLBACK ASK 不允许事件 TTS。实际 AI 回复播放待 GENERATED 来源治理。真实供应商与正式 B 挂载仍未批准。
4. 消息式自然语言（发一句回一句）为负责人新目标；固定短题和无历史候选暂不放宽。等待后端定稿自然语言、安全、有限上下文和长耗时/异步请求合同；3s 请求/8s 隐私截止不放宽。下一阶段需 H07 导出/停止、单槽 owner、UI 显式确认和音频播放实板验收。禁止自动录音/ASK/重派。

## INT-B 第一批：#179 能力投影、H07 导出与 owner 发送边界

后端候选更新到 #179 06e21ea15944bcb3ca8df06d31860c332775f250，已新增模拟 B Assignment 和持久 capabilityRevision。H11 增加明确的冷初始化 h11_init_simulated_b（无固件调用点），与默认 A 解码分开；阅读 hash 不包含能力版本，允许同 reading revision 的合法能力推进，拒绝同版本不同能力及回退；临时断线保留旧能力版本，终态重配清除版本但保留本地快照序号。B scope bridge 仅接收经过 H11 验证的快照，不能推断访页；调用者必须另行证明本次 visit（尤其 ASK revision 变化与同页离开重返），当前尚无正式访页证明适配，禁止以同页号冒充。8秒隐私 tick 仍由独立 coordinator 执行。B 未接进实际固件。

H07 新增可选 worker export 命令：在 RECORDED、无 pending 且样本匹配时提交有界回调，原 PCM 只在 worker 回调期间借用，回调结束擦除原录音；提交失败不消费。保持原录音、播放及默认15秒限制；H13 适配应传160000样本上限。voice_bridge_export 复用单槽冻结，取消检查在复制前后；slot 访问必须序列化，worker 完成后音频 owner 先释放硬件与门，再 publish。不能在隐私协调任务等待复制/释放。当前未把该回调注册到实际产品音频 owner，也未做 IDF 编译或物理录音验收。

voice_wire_send_body 单次分段发送，512 B 临时块；每块读取前及送出前核 live，失败擦除 staging 和 plan，不自动重试；TLS sink 必须在实际写入时再次检查 live/deadline，音频 lease 仍由 owner 在静默后释放。当前仅提供可复用回调边界，未扩展 H08 正式传输路径，也未实际发 HTTP。新增 H11 版本回归、wire pump 断言；本轮源码验证结果以 PR 实测为准。未注册 B 能力、未批准自然语言、未调用供应商。

## INT-B 第二批：H08 隔离传输候选及 bridge 回归

H08 新增 DEVICE_ISOLATED_VOICE_HTTPS，编译时未定义 ZHIYA_H13_SIMULATION 一律拒绝。无实际固件调用点、没有 CMake 开关或生产部署。测试模式仍要求固定私网 HTTPS origin、公有测试 CA、规范 Bearer、实时 cancel 回调、绝对截止 <=3000 ms；严格区分 ASK JSON、ASR multipart、TTS JSON、原键 receipt GET、audio-32 WAV GET。A 和诊断模式拒绝 B 专属字段。ASR 400KiB multipart 总上限与原 JSON 2048B 分开；上传回调通过既有 H08 send_bytes 实际写入，每片最多512 B，累计 Content-Length 必须精确匹配，取消/失败/短传不补发。audio/wav 要求原有 no-store/nosniff/固定长度 gate、256KiB 独立候选上限。无二 owner。所有 B GET 禁内部重试。

新增宿主选项 `python -B hardware/tests/session/test_session.py --idf $env:IDF_PATH --cc gcc --voice-bridge`：A/B 版本、真实已接受的 Assignment 到 voice_scope、旧 serial、能力清除、8秒 cutoff、录音冻结及取消/分配失败。仍需真实 H07 worker、H08 HTTPS 端到端、UI/访页证明和 IDF 构建。单机编译开关不等于正式授权；B6b 只限合成测试。未执行测试不标 PASS。

## INT-B 第三批：实际 H08 请求描述符与定向 transport 测试

voice_wire_request 将独立计划映射为 H08 借用请求描述符（固定 origin、Bearer、CA、绝对期限、ASR upload 回调、TTS/receipt 原键、WAV stream gate），不直接发网络。H08 shim 新增默认拒绝、显式测试模式的分片上传/短传/取消后 UNKNOWN、原键 GET 和 WAV MIME/限长回归。运行 `python -B hardware/tests/network/test_network.py --idf $env:IDF_PATH --cc gcc` 以及同命令加 `--voice-simulation`。新增模式仅用于宿主 shim，暂无 ESP-IDF 公开构建开关；实际网络 owner 接线待本地编译和授权验证，默认固件仍无法发 B 请求。此前 #175 已被 #179 继承；本轮协议参照 #179，仍是两固定短题和当前页测试音。
