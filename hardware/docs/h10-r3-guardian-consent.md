# H10-R3A 家长设备授权管理（密封候选）

基线 7389178e79453d0f6e9fc0447c423bb716983f98（#181），两套专项 CI 通过 212 tests/106 subtests。main 此时已有绘本版次管理提交 3c735d8ae7f01e7bcc3cbbb53d73e4fdea384466，涉及 main.py/schema 等；R3A 按堆叠分支提交，集中合并前必须同步主线并重新跑完整 CI，不覆盖绘本改动。

正式独立表 device_guardian_consents + device_guardian_consent_epochs，分别按档案/ASK、ASR、TTS，FK 删除、变更代次持久化、身份不可变。复用 R1 离线原子安装，既有 Web Agent consent 与 draft_voice consent 均不复制。当前政策未批准，GET 不会投影 ACTIVE，历史记录仅 EXPIRED/REVIEW_REQUIRED；所有 grantAvailable/deploymentEligible=false。DELETE 允许本人撤回，重复撤回不推进 epoch。PUT 经过实时身份/所有权/CSRF 后拒绝，不生成授权、不读提交的授权体；不会放宽 R2 任何 B scope。

管理 API 候选 GET /api/v1/child-profiles/{profile_id}/device-consents，PUT/DELETE 同路径加 /{ask|asr|tts}。仅显式 sealed B factory 注册，正式 app 不挂载。独立 Cookie 家长身份，拒绝 Bearer、跨家和 admin，写需 CSRF；响应不含许可代次/政策内部字段、private no-store；不触发 Agent 或阅读结算。授权告知版本、期限、真实供应商范围及个人信息保护政策仍需签批，当前不采集真实同意，不提供可启用开关。R3B 双端 UI 应明确显示未开放与撤销入口，采用真实 GET 状态，禁止模拟授权成功。正式 capabilityRevision 依赖这些新表/epoch 的接入仍待 R4/R6，禁止生产启用。

未接触生产数据库、密钥、供应商或固件代码。新增测试覆盖默认未挂载、未授权、跨家/CSRF、独立撤销/重复撤销、代次及缺失依赖。CI 以实际结果为准。