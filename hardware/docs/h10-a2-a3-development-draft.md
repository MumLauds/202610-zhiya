# H10-A2 / A3 预开发（堆叠在 #138 之上）

基线：H09 已批准 `e7a0597`；A1 Draft #138 `a0b9ba5cfa827e5f3cf50e3963b840b819f36be4`。本分支独立，不能绕过 A1 验收或直接合入 main。

## 隔离集成范围

- A2 的四个配对路由仅在隔离 TestClient 显式挂载。家长写入复用 Cookie 与 CSRF 验证，签发和撤销采用 H09 留待安全签字的严格 5 分钟近期认证备选。查询使用当前家长账号，旧授权的有效性仍绑定原签发 Web 会话。原键重放只返回状态，领取成功只下发一次凭证。
- 滚动 60 秒的持久限流按来源 10 次领取、家长 5 次签发和待领代次 5 次错误证明执行，服务级 120 次是隔离测试候选。错误设备 ID 不扣目标待领次数。ASGI peer 之外的代理可信链及生产阈值留待审批。
- SQLite 触发器与业务变化同事务撤销设备授权。自然到期以实际授权截止时间计算 24 小时保留窗口。会话、档案和家长账号删除均复用现有清理逻辑，增量设备表的清理受迁移状态保护。定期清理和备份恢复的正式运行流程留给 A7。
- A3 仅提供事务内鉴权和 Assignment 投影。能力全为 `UNAVAILABLE`，`capabilityRevision` 为 0。正文限制为 768 UTF-8 字节，仅投影当前页。可见事件收据须同时属于当前配对、会话、版本和来源代次。图像引用固定为 null，等待 A5 核验。正式应用维持原有路由。

## 下一步（依赖次序）
A4：在 reading_sessions.save_reading_event 与设备端共享纯合法后继谓词，独立设备 receipts/origins，同一 BEGIN IMMEDIATE 内先鉴权、再查收据、再比较 revision、写事件/修订/来源/收据。Web replay_session_event 及所有可能写 interaction_events 的入口必须检查与设备内部键碰撞，确保泛化 409、无额外写/500；保留 API-013 现有 CHILD 投影，家长侧只可选最小来源提示。不得用 Web Principal 伪装设备。
A5：实际复用 story_media.read_pinned_asset_bytes 的已核验固定快照，独立 HMAC 句柄绑定 pairing generation/session/version/page/arrival；有界 RGB baseline JPEG 转换，首字节前新快照复核。Pillow 依赖/尺寸/源字节/像素/并发/内存及日志限额待核实。
A6：桌面 ReaderPage.vue 和移动 ReaderView.vue 的现有阅读状态机内加扫码/粘贴配对入口、失效提示及被动同步；严禁轮询触发 STARTED/追问/付费。不得独立重写阅读页。
A7：完整真实 schema 新旧库/迁移并发/全量回归、代理可信链、限流、脱敏审计/保留期、恢复/停用操作手册与演练、HTTP 错误 no-store（包括异常和未知设备路由）、设备媒体和实板验收。A2 当前未实现完整审计、读频限额和运维启用/停用入口；不会自动注册路由。A1 若改动，先审查其最终提交，再重基或合并到此分支，处理差异。不得直接使用本分支生产部署，不调用真实供应商，H10-B 保持阻塞。

## 本地验证报告（2026-12-01）

代码复验基线为 `e46db05ebd72ee5c4bab4ac3230da36c55d55118`，#138 已验证 HEAD 为 `a34accabc7c9f7e53ab7204054eb4755efa12e4b`，以普通合并同步至 #139（`02e60ac37fbee837673c45f30cd117b889e49afc`）。最后核对的远程 `main` 为 `a32c103762ddfcad5f7957d88d8149800dd6f50e`，其后续增量为 #126 工程路线文档，无本轮测试路径或运行代码变动。

### 缺陷与修复

