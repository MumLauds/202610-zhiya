# H10-A4/A5 隔离开发初稿

基线：#139 HEAD `7dce3639412f080f0b8ece0c279e9075b01322d5`（A1 #138 `a34accabc7c9f7e53ab7204054eb4755efa12e4b`）。两 PR 已本地复验，但未合并；本分支以 #139 为 Base，不影响验收分支。最新 main `a32c103762ddfcad5f7957d88d8149800dd6f50e`，较测试主线仅新增路线文档。

## 实现
A4: 独立设备 PAGE_CHANGED 服务，写锁内鉴权、代次收据、revision、真实默认链接、正文投影、同事务事件/来源/收据；成功201、同键重放200、稳定失败、异体409。内部随机键同时检查 interaction_events 和 Web request_executions；Web 公共 replay_session_event 阻断设备键碰撞。设备沿用 A3 的保守禁止已访页后继，自环禁止，Web 原规则不变。此限制需在正式协议实现登记时确认。撤销仍保持 #139 严格近期认证备选。
A5: 读取已经冻结的 SQLite approved_page_media_json 或已有绑定的 released/legacy manifest；重用现有媒体存储路径、身份与 blob 校验约定，不调用可能无界读取或自动补建的 Web pin_version_media/read_pinned_asset_bytes。未绑定 legacy 媒体需既有迁移/修复，绝不回退原图。源文件8MiB、像素800万、manifest2MiB、单进程最多2并发转换，单帧，白底透明合成，等比400×300，RGB baseline JPEG <=256KiB。无设备派生缓存或磁盘临时媒体。每次 assignment 重新转换确认投影能力，存在性能成本；后续需测试轮询耗时，必要时设计有界授权缓存。HMAC 绑定代次/会话/版本/访页/到页事件/固定 blob；新快照复核，ASGI 响应前再查。不能保证网络已发字节收回，反代与真实并发首字节验收仍待完成。
七个 A 路由仅供隔离挂载，正式 main.py 未注册。没有 B、供应商调用、生产改动。

## 待测试
新增6个 A4/A5 定向测试函数：成功重放/冲突/内部键、失败收据、正文边界、真实 JPEG/跨家庭/旧访页、转换中注销、源限制。未执行，不能当作通过。用真实仓库跑 A1-A5 定向及全量回归；补并发 Web/设备同 revision、预留 Web execution 键碰撞、领取/撤销/翻页事务竞态、写失败回滚、同键跨代次、同页重访与媒体句柄失效、ASGI 前最后复核、损坏/超限/CMYK/PNG/WebP/legacy manifest、媒体性能和 H12 实板。A7 补审计、读写限额、定时清理、恢复及运维启停、全错误 no-store、可信代理和默认关闭正式路由方案。A6 家长入口另做。
禁止合并或启用，须先同步上游最终提交、审查测试及发布边界。
## A4/A5 集成验收

远程起点 `d0ce6af95545e8b7f033d9c32616aa194dd156a4`。隔离 Windows 工作树、Python 3.12.14、SQLite 临时库、虚构身份与设备密钥。定向集成测试的模型与语音 Gateway 监控均为零。

- Assignment 隐藏正文不可投影或修订号已到上限的后继。翻页复用同一设备后继与正文判断，保留已记录的稳定 422 和 Web 的既有后继行为。
- 文件快照校验与 Web 已绑定格式对齐，避免采用已被草稿布局取代的旧快照。验证数据库固定快照、legacy 与 released 布局、无绑定拒绝、旧访页和跨家庭拒绝、转换中及 ASGI 响应前撤销。
- 新增实际 SQLite 同 revision 的 Web/设备竞争、收据写入失败整事务回滚、跨配对代次同键和现有 Web execution 键碰撞验证。JPEG 用 Pillow 真解码检查 PNG/WebP/CMYK、白底、宽高、比例、RGB、非渐进、体积与源限制。

| 执行项 | 实际结果 |
| --- | --- |
| A1–A5 与数据库定向 | 退出 0，81 通过，106 个子测试通过，0 失败，0 跳过 |
| Web 阅读 | 退出 0，284 通过，0 失败，0 跳过 |
| Web 受控媒体及绘本 | 退出 0，75 通过，0 失败，0 跳过 |
| Git diff 检查 | 退出 0，无诊断输出 |

```powershell
python -B -m pytest -q -p no:cacheprovider -c backend/pytest.ini -n 6 --dist load backend/tests/test_device_a1.py backend/tests/test_device_pairing_draft.py backend/tests/test_device_a2_a3_integration.py database/tests/test_database.py
python -B -m pytest -q -p no:cacheprovider -c backend/pytest.ini -n 6 --dist load backend/tests/test_co_reading_visit_fixture.py backend/tests/test_coreading_candidates.py backend/tests/test_reading_agent.py backend/tests/test_reading_guidance.py backend/tests/test_reading_history_groups.py backend/tests/test_reading_session.py
python -B -m pytest -q -p no:cacheprovider -c backend/pytest.ini -n 4 --dist load backend/tests/test_controlled_media.py backend/tests/test_storybooks.py
git diff --check
```

测试记录保留 Starlette TestClient 弃用警告。新增测试首轮有两个临时库夹具配置错误，已补齐图片快照状态和页面必填字段，最终全组通过。实板、生产环境的媒体时延和代理链留待后续验收。
