# 馆藏原创绘本现状审查

版本 v1.0 · 2026-12-03 · 仓库基线 d682977a

审查对象为代码、种子及配套美术。逐本核对 20 本的 104 页正文、内页图与封面。此盘点的 ID 为仓库种子 ID；已有安装应通过管理员查询取得实际版本。

| 存储或入口 | 现有行为 | 升级影响 |
|---|---|---|
| storybooks / story_versions | LIBRARY 包含引进与团队自研；ORIGINAL 关联家庭。书目有多版本，(storybook_id, version_no) 唯一，活动版本有部分唯一索引 | 仅纳入无家庭归属、有团队来源的馆藏；不按“原创”字面选择 ORIGINAL |
| story_pages / story_branches | 页号在版本内唯一，默认路线与审核分支独立 | 同一页号在两个版本可以有不同故事 |
| data/seed、cover_mapping、story_authors | 种子 2～21 为课程自研，1 为未发布出版物。许可限课程演示；作者笔名按团队来源和标题查询 | 不复用书名作为数据库外键；改版保留团队来源与原署名 |
| story_media | 页面素材引用映射至版本化资源键；发布时锁定页图，封面依靠映射与媒体回执 | 新封面需版本绑定；禁止覆盖旧路径或重建旧快照 |
| 绘本馆、详情、推荐 | storybooks.py 依 PUBLISHED、年龄和主题查询；家庭私有按归属筛选。前端从响应携带 storyVersionId 进入详情 | 新入口随当前版切换；推荐主题需随新版保留 |
| reading_sessions、child_grant_books、interaction_events | 会话和儿童授权均钉住版本；事件沿会话关联。既有、已审核的归档馆藏可供进行中会话继续读 | 禁止将旧授权拓宽至新版或在翻页时重新解析“当前” |
| reading_history、reading_reports、芽芽引导 | 会话报告按实际访问路径读取本版正文；页面证据、有状态交互与会话相关 | 新版正文须重新核对提问依据；已读记录、报告及家庭成长汇总保留原关联 |
| 管理员资料库 | 已有分页、建同书草稿、审核发布及撤回；发布事务自动归档兄弟版本。详情内的兄弟列表最多 50 条 | 补分页查单书全部版本、团队筛选、质量与流程记录、受控回切 |

普通后台草稿不会自动继承团队 source_ref。现有发布可处理 DRAFT/PENDING_REVIEW，无法安全恢复 RETIRED。不能通过覆写 v1、重导种子或借用家庭续写字段解决。建议扩展现有管理员读写与审计机制，记录前版、册级质量、工作阶段、封面引用和复审依据。原有库不需迁移会话、报告或媒体数据。

核对源文件：`database/schema.sql`、`database/import_seed.py`、`backend/app/api/v1/{admin,storybooks,reading_sessions,reading_history,guidance}.py`、`backend/app/services/{story_media,reading_reports}.py`、`frontend/src` 与 `frontend/mobile`。验收需区分种子、隔离演练与正式馆状态。
