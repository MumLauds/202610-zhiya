# SQLite 与绘本媒体备份及恢复演练

原有发布前快照由 backup.py 创建。media_backup.py 另行备份 SQLite、原图目录、封面映射、固定图片及版本绑定目录，并在新建目录实际恢复校验。工具使用 Python 3.12 标准库，可由已有调度系统调用。现有发布脚本和生产定时器维持各自的职责。

## 执行

运维账号需对来源有读取权限，对私有备份与回执目录有写权限。备份目录必须独立于源媒体目录。以下路径由运行环境提供。Linux 命令行入口设置 umask 077。

数据库、媒体、映射、快照、恢复目标和回执都使用真实路径。工具拒绝路径本身或任一祖先中的符号链接和 Windows 目录联接。清理前会再次核对根目录、目标、清单 ID 和捕获时间。

```bash
python3 media_backup.py verified-backup \
  --database "$ZHIYA_DB_PATH" --media "$ZHIYA_MEDIA_ROOT" \
  --mapping "$ZHIYA_COVER_MAPPING_PATH" --destination "$PRIVATE_BACKUP_DIR" \
  --receipts "$BACKUP_RECEIPT_DIR"
```

在私有输出目录中，每份快照有独立 ID。SQLite 在线备份包含已提交的 WAL 内容；固定图片按内容摘要核对，旧版本清单与现存绑定摘要交叉核验。每件文件的 SHA-256 记录在私有 manifest.json 中。复制期间观察到其他数据库提交时，本次备份失败，可在较低写入负载或一致性卷快照上重试。可变原图和封面映射应对应同一资源版本。

对于续写审批字段尚未引入的旧库，工具按已读版本核对历史图片清单和固定图片。恢复副本保留原数据库结构。有图片的已读版本缺少历史清单时，校验失败。

verified-backup 会从新快照另行恢复一次，逐文件核对，执行 PRAGMA integrity_check 和 foreign_key_check。成功后单独生成 zhiya-backup-receipt-v1 回执，字段只有快照 ID、时间、验证状态、检查结果和媒体文件数。管理中心可只读消费回执目录。备份包同时含家庭业务数据、内容及登录记录，须存在访问受限、加密的备份介质上。回执目录与备份目录分别分配权限。

## 在另一台机器验证

经批准的运维传输工具把完整快照写入私有对象存储，并在另一环境重新取回同一对象版本。目标需确认供应商、区域、私有桶名/别名和测试前缀，再由实际凭据持有人执行。下载后在全新目录运行：

```bash
python3 media_backup.py restore --bundle "$DOWNLOADED_SNAPSHOT" --destination "$NEW_RESTORE_DIR"
```

restore 在新目录的 payload/ 下放置 data.sqlite3、media/、cover_mapping.json 和相应隐藏媒体目录。以隔离应用实例指向这三个资源，使用合成家长登录，核对历史和图片内容。现存恢复目录会被拒绝。源文件摘要用于检查传输完整性。备份来源与对象版本的可信性由桶的访问控制、加密和版本管理提供。异地成功取回并完成演练后另行记录日期和耗时。

恢复出来的候选库保持隔离。对含家庭数据的快照，重新开放任何业务访问之前，需要使用备份之外的最新可信注销记录重放已删除家庭、复核跨家庭资源与媒体引用，并记录负责人和结果。当前工具的 VERIFIED 回执覆盖数据与媒体完整性；没有注销账本或无法确认重放进度的恢复候选继续隔离。

## 调度

将本仓库的 media_backup.py 与 backup.py 一同放入批准的 Python 环境。可使用同目录的 zhiya-private-backup.service.example、zhiya-private-backup.timer.example 作为维护窗口内的安装模板。示例每日执行，Persistent 允许补跑。服务读取独立环境文件与私有目标目录，成功完成当日演练后清理已到期的本格式快照。

本项目为常规灾备选择 30 天滚动恢复窗口。正好满 30 天时快照失去恢复资格。expire 默认只列出符合格式、目录名与快照 ID 匹配的到期项，加 --apply 才清理。部署须对任务未运行、处理失败、旧格式遗留及超龄对象进行告警。对象桶的当前版本、历史版本和失败上传另外配置到期清理并核对结果。旧发布脚本的同卷副本需另行登记时点与保留责任。具体保留天数是本项目的产品取舍。[个人信息保护法第十九、四十七条](https://www.miit.gov.cn/jgsj/zfs/fl/art/2022/art_515a4b20c12f430eab54bb4f56d89f56.html)

## 验收

```sh
python -m pytest -q -c backend/pytest.ini backend/tests/test_private_backups.py
```

覆盖 WAL 数据、既有阅读会话、真实家长登录和逐字节的受控媒体还原、拒绝覆盖现存目标、损坏图片或缺少旧清单时拒绝发布验证成功回执。本机测试的异地传输状态为待验。

2026-12-01 的隔离恢复演练使用 10 万条合成阅读记录。捕获、校验和再次恢复共耗时 3541 ms。Chrome 通过本地 HTTPS 登录后取回第 200 页的 50 条会话，逐字节校验受控原图，并在桌面和手机布局打开馆藏。外键违规和页面异常均为 0。[桌面](../../qa/evidence/private-backup/desktop.png) · [手机](../../qa/evidence/private-backup/mobile.png) · [回执与浏览器断言](../../qa/evidence/private-backup/chrome.json)
