# H10-B1 付费操作契约原型（待审，不可发布）

基线 main `b428c5f82f5515bb80c1b13488f0084498fcf1a3`。H10-A 已合并，B 开发获组长启动许可；H09-11/12/13 的实际出站、费用政策与语音独立治理仍须各自批准。依据 docs/design/hardware-api-contract-draft.md 的二阶段动作、授权和付费状态段。

本次交付可运行的严格短题/TTS/WAV 校验及 SQLite 收据原型。只在测试临时库创建 draft_device_paid_receipts；不改变正式 schema、启动迁移、A scope、assignment 能力或路由；不读取生产配置、不调用供应商。模拟 DISPATCHED 绝不代表真实发送权。收据不存原始正文、音频或供应商数据。测试覆盖原键、范围、代次、事务、过期及 UNKNOWN 阻断。专项 CI 增加测试文件。

候选参数沿 H09：会话 12、ASK 4/ASR 4/TTS 6、家庭 40/小时及 4 新键/分钟、同源 10 秒、单会话单执行。WAV 原型仅接收标准 44 字节 PCM16 单声道 16 kHz、0.5–10 秒，非规范容器拒绝；实际 multipart 流式 400 KiB 防护、独立 Idempotency-Key 解析、响应 HTTP 错误语义均待接入。测试使用 synthetic binding，不可视为设备认证。

后续顺序（拟定，不代签）：
- B2：真实双代次授权、实时 capabilityRevision、出站开关及 ASK 最小书证；设备 ASK 历史/报告/归因隔离。
- B3：同事务账本预留与唯一 call_id、正式增量迁移/FK 删除/保留、原 worker 发送权、只读收据、故障替身；只有经批准后才可接真实供应商。
- B4：ASR 独立许可、短录音、RAM 转写、流式校验及费用结算。
- B5：TTS 独立许可、当前页/合法 ASK、音频 RAM 媒体及回收。
- B6：全链路替身验收、恢复/撤销/计费与 H13 交接。

阻塞：原型未接真实 authorization、共享金额账本、稳定 call_id、能力版本、生产清理/恢复、ASK 事件事务、语音治理。原型不自动释放 UNKNOWN，不删除收据；正式实现需人工结算与隐私删除政策。候选预算在 reserve 时预占；正式发送前须复核授权、实时额度及账本并原子扣额。不得把 simulate_dispatch 接入真实适配器。原型的 FAILED 错误为通用占位，正式错误分类另审。CI 结果以实际 Actions 为准，本文不预填通过数。
