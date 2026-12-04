# R3B 双端设备许可管理
独立 VITE_ZHIYA_DEVICE_CONSENT_UI=true 构建开关，默认关闭。桌面家庭档案和移动端在线档案复用 DeviceConsentPanel，实际 GET、显式二次确认 DELETE；不提供 PUT/授权成功/出站启用。严格拒绝意外 ACTIVE/eligible DTO，切换档案、隐藏、卸载时中止并丢弃迟到结果；写结果不确定只允许刷新核对。移动复用原账号 scope/CSRF。仅配套 R3A sealed factory，真实告知与授权未获批。新增组件测试，完整前端 CI 在 R6 直接 main 的集成 PR 验证。未访问生产或真实供应商。
