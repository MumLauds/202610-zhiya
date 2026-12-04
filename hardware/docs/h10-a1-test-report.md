# H10-A1 本地集成测试报告

日期 2026-12-01（Asia/Shanghai）。[Draft PR #138](https://github.com/MumLauds/202610-zhiya/pull/138)。主线 `dfc273544b72623f7c1f251ec80162d34c212296`，H09 协议 `e7a0597fb1aaaaafec77fe37fff4d474e364279f`，A1 初稿 `a0b9ba5cfa827e5f3cf50e3963b840b819f36be4`。

## 集成发现与结果

- 临时写锁阻止旧库启动迁移后，原首次有效登录直接插入新列，返回 503。首次有效登录现在复用启动恢复机制，等可迁移后再签发 Cookie。新增端到端用例核对真实 `authenticated_at`、有效期与旧 Cookie 行保持 NULL；现有家长解锁用例也校验新认证时间。
- 两处语音夹具向增列后的 `auth_sessions` 按位置插入了旧列数。改为显式列名，保留原有断言与旧行的 NULL 语义。P6 的三列位置插入使用独立模拟表，未参与真实 schema 迁移。
- 恢复协调时，持久 gate 已关闭而数据库仍残留活跃行、环境密钥可用的异常状态现在会持久吊销并递增 epoch。补充跨家庭、旧 epoch、终态不可复活、两个独立连接竞争会话/设备槽，以及 SQLite 备份副本上的旧钥拒绝与重置测试。
- 新库与增量迁移的五张设备表 DDL 对齐。原数据库测试从旧表总数升级为 22 张表的精确名称集合，保留其余数据库约束断言。Windows 的两个固定哈希夹具用 Git 原始 LF 字节运行，已验证跟踪内容无变更。

## 实际测试

隔离工作树，Python 3.12.14、SQLite 3.53.1、临时数据库、虚构密钥、替身服务和回环测试。FFmpeg 9.0.2 仅加入本次回归进程的 PATH，xdist 仅用于本地主机并行，不涉及项目依赖变更。

| 检查 | 退出码与结果 |
| --- | --- |
| A1 定向与四项 Web 登录/解锁/语音回归（下列首命令） | 0；18 项与 2 个子测试通过，0 失败，0 跳过 |
| 后端及数据库完整回归（下列第二条命令） | 0；1128 项与 332 个子测试通过，0 失败，0 跳过。Starlette TestClient 弃用警告 |
| H09 合同校验 | 0；75 个 HTTP 样例、11 个候选端点、76 个验收编号，另含边界、能力、执行轨迹、编码及负控 |
| H05 Mock 回归 | 0；43 项通过，0 失败，0 跳过 |
| `git diff --check` | 0 |

原 A1/语音定向首跑为 53 通过、2 失败；独立复现旧库首次登录为 1 失败。完整首跑为 1126 通过、2 失败（表名集合、Windows LF 字节）；定位后两项定点复跑通过，并完成上表完整重跑。

```powershell
python -B -m pytest -q -p no:cacheprovider -c backend/pytest.ini backend/tests/test_device_a1.py backend/tests/test_auth_profiles.py::test_first_web_login_recovers_legacy_auth_schema_after_startup_lock backend/tests/test_child_mode.py::test_enter_child_mode_scopes_access_voice_and_parent_unlock backend/tests/test_voice_api.py::test_prepared_narration_and_child_answer_survive_same_page_feedback_only backend/tests/test_voice_api.py::test_child_grant_scope_expiry_and_revocation
python -B -m pytest -q -p no:cacheprovider -c backend/pytest.ini -n 10 --dist load backend/tests database/tests
python -B hardware/tests/contract/device-draft/validate_examples.py
python -B -m unittest discover -s hardware/tests/mock -v
git diff --check
```

A1 达到本地同步至 #139 的门槛。设备功能默认关闭；本阶段验证备份副本和重置辅助机制，实际运维恢复、媒体清理、代理设置、实板和启用流程留待后续批准与验收。

## 同步主线后的复验

远程 `main` 更新至 `9707838734718ebc3c37921ca035c2a12afe63fa`，以普通合并同步至 A1（`155701ef35097d7a14cebcec7017011ac8e290f1`）。启动恢复保留主线的绘本工坊迁移和事务边界，设备增量迁移先行，持久 gate 协调随后在恢复事务中完成。数据库结构测试保留工坊表及其外键断言。

按上节同一组命令复跑。A1 定向 18 项和 2 个子测试通过，退出 0。后端及数据库完整回归 1,167 项和 334 个子测试通过，退出 0。两组均 0 失败、0 跳过。H09 合同校验和 H05 Mock（43 项）均退出 0。保留 Starlette TestClient 弃用警告。

## 家长注销和管理中心主线更新后的最终复验

主线推进至 `e46db05ebd72ee5c4bab4ac3230da36c55d55118`（合入 #137 和 #132），在 A1 正常合并为 `bbdf203bfc5b6da617ee47604c7a03816ab11d69`。Web 登录和真实认证时间检查保留。账号注销采用主线已有的隐私删除流程。

沿用前述命令。A1 定向 18 项和 2 个子测试通过；后端及数据库完整回归 1,191 项和 334 个子测试通过。两组退出 0，0 失败、0 跳过。H09 合同校验、H05 Mock 43 项和 Git diff 检查均退出 0。另以独立临时库运行 `python -B database/init_db.py` 和 `python -B database/init_db.py --check`，均退出 0，23 张业务表且外键检查通过。Starlette TestClient 弃用警告仍在。
