# 馆藏原创审核表启动迁移验收

适用于 PR #167。测试使用临时 SQLite 文件、合成绘本和阅读记录。CI-02 在独立 Compose 项目和本地 Docker 卷执行容器切换。

## 数据库前后对照

| 隔离样本 | 绘本版本 | 正文页 | 会话 | 小结 | 审核表 |
|---|---:|---:|---:|---:|---|
| 迁移前的旧库 | 1 | 2 | 1 | 1 | 缺失 |
| 首次进入 FastAPI lifespan 后 | 1 | 2 | 1 | 1 | 已建立，空表 |
| 写入 B 级审核记录再启动 | 1 | 2 | 1 | 1 | 原记录与默认阶段保留 |

测试逐行比较这四张业务表，也在全新 schema 上运行同样的启动过程。独立执行迁移两次及同时启动两个迁移执行器时，只安装一次。再次验证后核对数据库文件字节。测试入口为 `python -m pytest -q -c backend/pytest.ini database/tests/test_library_edition_migration.py`。

## 结构与失败验证

`library_edition_reviews` 使用 STRICT。主键 `version_id` 与可空的 `previous_version_id` 均引用 `story_versions.id`。前版和 `cover_ref` 同时存在或同时为空，前版不能等于本版。评级只接受 A、B、C；制作阶段只接受 ASSESSMENT、SCRIPT、ART、REVIEW，默认为 ASSESSMENT。审核说明为非空 TEXT，默认空字符串。成功路径的 `PRAGMA foreign_key_check` 返回零行。

缺失的文件保持缺失，空文件保持为空。只读连接、错误列、默认值、评级、阶段、自关联、封面配对、外键或 STRICT 都有拒绝用例。事务故障测试使用原本就含一条外键违规记录的隔离库。建表后全库外键检查失败，回滚后审核表仍不存在，原有记录逐行相同。

## Docker 与镜像回退

CI-02 检查新镜像中的 `/app/database/migrations/library_edition_reviews.sql`，启动新库并核查 STRICT 和外键。另一组测试先使用上一版镜像建立旧库，在同一卷写入上述四类记录，再交给真实候选容器启动。演练分两次进行。

1. 候选应用迁移成功后写入一条 B 级审核记录。随后模拟网页验收返回 503，宿主发布脚本恢复旧 API 与 Web 镜像。断言数据库文件身份、四项业务计数及审核记录均保留。
2. 临时库为审核表添加一个不兼容的列，再执行新一轮发布。候选容器的启动日志须报告结构不匹配。检查旧镜像恢复并通过健康探针、在线备份可验证、原表与记录仍在、外键检查为空，下一轮宿主检查恢复原成功 receipt。只读挂载另以真实候选容器验证启动失败。

复现入口为 [CI-02 容器脚本](../../infra/staging/smoke_ci.sh) 和[部署失败回退演练](../../infra/staging/test_failed_cutover.sh)。
