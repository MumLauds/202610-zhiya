# H10-B6a HTTP 隔离联调

基线 35417f1b88c64d31c1d146fcdd4e3269fef77071。B5 专项 CI 两套均通过，183 tests/106 subtests。组长要求零真实 Qwen/ASR/TTS 付费请求。本轮在 backend/tests 内建立测试专用 FastAPI 应用，不导入至正式 app.main，不监听真实公网，不创建生产许可、不读取生产密钥。复用 A 实际 Bearer、B1-B5 服务，显式合成策略、时钟、临时库；通过 TestClient 验证候选 HTTP 路径、原键 GET 收据、固定模拟 ASR、显式 ASK、当前页本地 WAV、撤销、缓存重启以及公开和 A-only OpenAPI 无 B 路由。音频为本地测试音，不是真实语音；ASK FALLBACK 仍不可作为 TTS 事件源。测试中账本数字仅合成，非真实费用。

B6a 不代表正式发布。候选 HTTP 适配器只在测试目录，故意不开放 B 生产接口；正式 scope、持久能力版本、增量迁移及隐私删除、主动回收、跨进程 UNKNOWN 账本、正式 HTTP 限流/错误语义/首字节复核、合法 GENERATED 结果 TTS、真实语音金额结算与治理仍待完成。B6b 应在独立审批前继续做无供应商的正式边界设计与回归，不得启用或实际调用真实模型。新增专项测试由 Actions 实测。
