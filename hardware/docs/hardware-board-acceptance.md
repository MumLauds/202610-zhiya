# 知芽硬件阶段性实板验收报告

记录日期为 2026-12-01。任务采用课程项目的轻量化验收，覆盖核心阅读、录放及网络功能。板卡为 Waveshare ESP32-S3-Touch-LCD-4.3C N16R8（SKU 33799），主机为 Windows、ESP-IDF v5.5.5，显示使用 LVGL 9.2.0。证据来自硬件负责人交接的实板日志摘录及现场操作反馈，本轮从原构建目录重新核对固件大小和哈希。未收集到本轮完整原始串口文件和照片。主机测试另行报告。

## 固件标识

| 固件 | 实测提交 | 应用大小 | BIN SHA-256 |
| --- | --- | ---: | --- |
| H06 单本 | `72144c49dcf7b44a89c434f951395ea1bbb8a63f` | 744,288 B | `387bf5e501a3bf772d9b966c38da13f400884e914a6f14d70897e571dd059c90` |
| H06 三本 | 同上 | 1,140,688 B | `af91bce55d3a97d5535f8dd19f0e27c61cae49df20c2da42ad412e6765eaaa26` |
| H07 第三版 | `ab46d41390c406d1fccc7f0a7f0404acb428758d` | 513,632 B | `0dd67e19c1640c583709256fce1fbd705191d8476655369b186e4203d0dbcc64` |
| H08 修复版 | `2e4bb9f9bb47be5aac5064a97582adcf55daeb42` | 1,265,616 B | `e35ba425ea6c2742c138dc0f141b7064bd928ea2e0a56b432e7abd3e75e6d063` |

H08 修复版 ELF SHA-256 为 `1d2dfa12b93f0ad0affd1ca0614a0a1b1df1943404c281eb5f3879ae999df497`。原镜像 `0a3ec84` 的 ELF SHA-256 前缀为 `cb2da90d6`。

## 核心功能矩阵

| 项目 | 实板状态 | 证据 |
| --- | --- | --- |
| H06 单本书架、详情、6 页图文、按钮及滑动翻页、结束、小结和再读 | PASS | 现场操作和两轮串口统计摘要 |
| H06 三本 17 页、书架分页、进书、翻页、返回及保留分组 | PASS | 现场操作反馈。三本性能统计为 NOT_TESTED |
| H06 精确手势时间边界、特殊损坏资源 | NOT_TESTED | 相关主机测试单独记录 |
| H07 测试音、录音、真实人声回放、双 slot、音量、静音、停止、取消和清除 | PASS | 第三版现场操作反馈 |
| H07 增益寄存器、RMS、峰值、物理麦克风映射 | NOT_TESTED | 第三版完整测量未留档 |
| H08 取 IP、SNTP、主动断开和重新加入、事件栈溢出修复 | PASS | 两次入网与一次 leave 的串口统计摘要 |
| H08 HTTP 书架、详情及认证异常 | PASS | 200、200、401 的串口响应摘要 |
| H08 可信 HTTPS、证书拒绝和非主动断网恢复 | NOT_TESTED | 待实板复测 |
| 正式设备授权与业务联调 | BLOCKED_BY_BACKEND | 依赖 H09/H10 的团队评审与后端关口 |
| 长时间压力与长期内存趋势 | SKIP | 本轮按课程项目轻量化标准省略 |

## 实测数据与缺陷

### H06 离线阅读

《小狐狸的雨伞》完成两轮，6 页均正常显示。正文 JPEG 解码约 162–186 ms，LVGL 提交约 231–251 ms。两轮结束的 PSRAM 均为 7,616,752 B，内部堆均为 231,503 B，DMA 堆均为 223,715 B。两轮之间未观察到持续内存损失。上述计时和堆统计仅来自单本固件。

### H07 录放

前两版实录回放偏小。第三版在保持板级接线的前提下修正 ADC 增益恢复与 I²S 初始化核对，并改进真实回放补偿。现场确认回放声音明显增大，可以听清，核心操作正常。第三版的 ADC、DAC 和音频统计未留完整实板记录。

### H08 网络

原固件成功获 IP 后发生 `sys_evt` 栈溢出并因 PANIC 重启。修复版的事件栈配置为 4096 B，实际分配 4608 B。两次获 IP 后均完成 SNTP，同期任务历史最小剩余栈均为 1600 B，重试数与原因码均为 0，SDK 错误为 `ESP_OK`。主动 leave 后进入 `STOPPED`，IP 清零，时钟变为 `UNSYNCED`。首次入网、断开及再次入网的内部堆分别为 102,887 B、142,791 B、102,871 B。两次连接相差 16 B，期间未再次发生栈溢出或异常重启。

| HTTP 实板请求 | 状态及尝试次数 | 响应与耗时 | 网络任务剩余栈 |
| --- | --- | --- | ---: |
| 书架 | 200、OK、1 次 | 16,398 B、150 ms。20 本，首版本 2，书架页 1 | 2480 B |
| 详情 | 200、OK、1 次 | 5,600 B、58 ms。版本 2、6 页、首页 1 | 2384 B |
| 认证异常 | 401、UNAUTHORIZED、1 次 | 127 B、44 ms，`AUTH_REQUIRED` | 未记录 |

三次 HTTP 请求结束后 PSRAM 均为 7,616,520 B，期间内部堆历史最低值为 39,828 B。此为短程采样。HTTPS 和非主动断网恢复尚待标记实板结果。

## 组合固件验收预留

各独立固件的 PASS 对应上表指定镜像。组合固件的离线阅读、触摸、主动录放、切页停止音频、TLS、异常断网和资源生命周期均等待定向实板验证。集成构建及主机回归属于独立证据，发布状态待记录。

## 索引

- H06 [PR #98](https://github.com/MumLauds/202610-zhiya/pull/98) · [设计](h06-reader-design.md) · [构建与实板指南](h06-bringup.md)
- H07 [PR #93](https://github.com/MumLauds/202610-zhiya/pull/93) · [设计](https://github.com/MumLauds/202610-zhiya/blob/feat/hw-audio/hardware/docs/audio-design.md) · [构建与实板指南](https://github.com/MumLauds/202610-zhiya/blob/feat/hw-audio/hardware/docs/audio-bringup.md)
- H08 [PR #99](https://github.com/MumLauds/202610-zhiya/pull/99) · [设计](https://github.com/MumLauds/202610-zhiya/blob/feat/hw-network/hardware/docs/h08-network-design.md) · [构建与实板指南](https://github.com/MumLauds/202610-zhiya/blob/feat/hw-network/hardware/docs/h08-bringup.md)
