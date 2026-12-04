# H10-A6/A7 隔离开发初稿与交接

基线 #140 `d0ce6af95545e8b7f033d9c32616aa194dd156a4`，依赖 #139、#138。最新 main `a32c103762ddfcad5f7957d88d8149800dd6f50e`。只在堆叠 Draft 中开发，不改生产配置。

## A6
桌面 ReaderPage 和移动 ReaderView 共用 DevicePairingPanel。默认隐藏（仅隔离构建显式 VITE_ZHIYA_DEVICE_PAIRING_UI=true），家长当前 IN_PROGRESS PARENT_CHILD 会话可手动粘贴公开串、重算短纹、确认、签发一次性码、状态查询及撤销。仅内存保存一次性码，隐藏/卸载/过期/领取/异常清除，不持久化、不自动重发、不自动撤销另一代次。当前无摄像头扫描器；公开串粘贴入口足以进行隔离开发，扫码实测仍待补。严格撤销近期认证备选保留，待安全签字后按批准策略统一。

活跃/待领时每3秒查询一次，隐藏/离开/终态/失败停止；失败手动核对。只在 ACTIVE 且空闲时调用纯只读同步。原 refreshReading/reconcile 会补发写请求，故单独实现 refreshDeviceReading，复用 API-013 的可选 view=device-sync（新增实现候选，须登记和审查）。只允许隔离挂载、有效 gate、本人家长及有效 active 配对，不执行授权结算/报告派发。家长 API-013 事件仅追加 source=DEVICE，不给 CHILD 或其他身份、设备代次、密钥。桌面自动 INITIAL 和两端自动朗读预准备在设备来源访页跳过，主动家长操作保留。必须在浏览器端验证被动更新的 watcher、旧响应、切页、离开、录音、手动操作及账号切换。

## A7
显式 create_app(isolated_device_routes=True) 可用于测试，正常 app=create_app() 不注册七个设备路由。进程 ZHIYA_DEVICE_API_ENABLED 默认关闭、数据库 gate 默认关闭；二者及隔离路由均需满足。前端 VITE gate 不作为安全授权。仅测试/隔离，生产仍未开放。主中间件所有设备路径和 device-sync 响应 private,no-store；媒体路径 nosniff；用已有 operational_events 记录模板路径、状态和请求标识，不记录正文/凭证/媒体键；成功高频读取跳过独立审计记录，聚合指标及隐私审计留待完整验收。源限流继续由 ASGI peer 决定，部署前必须确认可信反代和禁 raw URL 日志。

新增持久速率预算候选：每代次 assignment 60、media 30、event 20/分钟，全局请求 1200/分钟，复用带索引的限流表，独立于配对 120/分钟预算；尚未压力测，不是生产配置。速率计数不存真实地址、令牌或代次明文。每次实际设备业务事务仍重新鉴权。定时维护在启动、既有小时任务及隔离挂载时每30秒运行，清理到期代次/限流/24h终态收据，关闭时持久撤销；失败不自动启用。部署/恢复必须停旧 worker，先关闭设备并撤销、独立轮换三个专用密钥，调用 reset_after_restore（事务内），清理私有临时媒体、验证旧 token/receipt/media 全拒绝及账号删除日志完整，再人工批准重开；不能用 SQLite epoch 单独证明无回退。A7 未编写生产 CLI 或修改实际恢复脚本，不执行生产恢复或发布。

## 必须实际验收
- #140 全部定向/并发/JPEG/媒体二次鉴权用例；本 PR A6/A7 新增4个后端测试函数、公开串及移动状态机测试。
- Python 后端及数据库全量回归、合同校验、H05 Mock、npm test、npm run test:mobile、npm run build:public、git diff --check。
- 浏览器桌面/移动两个隔离环境：短纹核对、丢失签发响应、领取、撤销、切换账号/会话/后台、迟到响应、被动同步零模型/语音调用；检查没有秘密进入 storage/URL/日志/剪贴板，无法阻止系统级截图需用户说明。实际相机扫码未实现。
- A7 还需：正式代理可信链/访问日志脱敏、审计聚合及保留、失败写事务与备份恢复演练、生产 release 审批、全局并发/限流/性能参数，H08/H11/H12 实板独立验收。禁止用真实儿童数据、真实供应商或生产环境。
- 本轮未运行代码或测试，所有结果均待 Codex 实测。禁止自动合并、开启设备或进入 H10-B。

## H10-A6/A7 隔离集成验收

