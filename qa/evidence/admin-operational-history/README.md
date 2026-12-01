# 管理中心运行历史验收

本记录基于 `cac17e30d192f0f99b0b25a9d098f0bda9d8f311` 构建的功能分支。Windows 本地运行应用、隔离 SQLite 和 Chromium，使用合成账号与内容。

| 验收内容 | 结果 |
| --- | --- |
| 管理员在真实后台创建知识条目，按返回的 Request ID 查询 | 同一次请求可查到 HTTP 201 和管理员审计 CREATE。[桌面截图](trace-desktop.png) |
| 家长通过真实异步工坊入队，管理员查首次请求 ID | Chrome 158 在隔离应用中显示四条关联记录，分别为 HTTP 202、文本成功（输入 37、输出 11 Token）、单页插画及批次失败。合成图片服务返回 503 后草稿使用模板。相同请求键重放只产生 HTTP 记录，且不会再次请求模型。[工坊调用链路截图](workshop-trace-desktop.png) |
| 供应商已接收请求，家庭数据删除后结果才返回 | 合成事务先删除原任务及同号诊断，再让新任务复用数字 ID。迟到的回复未写回旧诊断，新任务仍为待处理、调用计数为零。单独取消仍存在的任务时，管理员可查到取消事件，租约恢复为一次未知调用，供应商未被重发。 |
| 家长访问管理诊断 | 实际返回 403，授权异常显示 HTTP_403。[390 像素移动截图](authorization-mobile.png) |
| 回执未接入 | 配置为空时备份、部署历史均显示暂无可核实来源。回执解析测试覆盖合成有效备份、校验失败及额外隐私字段。 |
| 跨分支备份与回执 | 联合备份工具提交 `370f88b` 实际捕获并恢复隔离 SQLite 和 1 份合成媒体。管理员请求 `GET /api/v1/admin/system/receipts` 返回 200，1 条 VERIFIED，0 条无效，媒体数为 1，没有展示私有文件路径。 |
| 模型与 Token | 本地模型网关通过 HTTP MockTransport 接收有用量与无用量两种响应。两次调用、一次有计量、输入 6、输出 3。未访问计费服务。 |
| 图片 | 对 HTTP 401、429、500、超时、下载、解码及部分成功分别检查失败结果。单页解码失败在媒体冻结时被捕获，批次失败，图像下载已成功。 |
| 保留与最小字段 | 超过 30 天的事件无法检索，维护后从隔离数据库删除。私有请求参数、模型正文和文件路径均未出现在诊断结果。 |

## 回归

- 合入 main `9707838` 后，管理运营、工坊、健康与插画组合 35 项通过，管理页面 5 项通过，Vite public 双端构建通过。涵盖旧库启动写锁解除后的建表恢复、短时写锁、取消和注销晚到回包。

- `python -m pytest -q -c backend/pytest.ini backend/tests/test_admin_operations.py backend/tests/test_model_adapter.py backend/tests/test_yaya_agent2.py` 通过 143 项及 11 个子测试。
- `python -m pytest -q -c backend/pytest.ini backend/tests/test_admin_operations.py backend/tests/test_image_generation.py` 通过 19 项。管理、健康与图片相关组合另通过 39 项，各组合存在重叠。
- 前端 Vitest 运行 36 个文件，563 项通过。Node 移动写入恢复与阅读状态机 16 项通过。Vite public 模式构建通过。

## 查询成本

隔离磁盘 SQLite 写入 100,000 条合成模型事件。每个查询使用已认证的 FastAPI TestClient，预热一次，随后连续采样五次。精确 Request ID 查询中位数 24.24 ms，覆盖七天的服务聚合中位数 637.86 ms。查询计划显示精确查询使用 `idx_operations_request` 索引。生产硬件性能、供应商真实计量和生产回执接入情况尚待有权限的负责人另行验证。
