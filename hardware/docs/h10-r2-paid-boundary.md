# H10-R2 正式 B 权限与密封 HTTP 边界

基线 4bbd245ced669b1acbd870b61bd32ff3eef9f04c（#180），已核验 R1 PR 硬件专项 207 passed/106 subtests。R2 将 H09 的 reading:ask、voice:asr、voice:tts、media:audio 及原键收据动作映射移至正式 app 模块，但不扩大 A token scope。先复核真实 A 身份，再检查服务端固定 B 动作和密封 schema，所有有效请求只能 403 CAPABILITY_UNAVAILABLE；缺依赖 503；撤销/无凭证 401；未知回执动作 404。独立代码拒绝路径，即使模拟 gate 改动也不能发送。录音/JSON 不读取，不创建收据、文件或账本。

正式 app.main 默认仍无 B 路由；只能在显式 isolated_device_routes=True + sealed_device_b_routes=True 的工厂中注册拒绝型路由，任何环境变量不能开启。共用 media 路径只分流严格 audio- 加 32 字符，避免截获 A 的 43 字符图像键。暂无正式授权成功路径、provider adapter、付费路由成功 DTO、正式持久许可和 B 能力版本投影，故不能冒充 H10-B 已生产可用。R3 家长许可数据模型/审查 UI、R4 供应商端口/费账本与最终出站门禁仍需独立审批。新增测试覆盖默认不挂载、A/B scope 隔离、全部端点拒绝、模拟门禁不能放行、依赖失败、ASGI 不读录音及撤销优先。仅临时库、合成凭证，未启用真实供应商。