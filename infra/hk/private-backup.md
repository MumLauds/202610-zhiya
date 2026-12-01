# SQLite 与绘本媒体备份及恢复演练

原有发布前快照由 backup.py 创建。media_backup.py 另行备份 SQLite、原图目录、封面映射、固定图片及版本绑定目录，并在新建目录实际恢复校验。工具使用 Python 3.12 标准库，可由已有调度系统调用。现有发布脚本和生产定时器维持各自的职责。

## 执行

运维账号需对来源有读取权限，对私有备份与回执目录有写权限。备份目录必须独立于源媒体目录。以下路径由运行环境提供。Linux 命令行入口设置 umask 077。

```bash
python3 media_backup.py verified-backup \
  --database "$ZHIYA_DB_PATH" --media "$ZHIYA_MEDIA_ROOT" \
  --mapping "$ZHIYA_COVER_MAPPING_PATH" --destination "$PRIVATE_BACKUP_DIR" \
  --receipts "$BACKUP_RECEIPT_DIR"
```

在私有输出目录中，每份快照有独立 ID。SQLite 在线备份包含已提交的 WAL 内容；固定图片按内容摘要核对，旧版本清单与现存绑定摘要交叉核验。每件文件的 SHA-256 记录在私有 manifest.json 中。复制期间观察到其他数据库提交时，本次备份失败，可在较低写入负载或一致性卷快照上重试。可变原图和封面映射应对应同一资源版本。

verified-backup 会从新快照另行恢复一次，逐文件核对，执行 PRAGMA integrity_check 和 foreign_key_check。成功后单独生成 zhiya-backup-receipt-v1 回执，字段只有快照 ID、时间、验证状态、检查结果和媒体文件数。管理中心可只读消费回执目录。备份包同时含家庭业务数据、内容及登录记录，须存在访问受限、加密的备份介质上。回执目录与备份目录分别分配权限。

## 在另一台机器验证

经批准的运维传输工具把完整快照写入私有对象存储，并在另一环境重新取回同一对象版本。目标需确认供应商、区域、私有桶名/别名和测试前缀，再由实际凭据持有人执行。下载后在全新目录运行：

```bash
python3 media_backup.py restore --bundle "$DOWNLOADED_SNAPSHOT" --destination "$NEW_RESTORE_DIR"
```

restore 在新目录的 payload/ 下放置 data.sqlite3、media/、cover_mapping.json 和相应隐藏媒体目录。以隔离应用实例指向这三个资源，使用合成家长登录，核对历史和图片内容，再检查错误、大小及可读性。现存恢复目录会被拒绝。源文件摘要保证传输完整性，备份来源与对象版本的可信性由桶的访问控制、加密和版本管理提供。异地成功取回并完成演练后另行记录日期和耗时。

## 调度

将本仓库的 media_backup.py 与 backup.py 一同放入批准的 Python 环境。可使用同目录的 zhiya-private-backup.service.example、zhiya-private-backup.timer.example 作为维护窗口内的安装模板。示例默认按日执行，Persistent 允许补跑；服务读取独立环境文件与私有目标目录。确认目标、保留策略、告警与权限后由负责人启用。默认保留历史快照，由具体组织的保留政策处理到期副本。

## 验收

```sh
python -m pytest -q -c backend/pytest.ini backend/tests/test_private_backups.py
```

覆盖 WAL 数据、既有阅读会话、真实家长登录和逐字节的受控媒体还原、拒绝覆盖现存目标、损坏图片或缺少旧清单时拒绝发布验证成功回执。本机测试的异地传输状态为待验。
