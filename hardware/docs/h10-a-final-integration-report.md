# 知芽 H10-A 最终集成与持续验证

## 整合范围

验收日期为 2026-12-02（Asia/Shanghai）。独立 Git worktree 以重新获取的远程提交为准。

| 远程引用 | 开始时 SHA |
| --- | --- |
| main | `ebe44cda35a676e720ea6f7999fb292d3fbc13c0` |
| #138 | `48d4f8caa4ed597993bf170fdf4a0e02013d21f7` |
| #139 | `9958c5c9b667ba68d1a65997c0f2f84ffa5adacd` |
| #140 | `4e0431863da6a04019e4c76f69e73c4fd122e97f` |
| #141 | `3e4029d591d38d151e18d8d7ce12d6d56196c370` |

`#138` 已由 main 的普通合并包含。最新 `#139` 已包含最新 main，`#140` 已是 `#141` 的祖先。本轮将最新 `#139` 普通合入 `#141`，合并提交为 `9ff8e37d6c9e10028133550a0637c4968fbcadfa`。最新 main 与四条 PR 的起始 HEAD 均可从集成分支追溯。`#141` 已改以 main 为 Base。

最终整合代码 HEAD 为 `448745ed6b1d4dc5c27633c97835de0f4ef91972`。本报告的单独提交只追加文档。远程最终 HEAD 和该 HEAD 的检查由 [#141 的提交](https://github.com/MumLauds/202610-zhiya/pull/141/commits)及 [Checks](https://github.com/MumLauds/202610-zhiya/pull/141/checks) 显示。

`reading_sessions.py` 的真实冲突只在导入区，保留主线的报告上下文，同时保留 A4 翻页谓词和 A6 的只读同步依赖。`schema.sql` 保留主线 `details_json`、工坊列和重试索引以及 H10 设备表与约束。`reading_reports.py`、报告内容与成长记录服务、`story_media.py`、`workshop_jobs.py` 对照最新 main 无差异。桌面 `ReaderPage.vue`、移动 `ReaderView.vue` 和 `useZhiya.js` 保留阅读主线及设备接入，两端真实浏览器复验通过。

## 本地验收

Windows 隔离 worktree，Python 3.12.14、Node 24、FFmpeg 9.0.2 和 Chrome 158。使用临时 SQLite、循环地址 HTTPS 和合成身份。每个独立浏览器和媒体测量进程现场生成设备专用密钥。无真实供应商调用。

| 检查 | 退出码 | 实际结果 |
| --- | --- | --- |
| 后端与数据库完整 Pytest | 0 | 1,328 通过及 334 子测试，0 失败、0 跳过 |
| H10-A、受控媒体和数据库定向 | 0 | 126 通过及 106 子测试，0 失败、0 跳过 |
| H09 | 0 | 校验 75 个 HTTP 样例、11 条路由、76 个验收编号，含编码与负控 |
| H05 Mock | 0 | 43 通过，0 失败、0 跳过 |
| npm ci | 0 | 安装 121 个依赖包；审计报告 5 项中等严重性提示 |
| npm test | 0 | 39 文件、582 通过，0 失败、0 跳过 |
| npm run test:mobile | 0 | 17 通过，0 失败、0 跳过 |
| 默认公开和隔离构建 | 各 0 | 分别生成桌面及移动入口，构建器没有测试计数 |
| 默认入口关闭和隔离配对浏览器 | 各 0 | 桌面和移动各 2 个场景通过，0 失败、0 跳过 |
| 新库初始化与检查 | 各 0 | 24 张业务表，外键检查通过 |
| 旧库组合迁移 | 0 | 1 场景通过。两次启动恢复后仍保留旧工坊任务及阅读小结，新库列和索引一致，旧登录行认证时间仍为空，设备门禁关闭 |
| JPEG 功能和性能 | 0 | Assignment 和媒体各 12 次成功。中位数 120.72 / 204.38 ms，最大 133.39 / 344.10 ms。实际解码为 400×267 RGB Baseline JPEG，21,972 字节 |
| 既有 CI 路由测试 | 0 | 5 通过，0 失败、0 跳过 |
| actionlint 和 Git 差异检查 | 各 0 | 无诊断输出 |

浏览器覆盖签发、领取、设备翻页、撤销、签发响应丢失与迟到及账号切换。后台清除以浏览器注入的可见性事件验证。两端各观测 4 次被动 GET、0 次 Web 写、0 次模型调用、0 次语音调用。本地 H05 初次在多套件并行运行时出现 `MemoryError`，串行全组复验结果见表。迁移脚本首轮发现合成夹具使用了错误列名，按真实历史 schema 更正夹具后全组通过。

```powershell
python -B -m pytest -q -p no:cacheprovider -c backend/pytest.ini -n 8 --dist load backend/tests database/tests
python -B -m pytest -q -p no:cacheprovider -c backend/pytest.ini -n 4 --dist load backend/tests/test_device_a1.py backend/tests/test_device_pairing_draft.py backend/tests/test_device_a2_a3_integration.py backend/tests/test_controlled_media.py database/tests/test_database.py
python -B hardware/tests/contract/device-draft/validate_examples.py
python -B -m unittest discover -s hardware/tests/mock -v
python -B -m unittest discover -s infra/ci
npm --prefix frontend ci
npm --prefix frontend test
npm --prefix frontend run test:mobile
npm --prefix frontend run build:public
python -B database/init_db.py
python -B database/init_db.py --check
python -B hardware/tests/integration/h10_check_database.py
python -B hardware/tests/integration/h10_measure_media.py
actionlint -no-color .github/workflows/hardware-ci.yml
git diff --check refs/codex/h10-a-final/main HEAD
```

数据库命令使用一次性 `ZHIYA_DB_PATH`，默认构建移除配对环境变量。隔离构建及四项浏览器运行的完整命令见 [测试资产说明](../tests/integration/h10-acceptance.md)。

## GitHub Actions

以下为集成代码 `448745ed6b1d4dc5c27633c97835de0f4ef91972` 的实际 PR 运行。

| 工作流 | Job 结果 |
| --- | --- |
| [Hardware validation #2](https://github.com/MumLauds/202610-zhiya/actions/runs/46818114764) | Device contracts, database and media 成功；Desktop and mobile device pairing 成功 |
| [Hardware validation #1（分支推送）](https://github.com/MumLauds/202610-zhiya/actions/runs/46818107126) | Device contracts, database and media 成功；Desktop and mobile device pairing 成功 |
| [Hong Kong deployment #368](https://github.com/MumLauds/202610-zhiya/actions/runs/46818114779) | 选择任务、后端数据库、前端移动、隔离集成、浏览器与发布检查均成功；香港生产核验跳过 |

Linux 专项运行通过 126 个定向测试、106 个子测试，以及 H05 的 43 个测试。Chromium 159 的两个默认场景和两个隔离场景均通过，两个隔离场景的被动写、模型及语音调用均为零。媒体测量 12 次 Assignment 中位数 122.61 ms，12 次媒体中位数 123.49 ms。性能数据只作诊断。

## 日常使用

- `Hardware validation` 对相关 PR 的打开、重新打开、更新、转为可审查和编辑运行。`feat/hw-*` 与 `integration/hw-*` 分支更新相关文件时也运行。路径覆盖硬件、后端、数据库、双端前端、种子、知识库、合同与浏览器夹具，并排除硬件分支仅改 `hardware/docs/` 的推送。同一 PR 或同一推送分支较旧的专项运行会被取消。
- ChatGPT 网页端可以把修复正常提交到 #141 的开发分支，打开 PR 的 Checks，按失败的 job 进入具体步骤查看诊断，并核对运行的 HEAD。修复后再次正常推送，由该提交自动触发验证。默认分支包含工作流后也可到 Actions 的 Hardware validation 使用 Run workflow，选择要查的分支。
- 专项 CI 使用 Linux 临时环境、临时 SQLite 和合成数据，权限为 `contents: read`，无需生产密钥，且没有部署步骤或凭证制品上传。默认的香港发布工作流、服务器和生产数据库架构继续沿用。
- `#139`、`#140` 保留待审。等 `#141` 独立审查批准并由人工完成合并后，再核对提交已进入 main，并由负责人员按替代关系处置前两条 PR。

摄像头扫码、实体手机与原生后台、ESP32 实板、可信代理链、审计聚合及生产恢复演练仍待专项验收。设备功能默认关闭，`#141` 保持 Draft，等待最终审查。
