# 知芽管理中心 v1

管理中心沿用 Vue hash 路由、FastAPI、SQLite、Cookie Session 和现有 CSRF。管理员登录默认进入 `#admin/overview`。已登录的家长访问管理路由会回到首页，儿童仍使用独立阅读入口。后端各管理接口会独立校验会话与角色。

| 模块 | 路由 | 当前能力与数据来源 |
| --- | --- | --- |
| 运营概览 | `#admin/overview` | SQLite 实时统计家长、档案、馆藏、原创总量、待审核馆藏版本和阅读会话。趋势按 UTC 日期聚合 `reading_sessions.created_at`，支持 7 或 30 天。活动取自成功审计记录。 |
| 绘本管理 | `#admin/storybooks` | 全库搜索与主题、年龄、版本和状态筛选。通过原表单新建草稿或新版本。详情展示正文、分支、许可、历史和可访问插画。审核发布和撤回继续走原有校验、媒体冻结、状态转换和事务。 |
| 原创内容审核 | `#admin/original-review` | 暂未开放平台队列。现有家庭原稿没有平台提交和授权字段。 |
| 用户与档案 | `#admin/users` | 读取家长 ID、脱敏账号、注册时间和数量汇总，以及儿童档案 ID、家长 ID、年龄、兴趣标签数量、阅读目标和创建时间。支持分页、按家长和日期查询。账号启停状态没有持久字段。 |
| 授权管理 | `#admin/consent` | 从现有芽芽授权和儿童阅读授权检查家长部署名单、档案出站资格、授权生命周期、版本授权范围和需复核的原因。撤回的芽芽授权已被现有流程移除，独立撤回时间无法恢复。绘本来源、证据等检查依赖具体阅读上下文。 |
| 芽芽 Agent | `#admin/agent` | 展示配置与预算账本、近 30 天调用诊断、已观测的模型 Token、成功率、插画批次与单页结果，以及已保存草稿的模板降级原因。 |
| 知识库管理 | `#admin/knowledge` | 保留创建、审核、修订、停用。可按来源查看详情、按稳定标识看版本历史，并显示当前有效版和审核时间。版本操作沿用已有事务。 |
| 系统监控 | `#admin/system` | 检查服务健康，精确查询管理审计与异常。当前发布由同源 `/_deployment/current.json` 核实，历史发布与备份显示已接入回执的核验元数据。 |

## 前端与后端

- `pages/admin/AdminConsole.vue` 提供固定侧栏、响应式抽屉、管理栏和路由容器。运营概览在 `AdminOverview.vue`，只读查询在 `AdminReadPanel.vue`，各模块使用共享布局 CSS 和状态字典。芽芽使用已有的正面设定素材。
- `pages/AdminPage.vue` 保留管理写操作，使用 `stores/useZhiya.js` 和 `api/admin.js` 的身份生命周期、分页和幂等行为。新只读组件的请求在路由或身份变化时取消。
- `backend/app/api/v1/admin_console.py` 提供聚合与只读查询，复用 `admin.py` 的授权事务和错误格式。编辑 API 继续位于 `admin.py`，馆藏列表仍位于 `storybooks.py`。

## 补充 API 契约

管理 API 的成功响应统一设置 `Cache-Control: no-store`，响应正文保留 `data` 和 `requestId`。

以下路径以 `/api/v1/admin` 为前缀。成功响应为项目现有的 `{data,requestId}`，列表默认按页返回 `items,page,pageSize`，每页上限 50。未登录返回 401。有效的 GUARDIAN、CHILD 身份返回 403。非法参数返回 422。依赖故障返回统一 503。写接口继续验证 CSRF。

| 方法与路径 | 参数和返回 |
| --- | --- |
| GET `/overview` | `days=7\|30`。返回 `counts,readingTrend,timezone,services,recentActivity`。 |
| GET `/story-versions` | 兼容已有分页。可选 `query,topic,ageBand,status,versionNumber`。结果补充页数、封面引用、创建和审核时间。已发布版本的封面依赖故障时仍返回版本信息，并标记 `coverUnavailable: true`。 |
| GET `/story-versions/{id}` | 仅限馆藏版本。返回内页、分支、许可及最多 50 个最近的版本摘要。家庭原创 ID 返回 404。 |
| GET `/knowledge-items` | 兼容已有分页、`query,status`。新增 `itemKey,ageBand,topic,task` 筛选，以及 `createdAt,reviewedAt,current`。 |
| GET `/users` | `query` 匹配家长 ID 或完整脱敏标识。注册时间支持毫秒时间戳 `since`（含）和 `until`（不含）。 |
| GET `/child-profiles` | 可选 `guardianId,ageBand`。兴趣字段只显示数量。 |
| GET `/consents` | 可选 `guardianId`。返回档案的现存芽芽授权摘要和部署资格。 |
| GET `/consents/{profile_id}` | 核验授权和最新儿童阅读授权。返回签发、到期、撤回和授权绘本数量。成功的核验记一条访问审计，不改动授权状态。 |
| GET `/agents` | 仅返回可公开的模型标识、配置状态、适用的预算与限制、部署模式和可用性标记。工坊分别列出纯文本与含插画请求的文本生成上限和超时。 |
| GET `/agents/usage` | 按现存预算账本日期返回 `reservations,priced,estimatedCostMicros`。估算费用按已计价调用汇总，优先使用结算额，无结算额时采用预留额。缺失账本返回明确的未接入状态。 |
| GET `/system/health` | 返回 API、数据库与媒体依赖检查及 AI 配置摘要。 |
| GET `/audit-events` | 可选精确 `requestId`，返回成功提交的管理事件。 |

