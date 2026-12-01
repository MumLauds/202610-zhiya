# 家庭注销合成验收

功能提交 `43721b27996e7fae0f84de1e1a81602ff9618460`，基线 `cac17e30d192f0f99b0b25a9d098f0bda9d8f311`。以下验证使用临时 SQLite、独立生成的测试密钥和虚构家庭。浏览器走回环 HTTPS、真实认证 Cookie 及 CSRF。

| 检查 | 实际结果 |
| --- | --- |
| API 与健康 | `python -m pytest -q -c backend/pytest.ini backend/tests/test_guardian_deletion.py backend/tests/test_health.py`，11 项通过。另一次与已有账号/档案/阅读删除套件联合运行，22 项通过。 |
| 前端 | `vitest run src/pages/AccountPage.test.js`，17 项通过。Vite 生产构建成功，保留已有大包提示。 |
| Chrome 158.0.8127.38 | 桌面打开确认框后取消，该账号仍可访问。390 像素移动视口二次确认返回 204。独立客户端持旧 Cookie 读取身份、儿童资料均返回 401，原密码登录返回 401。真实及模拟模型派发均为 0。见[机器记录](browser-result.json)、[桌面截图](desktop-confirmation.png)、[移动截图](mobile-confirmation.png)。 |
| 跨分支恢复 | 合并到测试库的实际 DDL 来自工作坊和运营分支。6 项注销用例通过，覆盖当前及旧库、二次确认、不同身份、原子回滚、共享图片、工作中图片、到期标记和拒绝过旧恢复。 |
| 本机备份演练 | 在受控临时根目录中，调用 `verified_backup` 生成完整合成备份及回执，经 `restore` 恢复到新目录。删除门禁重放 1 个已注销家庭，恢复库留下 0 个账号和 0 个私有版本。 |

跨分支工具使用备份实现 `370f88b`、工作坊 `ff4ae51`，并从运营事件模块取得 `operational_events` 真实建表语句。单分支工作树不包含工作坊和运营模块的完整应用合并，最终集成仍应重跑 CI。云存储到期、线上备份盘访问控制及第三方日志清除未在此环境验证。
