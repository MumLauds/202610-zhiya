# H10 正式工程接入 R1：发布边界与密封迁移

主线基线 b858d2f19e332057d89f3c0d485116d4f3754726（#179）。与 H11/H13 固件 PR 分离。本轮只提交代码，不操作线上配置、迁移或真实供应商。

- A 路由注册必须同时具有独立 ZHIYA_DEVICE_A_RELEASE_APPROVED=true 与现有 DeviceConfig.usable（API 开关、三把合法且互异密钥）。默认不挂载；现有显式 isolated factory 保留。注册不等于授权：每次真实设备操作仍核数据库 A gate，startup 不启用 gate。实际审批、HTTPS/代理日志/限流/恢复/实板验收前禁止设置生产发布变量。
- B 显式离线 install_sealed_device_b(db) 原子复用已验收 schema，要求 FK、A gate 关闭、无 live pairing、共享 Agent schema 完整，拒绝非空模拟记录和模拟门禁历史。失败回滚，不装入 app startup，不自动迁移线上，不复制许可、不读供应商密钥。保留 draft 表名兼容现有服务；新增 device_b_release_state 版本1，SQL CHECK 固定 outbound_enabled=0。它只是可审查的密封迁移基础，而非真实出站许可。未新增 B 路由或 B scope 的授权。
- 测试使用合成 keys/临时库，核对 A 双重门禁、B 无路由、迁移回滚/幂等/拒绝模拟权限。原有 H10-B 测试保持有效。

R2 下一步：将 B 正式 scope、独立生产许可和部署 epoch、受控路由与供应商接口（仅拒绝型/测试注入）接入正式 runtime；不允许模拟 FALLBACK/测试音进入生产。R3 家长授权 UI 及费用治理需 H09 出站审批后再完成正式语义。现有 main 合并不构成生产启用许可。本分支仅 Draft、专项测试；不得在审批前合并并启用生产变量。