- HTTP 初稿接受两个互相冲突的 Content-Type，撤销使用无近期认证的有效 Cookie 也返回 204。修复后拒绝歧义媒体类型，撤销在核对所有权后读取当前 Web 会话的真实认证时间。配对签发重放使用该家长自己的幂等证据，即使原固定版本已撤回也不会再次签发或返回秘密。
- 延迟超过 24 小时首次结算会额外保留自然到期代次和签发收据。按实际截止时间清理，已过保留期的查询返回 `pairing:null`。版本状态合法性按来源类型检查，状态恢复也不复活原代次。
- 初稿的 Assignment 投影依赖调用方传入鉴权主体和任意形式合法的媒体键，收据选择仅按配对主键。现在同一数据库快照完成设备鉴权与投影，匹配真实翻页事件和来源代次，阻断跨家庭与旧代次收据，固定返回空媒体引用。已访页不会作为默认后继返回。
- 最新 Web 账号注销主线会在旧备份迁移前重放删除。复现了无设备表的备份报错，清理函数现在按设备 DDL 是否已安装运行设备前置步骤，随后复用既有删除顺序。用实际账号删除和备份重放验证另一家庭的数据仍可保留。
- 数据库测试的精确表名集合补记 A2 的持久限流表。旧工作树首轮完整回归发现固定 SHA 的 Windows 夹具换行仍为 CRLF。恢复为 Git 中已有的 LF 字节后点测通过，提交差异为空。

### 实际结果

所有命令运行于隔离工作树，Python 3.12.14、SQLite 3.53.1、临时数据库、虚构家庭与密钥。TestClient 监控模型及语音 Gateway 调用数为零。并发测试使用线程同步和两个独立 FK 开启的 SQLite 连接，覆盖单会话、跨家庭安装槽、同码重复领取、领取与撤销串行。FFmpeg 9.0.2 与 pytest-xdist 3.8.0 仅用于本机测试。

| 区分 | 退出码及结果 |
| --- | --- |
| A1/A2/A3 与数据库定向复验 | 0，68 项及 106 个子测试通过，0 失败，0 跳过 |
| 后端及数据库完整回归 | 0，1,239 项及 334 个子测试通过，0 失败，0 跳过 |
| H09 合同样例校验 | 0，75 个 HTTP 样例、11 个候选路径、76 个验收编号，另含编码、授权、执行轨迹与负控 |
| H05 Mock | 0，43 项通过，0 失败，0 跳过 |
| 临时库初始化和 schema 检查 | 两条命令均退出 0，24 张业务表，外键检查通过 |
| `git diff --check` | 0 |

早期签发/数据库基线首跑 13 通过、1 失败。HTTP 重认证、重复 Content-Type 和延迟结算分别定点失败后通过。旧工作树完整回归的 1,213 通过、1 失败来自上述 LF 夹具，修复检出字节后定点通过。家长注销旧备份用例首跑 1 失败，修复后单测退出 0。完整回归留有 Starlette TestClient 的既有弃用警告。

```powershell
python -B -m pytest -q -p no:cacheprovider -c backend/pytest.ini backend/tests/test_device_a1.py backend/tests/test_device_pairing_draft.py backend/tests/test_device_a2_a3_integration.py database/tests/test_database.py
python -B -m pytest -q -p no:cacheprovider -c backend/pytest.ini -n 10 --dist load backend/tests database/tests
python -B hardware/tests/contract/device-draft/validate_examples.py
python -B -m unittest discover -s hardware/tests/mock -v
python -B database/init_db.py
python -B database/init_db.py --check
git diff --check
```

本地结果可进入复审。Web 和移动端沿用既有入口。本轮覆盖其共用后端流程，桌面与移动浏览器界面留待后续联调。设备端正式挂载、代理可信链、审计/留存、生产恢复演练、A5 媒体与实板验证仍待后续交付，设备功能保持关闭。