- #141 原远程 HEAD `002689c58648571748467200ff7221dda0f937e7`。以两亲合并 `8d3df7ca4eaee41b7e16b6eef643954a61fd0d59` 同步 #140 验收提交 `04b1f5720bd3b74bbb987fb4961e3880471cbb19`。以下测试对应代码提交 `ac4e6b332d1e27d25e94e7b66a6552cc31ba1a4c`。
- device-sync 的活动配对查询补齐签发账号、固定档案、固定版本和领取时点约束。权限用例覆盖家长本人、他家、管理员、儿童与设备 Bearer。设备来源只增加 `source: DEVICE`，浏览器响应和存储检查覆盖合成一次性码及设备凭证。前后端默认关闭分别复验。
- A7 覆盖设备和同步错误的缓存头、独立持久读写预算、两次并行转换及第三次拒绝、定时过期和 24 小时保留期、SQLite 备份副本与媒体目录拷贝后的密钥重置。重置后旧令牌、旧翻页重放和旧媒体句柄均拒绝，隔离重新配对不继承旧收据。定时用例推进时钟并触发应用的周期分支。
- Chrome 158 桌面与 iPhone 13 移动参数各 1 个配对流程通过。独立 HTTPS 回环、虚构家庭、临时 SQLite。覆盖错误短纹、签发、丢响应、查询、过期、设备领取和翻页、撤销、迟到签发响应、页面及账号切换。两端监测窗各有 4 次 GET、0 次 Web 写、0 次模型调用、0 次语音调用。两端各 1 个默认公开构建入口检查通过。后台清除通过浏览器内注入的可见性事件验证，系统原生切后台待实测。
- 合成 3000×2000、4,997,125 字节 JPEG 的进程内 ASGI 测量各采 12 次。Assignment 中位数 210.12 ms、最大 297.72 ms，媒体中位数 234.18 ms、最大 314.21 ms，输出 JPEG 21,972 字节。生产链路与实板容量尚待测试。

| 完整回归 | 退出码及结果 |
| --- | --- |
| 后端、数据库完整 Pytest | 0，1,261 通过和 334 个子测试通过，0 失败、0 跳过 |
| A1–A7、数据库定向 | 0，90 通过和 106 个子测试通过，0 失败、0 跳过 |
| A6/A7 复核 | 0，9 通过，0 失败、0 跳过 |
| H09 | 0，75 个 HTTP 样例、11 条路由、76 个验收编号，另含负控及合同边界 |
| H05 Mock | 0，43 通过，0 失败、0 跳过 |
| npm test | 0，38 文件、577 通过，0 失败、0 跳过 |
| npm run test:mobile | 0，17 通过，0 失败、0 跳过 |
| npm run build:public | 0，125 模块，生成桌面与移动入口，有大于 500 kB 的构建块警告 |
| Chrome 隔离桌面、移动 | 各退出 0，各 1 个流程通过 |
| Chrome 默认公开桌面、移动 | 各退出 0，各 1 个检查通过 |
| 临时数据库初始化及检查 | 各退出 0，24 张业务表，外键检查通过 |
| git diff --check | 0，无诊断输出 |

```powershell
python -B -m pytest -q -p no:cacheprovider -c backend/pytest.ini -n 10 --dist load backend/tests database/tests
python -B -m pytest -q -p no:cacheprovider -c backend/pytest.ini -n 6 --dist load backend/tests/test_device_a1.py backend/tests/test_device_pairing_draft.py backend/tests/test_device_a2_a3_integration.py database/tests/test_database.py
python -B -m pytest -q -p no:cacheprovider -c backend/pytest.ini -n 6 --dist load backend/tests/test_device_a2_a3_integration.py -k 'a6 or a7'
python -B hardware/tests/contract/device-draft/validate_examples.py
python -B -m unittest discover -s hardware/tests/mock -v
npm --prefix frontend test
npm --prefix frontend run test:mobile
npm --prefix frontend run build:public
python -B database/init_db.py
python -B database/init_db.py --check
git diff --check
```

本地留存浏览器与媒体脚本及逐命令日志。浏览器日志包含 Windows 回环连接复位和关闭超时提示，最终断言通过。Pytest 保留 Starlette TestClient 弃用警告。摄像头扫码、可信代理和访问日志、审计聚合、生产恢复演练、系统原生切后台、实体手机与实板仍待验收。后续由 ChatGPT 网页端进行独立代码审查。