所有管理查询都从明确的字段投影或聚合生成。系统从未将原始容器日志接到管理前端。已配置仅表示所需配置存在，供应商可用性需要独立的业务证据。

## 数据库升级与审计

### 管理中心 2.0 调用历史

服务启动时在已就绪的业务 SQLite 库中增量创建 `operational_events`、按请求和时间检索的索引。既有绘本、授权及历史会话保留。按服务器生成的请求 ID 关联 HTTP 模板路由、网关调用、芽芽决策、插画批次和页下载。单次业务请求完成后写入元数据。模型输入输出、儿童文字、资源实例 ID、查询串、供应商正文和凭证均不进入该表。健康探针的成功响应省略。旧版本及未采集到的请求没有可追溯数据。

- `GET /api/v1/admin/diagnostics` 支持精确 `requestId`、毫秒时间区间 `[since, until)`、`failures` 及标准页码。关联当前保留窗口内的管理审计并按事件时间倒序。返回环节、已知模型标签、分类结果、可用 Token 及耗时。
- `GET /api/v1/admin/operations/metrics?days=7` 支持 1–30 天。文本网关的有效响应率计算方式为有效响应数除以成功与失败之和。插画按供应商批次和单页下载分别统计。同步创作可在一个批次中处理多页，持久化工坊按页调用，每个实际发出的单页批次各计一次。取消另列。芽芽显示对话、本地决策及降级次数。用量缺失记为 null，报告完整用量的调用次数也一并返回。HTTP 401/403 与芽芽授权阻断分开统计。
- 异步工坊使用首次入队时持久化的请求 ID 关联后台的文字与插画调用。家长离开或重放相同请求键后，调用诊断仍归于首次提交。检查点完成后尽力写入诊断；进程被强制终止时，缺失的诊断不能证明供应商是否扣费。收费保护和进度恢复由工坊任务租约处理。
- 若启动时业务库未就绪或正被其他写事务占用，下一次每小时维护会再次尝试幂等建表和建索引；仅对已就绪的业务库执行。
- 后台写入诊断时在同一写事务内核对任务号及原请求 ID；若注销已移除任务，迟到的供应商结果不能重新生成原请求的诊断记录。
- `GET /api/v1/admin/agents/usage` 沿用芽芽预算账本，分别提供预留金额、已结算金额和含预留估算金额（百万分之一人民币）。实际供应商账单以其账单系统为准。
- `GET /api/v1/admin/system/receipts` 只读可选目录 `ZHIYA_ADMIN_DEPLOYMENT_RECEIPTS_DIR` 与 `ZHIYA_ADMIN_BACKUP_RECEIPTS_DIR`。前者可读取发布目录中按 SHA 保存的 `current.json` 或单独的回执 JSON；返回已核实格式的版本、上一版本、运行编号和文件记录时间。正在服务的版本仍使用原先的同源回执。备份回执格式为 `zhiya-backup-receipt-v1`，仅展示已通过 SQLite 完整性、外键及媒体核验的记录。回执不证明此后备份仍可恢复。未配置、目录不可用、空目录、解析失败与截断均可区分；不传输原文件、路径、镜像字段或备份内容。

采集表查询窗口为 30 天。启动及每小时清理过期行，清理时最多保留 100,000 条。正常请求最多保留 64 条环节事件及一次 HTTP 结果。写入失败时记录固定日志事件 `operational_history_write_unavailable`，继续返回原业务结果。指标仅描述实际保留的观测记录。回退应用版本后停止新增诊断，仍可使用原有管理审计和预算账本。

按 Request ID 精确查询时使用 `idx_admin_audit_request` 索引。新库初始化和已有库启动恢复都会安装该索引。无筛选时沿用审计事件 ID 倒序分页。

- `database/schema.sql` 和现有后端启动恢复事务添加 `admin_audit_events`，使用 `CREATE TABLE IF NOT EXISTS`。重复启动安全。无需重导入业务数据。
- 管理写操作在原事务中一并记下管理员 ID、操作、资源类型和 ID、请求 ID、时间和成功状态。失败回滚、幂等重放和业务写入分开处理。失败请求可在保留窗口内按 Request ID 检索 HTTP 结果。
- 回退应用代码时保留新增表和审计数据。发布前可在备份隔离库运行 `python database/init_db.py` 并检查外键。启动和初始化都不会回填旧审计记录。
- 故障定位及权限测试使用隔离库和合成测试账号。真实供应商连通性和生产部署由独立验收流程提供。
