# H10-B3b 隔离 ASK 写回及回执

基线 8f39bed6c715bb237ce0875d67b430397198ed82。只使用合成数据、临时库和固定模拟 FALLBACK 文本。无真实 Qwen、DeepSeek、ASR、TTS 请求，无生产密钥、设备路由或生产迁移。不得把模拟结果当生成质量验收。

在同一事务结算 B3a 模拟费用、推进 revision、写 ASK 事件、写永久设备来源及临时回执链接；错误用 savepoint 回滚，撤销或超时不交付。原键只读回执重新检查授权及到页，允许 ASK 自身 revision 增长。Web 家长事件带 DEVICE 来源；模型历史与儿童归因查询明确排除设备来源，成长报告排除设备 ASK，Web TTS 禁用设备事件，桌面/移动不将其作为 Web 可播故事回答，公共对话显示为设备而非孩子。旧库无来源表时保持现有读路径。

未实现正式 paid 收据迁移、持久 capabilityRevision、真实 provider adapter、POST 重放 HTTP、跨进程恢复/保留、独立语音治理和正式输出安全验证。B3a/B3b 仍属候选隔离实现。未来设备 TTS 只允许经正式审批的 GENERATED ASK，不允许本模拟 FALLBACK。专项 CI 加入回归；实际通过情况以 Actions 为准。
