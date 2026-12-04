# H13-INT-A：B6a 设备语音协议适配（独立宿主候选）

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
