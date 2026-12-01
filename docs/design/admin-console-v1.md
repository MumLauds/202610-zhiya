# 知芽管理中心 v1

管理中心沿用 Vue hash 路由、FastAPI、SQLite、Cookie Session 和现有 CSRF。管理员登录默认进入 `#admin/overview`。已登录的家长访问管理路由会回到首页，儿童仍使用独立阅读入口。后端各管理接口会独立校验会话与角色。

| 模块 | 路由 | 当前能力与数据来源 |
| --- | --- | --- |
| 运营概览 | `#admin/overview` | SQLite 实时统计家长、档案、馆藏、原创总量、待审核馆藏版本和阅读会话。趋势按 UTC 日期聚合 `reading_sessions.created_at`，支持 7 或 30 天。活动取自成功审计记录。 |
| 绘本管理 | `#admin/storybooks` | 全库搜索与主题、年龄、版本和状态筛选。通过原表单新建草稿或新版本。详情展示正文、分支、许可、历史和可访问插画。审核发布和撤回继续走原有校验、媒体冻结、状态转换和事务。 |
| 原创内容审核 | `#admin/original-review` | 暂未开放平台队列。现有家庭原稿没有平台提交和授权字段。 |
| 用户与档案 | `#admin/users` | 读取家长 ID、脱敏账号、注册时间和数量汇总，以及儿童档案 ID、家长 ID、年龄、兴趣标签数量、阅读目标和创建时间。支持分页、按家长和日期查询。账号启停状态没有持久字段。 |
| 授权管理 | `#admin/consent` | 从现有芽芽授权和儿童阅读授权检查家长部署名单、档案出站资格、授权生命周期、版本授权范围和需复核的原因。撤回的芽芽授权已被现有流程移除，独立撤回时间无法恢复。绘本来源、证据等检查依赖具体阅读上下文。 |
| 芽芽 Agent | `#admin/agent` | 展示各服务可公开的配置摘要、芽芽启用模式、预算账本内真实预留数量和已计价请求估算成本。调用诊断目前由 `model_response_diagnostic` 写入服务日志。完整供应商 Token、请求成功率和可查询历史暂未接入。 |
| 知识库管理 | `#admin/knowledge` | 保留创建、审核、修订、停用。可按来源查看详情、按稳定标识看版本历史，并显示当前有效版和审核时间。版本操作沿用已有事务。 |
| 系统监控 | `#admin/system` | 检查后端响应、SQLite 连通、媒体依赖和同源静态资源。部署回执从现有同源 `/_deployment/current.json` 取可公开的 SHA、上版和运行编号。仅在当前环境提供回执时展示。异常历史尚未集中持久化。 |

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

按 Request ID 精确查询时使用 `idx_admin_audit_request` 索引。新库初始化和已有库启动恢复都会安装该索引。无筛选时沿用审计事件 ID 倒序分页。

- `database/schema.sql` 和现有后端启动恢复事务添加 `admin_audit_events`，使用 `CREATE TABLE IF NOT EXISTS`。重复启动安全。无需重导入业务数据。
- 管理写操作在原事务中一并记下管理员 ID、操作、资源类型和 ID、请求 ID、时间和成功状态。失败回滚、幂等重放和业务写入分开处理。失败的尝试仍只有原有 HTTP 元数据日志。
- 回退应用代码时保留新增表和审计数据。发布前可在备份隔离库运行 `python database/init_db.py` 并检查外键。启动和初始化都不会回填旧审计记录。
- 故障定位及权限测试使用隔离库和合成测试账号。真实供应商连通性和生产部署由独立验收流程提供。
