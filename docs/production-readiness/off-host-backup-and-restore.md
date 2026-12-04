# 知芽异机备份与恢复操作手册

原香港 ECS 的 SQLite 容器路径为 `/var/lib/zhiya/zhiya.sqlite3`，挂载源是 Docker 持久卷 `zhiya-hk-49d1e64-20261120_sqlite-data`。2026-11-29 只读核验的宿主路径为 `/var/lib/docker/volumes/zhiya-hk-49d1e64-20261120_sqlite-data/_data/zhiya.sqlite3`。同目录存在 `.zhiya.sqlite3.media_pins` 和 `.zhiya.sqlite3.media_pins.bindings`。每次操作先用容器挂载信息复核源路径。云备份历史目录未找到当前知芽数据库。 [E35–E37](evidence-manifest.json)

## 备份位置与权限

- 建议使用同一获批数据地域内、独立于 ECS 的私有对象存储。禁止公开读取，传输使用 TLS。每份备份按 UTC 时间和随机后缀生成唯一对象键，配置禁止覆盖或对象版本与防误删策略。备份写入身份限目标前缀，日常无读取、删除权限。恢复读取身份与备份身份分开，由运维、数据负责人双人授权并审计。
- 压缩包在写入前用专用于恢复的 X.509 证书和 OpenSSL CMS AES-256-GCM 加密。ECS 只需加密公钥证书，恢复私钥在独立托管中保存并留有访问审批、轮换和可恢复记录。
- 拟按日及获准生产切换前生成恢复点，默认保留日备份 30 天，自动到期。数据负责人批准地域、实际期限、撤回与删除例外后执行。建议 RPO 24 小时，RTO 由首次真实隔离恢复确认。恢复点失效或超龄应通知值班人。

## 创建和核验

1. 运维取得数据操作与必要暂停写入的批准，核实源、目标、批准区域、持有的证书与权限。用权限为 0700 的隔离工作目录。在同一写入静默窗口，用 SQLite Backup API 生成一致性副本并复制两个持久媒体目录。复用仓库 `docs/testing/g15/local-restore/backup_db.py`，传入实际数据库和全新目标文件。禁止用在线库文件直接替换副本。记录批准所保护的媒体依赖。临时音频、缓存、`.env` 和密钥排除。
2. 为每个载荷文件生成 SHA-256 清单 `manifest.sha256`。记录候选版本、镜像 digest、schema、UTC 时间与不含个人信息的恢复核验统计。将载荷和清单打包。下面以 `bundle.tar`、`bundle.cms` 及 PEM 格式证书为例。

   ```bash
   umask 077
   openssl cms -encrypt -binary -aes-256-gcm -in bundle.tar -outform DER -out bundle.cms recovery-cert.pem
   sha256sum bundle.cms
   ```

3. 只将加密件上传到获批异机位置。备份回执在独立受控入口保存对象键及版本、密文 SHA-256、时间、期限和执行人。由恢复角色按对象版本重新读取并核对密文摘要。确认完成后清理临时副本。

## 独立恢复

1. 在没有生产流量、没有第三方模型出站的独立恢复端创建空目录和全新数据卷。按回执取指定版本并比对密文 SHA-256。使用托管私钥完成下列命令。解密或任何摘要不匹配时丢弃副本，保留异常回执。

   ```bash
   openssl cms -decrypt -binary -inform DER -in bundle.cms -recip recovery-cert.pem -inkey recovery-key.pem -out restored.tar
   python3 -c 'import tarfile; tarfile.open("restored.tar").extractall("restore", filter="data")'
   (cd restore && sha256sum --check --strict manifest.sha256)
   sqlite3 -readonly restore/zhiya.sqlite3 'PRAGMA integrity_check; PRAGMA foreign_key_check;'
   ```

2. 检查 `integrity_check` 为 `ok`、外键检查无输出。按同一回执核认监护人、Session 版本绑定、事件归属、附件引用及媒体校验。使用相容镜像和 `AGENT2_MODE=off` 在隔离环境验证读取及关键页面。记录恢复用时、事件关联、媒体结果和责任人。实际事故恢复须另经授权，并在重新开放前按现行授权、撤回和删除记录完成对账。

## 本轮演练与关闭条件

隔离环境已从 WAL 源生成一致性合成 SQLite 副本，真实加密并复制到独立目录模拟备份接收，再恢复到全新目录。改写密文被认证校验拒绝。恢复 2 名合成监护人、2 个分别绑定旧版和 2.0 的 Session、4 条关联事件。3 个载荷文件（SQLite、2 个合成媒体占位文件）摘要一致，数据库完整性通过，外键违规为 0。隔离演练全程在同一台机器，未测试跨主机传输、正式媒体恢复或真实生产数据。

R10 保持开放。运维取得授权后，首份真实副本须离开源 ECS，完成独立恢复、关联与媒体验证，并归档受控回执后才可关闭。 [人工行动表](final-human-actions.md)
