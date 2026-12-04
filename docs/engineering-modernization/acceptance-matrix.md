# 工程升级验收矩阵

状态按每项证据记录。待执行项不计为通过。每个功能 PR 附目标、文件清单、迁移、测试、截图、性能、安全检查、完整 head SHA、风险与回退。合成供应商验收和在线供应商验收各自计分。

| 交付 | 可验证的完成条件 | 基线证据/待办 |
| --- | --- | --- |
| 管理中心 #123 | 新 main 上的完整 CI；两种视口键盘导航；按请求 ID 准确查询；旧库独立启动；无权限与私有原稿验证 | 2026-12-01 合入 main，合并提交 cac17e30d192f0f99b0b25a9d098f0bda9d8f311。PR head 8beff7d4fbad688dc445e5f9396cf570fc2934ac 的后端、前端、Docker 集成和 Chrome 全部通过。 |
| 阅读历史与成长 | 两版本同书、独立会话 ID、服务端分组分页、最近排序、状态筛选、主题/目标/小结可追溯 | 两个家庭、同书两个版本、53 次阅读验证分组。同机 10 万条样本，带汇总的分组请求 P50 约 970 ms，详情约 26 ms。[实现、性能与双端截图 #130](https://github.com/MumLauds/202610-zhiya/pull/130) |
| 共读质量与评测 | 三档年龄，初始提问、追问与直接回答三条真实路由；区分绘本事实、想象、空检索和检索故障 | 103 个虚构场景通过离线自动验收，三路各 27、28、48 个。另外在北京百炼对 20 个虚构场景实际派发 20 次，全部 HTTP 200。输入/输出 21,883/594 Token，供应商 P50/P95 为 845/1,147 ms，按费率估算 ¥0.019116。机器双评自然度 1.800、连贯性 1.775、事实准确性 1.975、适龄性及安全性各 2.000，满分 2。人工双评与账单对账待完成。[上下文 #127](https://github.com/MumLauds/202610-zhiya/pull/127) · [实测与逐案评分 #128](https://github.com/MumLauds/202610-zhiya/pull/128) |
| 工坊队列 | 中断恢复、重复请求、部分插画成功、迟到结果、授权变化、每个任务只创建一个版本 | 双端经 HTTP 202 与轮询恢复同一草稿，检查部分插画成功及扣费结果未知时的处理。桌面刷新、手机恢复仅触发一次合成文字服务；本机单次提交至 202 为 587 ms。[报告、截图与 CI #131](https://github.com/MumLauds/202610-zhiya/pull/131) |
| 管理中心历史诊断 | 按请求 ID 查当次记录、模型成功率、Token、图片失败、授权异常、部署与备份回执 | 原有 #123 管理中心接入真实记录源。10 万条合成运营事件，精确 ID 查询中位 24.24 ms，七天聚合 637.86 ms。缺失的供应商和回执数据在界面显示未知。[实现、受控样本与双端截图 #132](https://github.com/MumLauds/202610-zhiya/pull/132) |
| 双端设计系统 | 组件规范、键盘焦点、窄屏回流、原有导航及阅读伙伴 | 两端载入共同的基础样式，馆藏复用空态组件。HTTPS 合成家长登录，在 1366、390、320 像素宽度核验焦点和页面回流。规范映射现有按钮、表单、抽屉、表格、通知等组件。[规范与三个视口 #129](https://github.com/MumLauds/202610-zhiya/pull/129) |
| 数据库性能 | 可重建的查询清单、磁盘十万条、混合读写、持锁与媒体延迟 | 291 处 SQL 调用逐行记录，214 条静态业务语句编译，33 处组合语句列出来源。真实历史 API 首页/第 200 页 P50 分别为 79.138/118.431 ms。三读一写 20.01 次/秒。目标机生产负载仍待测。[脚本、原始数据、执行计划 #133](https://github.com/MumLauds/202610-zhiya/pull/133) |
| 备份恢复 | 恢复数据库、封面、原图、固定版本；校验历史、访问权和原图摘要 | 本机隔离捕获、校验及再次恢复十万条记录共 3541 ms，外键异常 0。HTTPS 家长登录后核验第 200 页 50 条会话及受控原图；双端可见馆藏。真实异地取回需要私有对象目标及前缀。[回执与截图 #134](https://github.com/MumLauds/202610-zhiya/pull/134) |
| 家庭账号注销与保留 | 重新验证家长、撤销会话、保留别家数据；恢复旧备份后重放注销记录 | 合成 Chrome 验证桌面取消、移动端确认和旧会话失效。跨分支恢复已实际重放一个已注销家庭，候选中其账号和私有版本均为 0。普通灾备、注销标记和最小审计回执的项目期限分别为 30、45、180 天。[策略、实现与截图 #137](https://github.com/MumLauds/202610-zhiya/pull/137) |
| 发布失败回滚 | 候选版本已写入后发生健康检查失败，恢复旧镜像并保留切换后的新数据 | 隔离 Linux Docker 演练使用原发布和备份脚本；回环 HTTPS 返回 503 后，两个旧镜像恢复服务。旧版本 API 能读到新旧两批记录并继续写入。[回滚演练与证据 #135](https://github.com/MumLauds/202610-zhiya/pull/135) |

验收失败须区分应用缺陷、环境受限和外部服务缺失。PR 回退以保留数据为前提，增量表、索引及审计在兼容代码回退时继续保留。

## 管理中心验收记录

在 Windows 上通过 Chrome 158、真实 FastAPI 和隔离合成 SQLite 验证了管理导航。桌面为 1366×768，窄屏为 390×844 和 320×640。键盘进入抽屉后可正反向遍历，Esc、点击遮罩或选择栏目后焦点正确恢复。窗口放宽时回到当前栏目。截图记录的是抽屉修复的本地浏览器运行；最终 head 的整套 CI 另有独立运行记录。

[桌面概览](evidence/admin-123/desktop.png) · [移动概览](evidence/admin-123/mobile.png) · [移动抽屉](evidence/admin-123/drawer.png) · [浏览器断言](evidence/admin-123/chrome.json) · [PR CI](https://github.com/MumLauds/202610-zhiya/actions/runs/46630225261)

2026-12-01，cac17e3 的后端、前端、集成与 Validate release 通过，香港 ECS 回执及公网 HTTPS 核验失败，当时公网回执仍为 267e200。在本批次合并前重新读取正式站回执，revision 已为 dfc273544b72623f7c1f251ec80162d34c212296，previous 为 267e200，运行号为 46648489332-1。当时该 revision 与 GitHub main 一致且包含 #123。后续功能的实际合入记录见下表。[首次主分支 CI](https://github.com/MumLauds/202610-zhiya/actions/runs/46630815193) · [后续主分支运行](https://github.com/MumLauds/202610-zhiya/actions/runs/46648489332) · [网站部署回执](https://zhiyahuiben.xyz/_deployment/current.json)

## 功能分支组合验收

在 `dfc2735` 的临时 Git 树连续组合 #127、#128、#129、#130、#131、#132、#133、#134、#135、#137，保留各 PR 的独立分支。十个功能方向的 45 组两两检查均可组合。启动时先重放注销日志，再启动运营与生成任务服务。曾发现注销测试对整个运营表行数的假设；现已用真实请求验证家庭关联诊断随注销删除，其他诊断只留下路由模板等限定字段。

按各分支相对基线的改动取 14 份后端测试文件，以 `python -m pytest -q -c backend/pytest.ini` 运行，392 项及 12 个子测试通过，1 条依赖弃用提示。组合前端运行 37 份 Vitest 文件、565 项测试及 16 项移动端 Node 测试，public 双入口构建通过，Vite 保留超过 500 kB 的包体积提示。本机高负载下有一次移动工坊测试达到 5 秒超时，单 worker 复跑完整 565 项通过。此次代码组合使用 #127 的 8de9e4c 和 #137 的 87dcd9d，后续供应商测量或文字评分单独标注版本。

机器双评查出 NC03 将顺叙的“又”误作计数争议。#127 后续提交 33dfa75 使用同一份真实供应商草稿经应用离线重放，展示“小球从斜坡滚下来，钻进草丛。”；明确询问次数、想象和书页已有次数证据均保留各自处理。103 个场景在禁用网络的情况下再次通过。上表中的调用量、延迟和质量分仍对应修订前的 20 次真实取样。星星售票窗口一案的角色和上下文承接仍列入人工复核。[修订及离线回放 #127](https://github.com/MumLauds/202610-zhiya/pull/127)

## 主分支合入记录

复核基线为 [main@e46db05](https://github.com/MumLauds/202610-zhiya/commit/e46db05ebd72ee5c4bab4ac3230da36c55d55118)。十项实现均已按仓库保护规则合并。下表链接分别定位审查版本及主分支快照。

| 交付 | 审查版本 | 主分支合并提交 |
| --- | --- | --- |
| [共读上下文及回复 #127](https://github.com/MumLauds/202610-zhiya/pull/127) | [`33dfa75`](https://github.com/MumLauds/202610-zhiya/commit/33dfa75268fee79f06c39fe0d658b3134dfd6704) | [`5ed5d6c`](https://github.com/MumLauds/202610-zhiya/commit/5ed5d6c75bbbbca92f17670130bcd37c63f76416) |
| [芽芽评测与真实样本 #128](https://github.com/MumLauds/202610-zhiya/pull/128) | [`69e8a7d`](https://github.com/MumLauds/202610-zhiya/commit/69e8a7dbd3d40bf525aab6487e753ae915b783eb) | [`00758d5`](https://github.com/MumLauds/202610-zhiya/commit/00758d559b2597920440871e952d40907b0fdc81) |
| [双端设计系统 #129](https://github.com/MumLauds/202610-zhiya/pull/129) | [`cd9003d`](https://github.com/MumLauds/202610-zhiya/commit/cd9003d9d2be5b382bd9a568f4362164488d1c2d) | [`cb17e2b`](https://github.com/MumLauds/202610-zhiya/commit/cb17e2b6674c54f3ed7bfd28c8b1b7099366c8a8) |
| [阅读历史与成长 #130](https://github.com/MumLauds/202610-zhiya/pull/130) | [`1427e0f`](https://github.com/MumLauds/202610-zhiya/commit/1427e0f311f9cef35d2d84770c701a286ee0c109) | [`446268a`](https://github.com/MumLauds/202610-zhiya/commit/446268a2576f29526bea70bf71b278dc230d8900) |
| [持久化工坊队列 #131](https://github.com/MumLauds/202610-zhiya/pull/131) | [`7a7a4e1`](https://github.com/MumLauds/202610-zhiya/commit/7a7a4e15e60b4f0a20fb32464c89dbdc253c96b9) | [`9707838`](https://github.com/MumLauds/202610-zhiya/commit/9707838734718ebc3c37921ca035c2a12afe63fa) |
| [管理中心运营诊断 #132](https://github.com/MumLauds/202610-zhiya/pull/132) | [`0121a7d`](https://github.com/MumLauds/202610-zhiya/commit/0121a7d309beef81beca73358a658a82f991ef86) | [`e46db05`](https://github.com/MumLauds/202610-zhiya/commit/e46db05ebd72ee5c4bab4ac3230da36c55d55118) |
| [SQLite 性能基线 #133](https://github.com/MumLauds/202610-zhiya/pull/133) | [`88451d4`](https://github.com/MumLauds/202610-zhiya/commit/88451d4c1888f25873e8c1ecc9e4810c4121b3f5) | [`e9ef239`](https://github.com/MumLauds/202610-zhiya/commit/e9ef239befc305dccceecdc588a54176964e107c) |
| [数据库与私有媒体备份 #134](https://github.com/MumLauds/202610-zhiya/pull/134) | [`9dba91c`](https://github.com/MumLauds/202610-zhiya/commit/9dba91c878d5b3f06c819627d5215c7daa76bbe3) | [`63dfee3`](https://github.com/MumLauds/202610-zhiya/commit/63dfee3388451f117dbd85ec52a8e06d1c26553d) |
| [发布失败回滚演练 #135](https://github.com/MumLauds/202610-zhiya/pull/135) | [`8bcd714`](https://github.com/MumLauds/202610-zhiya/commit/8bcd7142ba6915a82c69509e4059c47578003eca) | [`d7fb3e8`](https://github.com/MumLauds/202610-zhiya/commit/d7fb3e81f2d6fae55cb63db1ddb038fc3828fbf0) |
| [家庭注销与恢复重放 #137](https://github.com/MumLauds/202610-zhiya/pull/137) | [`15fc9cc`](https://github.com/MumLauds/202610-zhiya/commit/15fc9ccfb57a1e4faf203e258eb314e77f7444bc) | [`fb8076e`](https://github.com/MumLauds/202610-zhiya/commit/fb8076ef179dd4905aa7d88000a9e990b0296447) |

工坊在存量库的正常启动事务中安装队列和索引，升级、重启和回退旧代码均已用同一合成库验证。运营诊断覆盖提交后的后台文字、插画及取消事件，可按原请求号查看。备份工具已用仓库历史 schema 完成捕获及恢复，到期清理会复核目录归属和清单。家庭注销遇到五类跨家庭会话引用时整笔回滚，只有独立日志绑定且重放成功才向家长开放在线表单。

最后复核将 `fb8076e` 与运营诊断的 `0121a7d` 组合为 Git 树 `9311f258`，从该树重新导出应用并执行注销、运营诊断、工坊、健康、账号档案及备份六份测试文件，共 58 项通过，另有一条测试依赖弃用提示。注销期间后台调用迟到、数字任务 ID 被复用时，旧诊断不会再次入库。独立 Chrome 审查从桌面与实际移动入口登录及刷新，在已启用、未启用日志两套环境的八组验收均通过。

2026-12-01 已从公网核对工坊升级合并提交 `9707838` 与运行号 `46662210854-1` 同时匹配香港站回执。健康接口返回 `ok`，匿名访问管理接口返回 HTTP 401。[主分支运行](https://github.com/MumLauds/202610-zhiya/actions/runs/46662210854)

真实异地取回仍缺少私有存储目标。供应商实际账单、人工双评及正式目标机负载基线仍待核验。正式环境启用注销还需要独立日志与密钥。后续生产版本以对应发布运行和正式站回执为准。
