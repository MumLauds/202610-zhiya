# 馆藏原创版本管理

版本 v1.0 · 2026-12-03 · 团队评审稿

书目身份是 storybooks.id；正文、封面、页图、年龄和标签属于 story_versions.id。沿用同书递增 version_no 及数据库活动版本唯一索引。PUBLISHED 表示当前，RETIRED 表示归档；当归档版与后继版存在替换关系时可解释为“已替换”。WITHDRAWN 用于主动撤回，保留其原有限制。

| 操作 | 前置条件 | 原子结果 |
|---|---|---|
| 建草稿 | 管理员定位团队来源的当前版本 | 同书新增 DRAFT，记录前版和独立封面 |
| 审稿 | 全部分镜、许可、质量及页图可核对 | 保留审阅说明与阶段，不对读者开放 |
| 发布 | 核对仍然有效的基线、审核正文分支、冻结媒体 | 旧版 RETIRED，新版 PUBLISHED |
| 回切 | 目标仍为本书曾发布的 RETIRED，旧素材可读；回切 v2 及后续升级版须保有同书来源和有效的 A 级 REVIEW 记录，初版保留原有审核依据 | 当前版归档，恢复目标版；正在阅读的两个版本均保留 |
| 撤回 | 按原有馆藏撤回流程评估权利或内容风险 | 读者访问依原有 WITHDRAWN 规则 |

质量等级、阶段、升级来源与专用封面适合放在可选版本扩展记录中。缺记录的旧版仍可读；不得用家庭续写的 source_version_id 伪造关系。会话、媒体、授权和报告不批量改写外键。通过操作审计保留切换历史。

读者打开版本链接时沿用身份与授权校验。儿童旧授权只覆盖原版；需重新授权才能开新版。单纯回切不重发授权、不覆盖原文件。上线前用同一本书开一个旧会话，再打开新版、翻页、查看历史、回切，逐次比较正文和媒体字节。

### 既有库升级

备份 SQLite 与同名媒体绑定目录；在副本对照外键、版本数及归档会话。新库由 schema.sql 建表，既有库由管理员在开放新版管理能力前执行 database/migrations/library_edition_reviews.sql；可重复执行，只创建可选关联表，无数据回填。读者旧版与会话可继续使用。回退应用代码时保留该表和全部素材。

在隔离数据库副本上，用 SQLite 客户端打开目标文件并运行以下命令，记录前后的版本数和会话数。开启外键后在同一事务建表。若检查返回违规行或脚本报错，执行 ROLLBACK 并核对副本；检查通过再提交。

```sql
PRAGMA foreign_keys = ON;
SELECT count(*) FROM story_versions;
SELECT count(*) FROM reading_sessions;
BEGIN IMMEDIATE;
.read database/migrations/library_edition_reviews.sql
PRAGMA table_info(library_edition_reviews);
PRAGMA foreign_key_check;
-- 检查无违规行后执行
COMMIT;
```

重复执行后，已有评级、正文、页图和会话计数应一致。旧通用入口创建的团队草稿若没有升级来源，管理员从当前发布版重新建稿，再重新审阅。切换和回切通过后台详情执行，发布时须确认全部页码。正式库迁移与馆藏切换分别由维护者授权执行。

三本试点封面、正文与插画的新旧版对照，以及管理员建稿、评级、发布和回切的实际画面，见[后台闭环验收记录](../testing/original-edition-admin-review.md)。
