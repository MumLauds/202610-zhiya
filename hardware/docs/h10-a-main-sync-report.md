# H10-A 主线同步与合并前验收

验收日期为 2026-12-02（Asia/Shanghai）。同步的 `main` 为 `a5baea75ceb7f025f8e1b48df7af758d81dd0bad`，含绘本工坊插画可靠性改造 #142。隔离 Git worktree 按 `main → #138 → #139 → #140 → #141` 依次正常合并，保留原有提交。主线合并自动保留 `database/schema.sql` 的工坊列及重试索引和 H10 设备表，在 `useZhiya.js` 中自动保留工坊状态更新和设备被动读取。对照该 `main`，`workshop_migration.py`、`story_media.py`、工坊任务实现和账号删除服务内容一致。

对 #140 的历史测试文件末尾多余空行做了单行修整。向 #141 同步时该行与后续新增测试相邻，按 #141 的完整测试文件解决冲突。同步后的 #141 与全量测试候选 `78cb5c7d01f519766086d76390c89504c0f642b1` 的跟踪树相同，最终提交另加入本验收文档及浏览器、性能测试资产。

## 独立分支回归

| PR | 同步后测试提交 | 退出码、结果 |
| --- | --- | --- |
| #138 | `48d4f8caa4ed597993bf170fdf4a0e02013d21f7` | 0，57 项与 106 个子测试通过 |
| #139 | `570bd86d3441a8a89b5664b4131423381b561a05` | 0，105 项与 106 个子测试通过 |
| #140 | `4e0431863da6a04019e4c76f69e73c4fd122e97f` | 0，154 项与 106 个子测试通过 |

```powershell
$common = @('backend/tests/test_device_a1.py', 'backend/tests/test_workshop_jobs.py', 'backend/tests/test_guardian_deletion.py', 'database/tests/test_database.py')
$pairing = @('backend/tests/test_device_pairing_draft.py', 'backend/tests/test_device_a2_a3_integration.py')
# #138
python -B -m pytest -q -p no:cacheprovider -c backend/pytest.ini -n 3 --dist load @common
# #139
python -B -m pytest -q -p no:cacheprovider -c backend/pytest.ini -n 3 --dist load @common @pairing
# #140
python -B -m pytest -q -p no:cacheprovider -c backend/pytest.ini -n 3 --dist load @common @pairing backend/tests/test_controlled_media.py
```

## #141 整合回归

本机以 Python 3.12.14、FFmpeg 9.0.2、临时 SQLite、回环 HTTPS 和合成身份执行。浏览器使用 Chrome 158，移动使用 iPhone 13 参数。真实供应商调用数为零。

| 检查 | 退出码、结果 |
| --- | --- |
| 后端与数据库完整 Pytest | 0，1,279 项与 334 个子测试通过 |
| 设备、工坊、账号删除、受控媒体和数据库定向 | 0，163 项与 106 个子测试通过 |
| H09 合同 | 0，75 个 HTTP 样例、11 条路由、76 个验收编号及其他边界和负控 |
| H05 Mock | 0，43 项通过 |
| 前端 Vitest | 0，38 文件、578 项通过 |
| 移动 Node 测试 | 0，17 项通过 |
| 默认公开构建与隔离构建 | 各 0，分别生成桌面及移动入口 |
| Chrome 隔离配对与默认入口 | 桌面及移动各两项，均退出 0 |
| 临时库初始化与结构检查 | 各 0，24 张业务表、外键检查通过 |
| 旧版库组合迁移 | 0，使用 #142 前的真实 schema 重复执行两次启动恢复，旧工坊任务数据保留，重试索引和工坊列与新库一致。旧登录行认证时间保持 NULL，设备门禁关闭，外键检查通过。 |
| 合成 JPEG 进程内性能 | 0，Assignment 和媒体各 12 次。中位耗时 94.11 / 212.09 ms，最大 348.61 / 473.86 ms，输出 JPEG 21,972 字节。 |
| Git 差异检查 | 0，无诊断输出 |

计数型最终测试均 0 失败、0 跳过。有既有 Starlette TestClient 弃用、Vite 构建块大小和 Windows 回环连接关闭提示。初次移植脚本时，Playwright 拦截转发使用了独立网络客户端，未继承 Chrome 的证书例外。最终脚本统一使用仅信任临时证书的本地 HTTP 客户端转发，两端复跑通过。

```powershell
python -B -m pytest -q -p no:cacheprovider -c backend/pytest.ini -n 8 --dist load backend/tests database/tests
python -B -m pytest -q -p no:cacheprovider -c backend/pytest.ini -n 5 --dist load backend/tests/test_device_a1.py backend/tests/test_device_pairing_draft.py backend/tests/test_device_a2_a3_integration.py backend/tests/test_workshop_jobs.py backend/tests/test_guardian_deletion.py backend/tests/test_controlled_media.py database/tests/test_database.py
python -B hardware/tests/contract/device-draft/validate_examples.py
python -B -m unittest discover -s hardware/tests/mock -v
npm --prefix frontend ci
npm --prefix frontend test
npm --prefix frontend run test:mobile
npm --prefix frontend run build:public
npm --prefix frontend run check
python -B database/init_db.py
python -B database/init_db.py --check
git diff --check
```

浏览器和媒体复测命令见 [H10-A 浏览器与媒体验收](../tests/integration/h10-acceptance.md)。两端在设备翻页及被动同步监测窗各有 4 次 GET、0 次 Web 写、0 次模型和 0 次语音调用。后台清除通过 Chrome 中注入的可见性事件验证。摄像头扫码、实体手机与原生后台、实板、可信代理与访问日志、审计聚合和生产恢复演练仍待完成。两端设备功能默认关闭，等待独立代码审查。
