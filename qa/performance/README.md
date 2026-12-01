# SQLite 阅读负载基准

在仓库根目录使用 Python 3.12 及 backend/requirements-dev.txt 中的依赖。脚本自行创建临时磁盘库、合成家庭和受控图片。运行结束会释放临时目录。

```sh
python qa/performance/reading_sqlite.py --sessions 100000 --readers 3 --iterations 15
```

快速检查可采用 1000 条会话、1 个读取线程和 2 次迭代。会话数为 500 的倍数，至少 1000 条。程序在同一份 schema 中创建 10 个家庭、50 个档案、20 本馆藏，使用 FastAPI TestClient 和注册登录流程访问业务接口。每次读取校验条数，媒体响应逐字节核对。任一请求、锁操作或还原核验失败，命令以错误退出。

## 测量范围

- 首页与该家长最后一整页分别预热一次，随后计时。通过 SQLite trace 提取实际执行的历史列表 SQL，在同一库执行 EXPLAIN QUERY PLAN。输出只含执行计划。
- 混合负载同时启动多个真实历史接口读者和一个独立 SQLite 写连接。写者更新合成档案时间，分别记录获取 BEGIN IMMEDIATE 的等待时间及从取得锁到 commit 返回的耗时。吞吐包含两类操作。
- 验证首个及后续受控 PNG 请求；即使操作系统已有文件缓存，首个请求仍单独列出。还原演练调用发布流程的 create_backup，再在一个新库恢复，验证十万条会话和 verify_history。

## 基线样本

应用基线 cac17e30d192f0f99b0b25a9d098f0bda9d8f311，Windows、Python 3.12.14、SQLite 3.53.1、DELETE 日志模式。目标家庭有 10000 条会话，每页 50 条。下表为 15 次采样的一次结果。P95 在此样本量上是最大值，主机负载和存储会影响每次运行结果。

| 项目 | P50 | P95 |
| --- | ---: | ---: |
| 首页 HTTP 请求 | 79.138 ms | 111.295 ms |
| 第 200 页 HTTP 请求 | 118.431 ms | 157.075 ms |
| 1881 字节受控图片，预热后 | 18.746 ms | 21.743 ms |
| 写事务取得锁 | 0.194 ms | 3.170 ms |
| 写事务持锁至提交返回 | 6.563 ms | 35.307 ms |

三读一写时，各读者 P95 分别为 393.418、366.487 和 333.621 ms，总吞吐 20.01 次/秒。备份 969.781 ms，包含新库还原及业务核验共 1252.611 ms。首尾页都使用 idx_child_profiles_guardian、idx_reading_sessions_profile_created 以及临时排序 B 树。后续调整分页时需对比跨档案排序、集合边界与深页耗时。

## SQL 盘点口径

在上述基线上，对 backend/app、database 及 infra/hk 的非测试 Python 文件进行 AST 枚举，共 21 个文件包含 291 个 SQLite 调用位置。其中 execute 284 个、executemany 6 个、executescript 1 个。33 个位置通过常量、模板或标识符组合查询。reading_sessions.py 占 66 个，db/yaya_agent.py 占 29 个，admin.py 占 23 个。调用位置数不能替代线上执行频率。

进一步复查的路径包括家庭内历史排序、报告按会话查询、模型预算预留的写事务、工坊媒体固定期间的写锁以及发布备份完整性校验。当前基准实测了第一项和 SQLite 基础读写、媒体读取与备份，另有应用路径需各自采样。生产流量和跨机灾备需要独立环境证据。

运行 `python qa/performance/sql_inventory.py --out inventory.csv` 可重建[逐调用位置清单](evidence/sql-callsites.csv)。工具在空 schema 上加载芽芽扩展表，并附加独立的合成旧库供备份比对查询使用。214 条静态业务语句取得 SQLite 编译结果或计划，42 处属于表结构或事务控制，33 处列出组合 SQL 的来源表达式。另有两条迁移语句依赖迁移过程中创建的 migrated_events 临时表。清单中的执行计划对应空库，磁盘十万条样本的计划见[实测数据](evidence/SQLite-cac17e3-10万会话.json)。

在相同应用基线上还联测了私有备份分支。用全新目录恢复十万条合成会话和绘本文件后，通过本机 HTTPS 登录，核对第 200 页的 50 条会话及图片 SHA-256。Chrome 在两个视口均显示恢复后的馆藏，页面异常数为 0。[桌面截图](evidence/desktop.png) · [手机截图](evidence/mobile.png) · [恢复及浏览器记录](evidence/chrome.json)
