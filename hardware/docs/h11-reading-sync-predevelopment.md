# H11-PRE 设备配对与在线阅读同步

硬件基线为 `976cba1ff66b101633851cc4a6c3d46ae71e5730`，协议从 main `a32c103762ddfcad5f7957d88d8149800dd6f50e` 读取。#100 合并提交为 `dfc273544b72623f7c1f251ec80162d34c212296`。文件仍保留 v4.1 的候选措辞。A 阶段使用组长在 #100 评论批准的 `e7a0597` 及其引用的《知芽 H09 最终审批与 H10-A 开发基线 v1.0》。[最终审批](https://github.com/MumLauds/202610-zhiya/pull/100#issuecomment-7311457518) · [合并的协议和样例](https://github.com/MumLauds/202610-zhiya/blob/a32c103762ddfcad5f7957d88d8149800dd6f50e/docs/design/hardware-api-contract-draft.md)

只读核对 #138 的独立鉴权和撤销、#139 的 claim 和 Assignment、#140 的翻页收据与访页媒体、#141 的路由与错误包络。四条后端 PR 在核对时均为 Draft。首份 Assignment 固定会话、书、版本和版本序号。线上 DTO 无配对代次字段。固件使用本地配对代次和网络票据，后端通过 Bearer 和当前配对控制收据作用域。合同允许空正文，而 #139 的 `projectable_text` 要求非空，隔离联调时需核对空正文如何投影。#136 的改动在媒体及 H08 传输文件，H11 只复用 H08 `dto.c` 的有界 JSON 解析与精确整数字面量检查。

## 预开发交付

| 模块 | 交付 |
| --- | --- |
| H11-PRE-01 | `ZYPAIR/1`、短纹、SHA-256 与规范 Base64URL。claim 负载和结果采用 RAM 接口。过期、撤销、重配与重启清零。 |
| H11-PRE-02 | 精确字段的 Assignment、收据和 HTTP 错误映射。正文 768 B、引用 256 B、53 位 ID/revision。首阶段三项付费能力固定不可用。 |
| H11-PRE-03 | 同时最多一个网络票据，前台每 3 秒读取，单次总期限 3 秒。旧 revision 保留原截止，同 revision 的业务内容变化时隐藏。 |
| H11-PRE-04 | 一笔 RAM 待确认翻页，201/200 回执后重新读取。409 冲突刷新。掉包、504 或无法证明结果时先读收据。同键原体最多重放两次。 |
| H11-PRE-05 | 独立单调计时。可见截止取有效 Assignment 发起时刻加 8 秒、token 单调期限、可信 UTC 到期判定中最早触发者。 |
| H11-PRE-06 | 独立 ESP32-S3 串口 Mock 诊断。正常模式维持原入口。 |

准备翻页时由调用者为该次明确的用户操作提供唯一键。恢复只能发送已冻结的原键和原 JSON。先读取同代次有效快照。发现旧键收据就确认。缺少收据仅允许在原 revision 和原后继仍一致、有效授权且退避结束时作有界重放。首次退避至少 3 秒，第二次至少 6 秒，服从适用的 `Retry-After`。revision 已推进且未看见原收据时冻结新写入，等待之后的确定证据或重新配对。明确的首次 revision 冲突会清除待确认结构并刷新，下一操作仍须用户明确触发。设备冷启动直接创建零状态。

## 接入边界

- **H10-A / H08**　预开发只接受可信传输适配层提供的 claim 投影，正式联调先验证 201 的精确包络、固定域、TLS、可信时间、缓存头和权限。claim 请求独立于 Cookie/Bearer。传输层负责擦除 claim 序列化缓冲、原始应答与临时凭证副本。ESP 的随机数适配要求上游明确确认物理熵源可用。诊断的固定随机源只编译进独立 Mock 工程。
- **H08 唯一网络 owner**　将 H11 状态机放在可独立定时的协调任务。每次只有 owner 可以立即发出请求时才领取票据。票据原样随完成事件返回，队列取消后不得复用。独立调度 `h11_tick`，在网络 owner 占用期间仍定时消费 H11 动作。从请求发起计时，健康链路撤销发现目标为 7 秒，包含 UI 刷新预算。实际时间由实板验证。
- **产品 UI / H12 / H07**　消费清正文、移图、取消媒体、停止音频、停止写入动作，先清旧内容，再按可见状态绘制。读私有内容前先完成 tick，再检查 `h11_view` 和 `h11_can_write`。H12 当前访页媒体按配对代次和页 revision 隔离，媒体成功不续期。H07 停录/停播经既有 owner 执行。正式接线另行验证 LVGL 刷新、像素缓存、原始响应缓冲和音频释放。

`h11_init` 只用于新实例或实际冷启动。运行中的重置用 `h11_reset` 以保留票据序号，防止旧回调回到新实例。状态机由同一个协调任务串行调用。RAM 状态不打日志、不序列化，借用的快照仅在该次调用边界内有效。401 统一清除授权，本地时钟单独识别到期。

## 复验

在 ESP-IDF v5.5.5 PowerShell 下运行。命令中的 `$gcc` 指向宿主 MinGW GCC。H06 需使用既有的 LVGL 9.2.0 托管组件。

```powershell
$gcc = (Get-Command gcc).Source
python -B hardware/tests/session/test_session.py --cc $gcc --idf $env:IDF_PATH
python -B hardware/tests/network/test_network.py --cc $gcc --idf $env:IDF_PATH
python -B hardware/tests/reader/test_reader.py --cc $gcc --combined
git diff --check
```

独立诊断不需要网络或板级 UI。建议将已提交的 `hardware/firmware` 从 Git 归档解压到短 ASCII 目录，再执行：

```powershell
$out = 'D:/h11-build'
Push-Location -LiteralPath "$out/src/hardware/firmware/diagnostics/h11"
try {
    idf.py -B "$out/build" -D 'IDF_TARGET=esp32s3' -D "SDKCONFIG=$out/sdkconfig" build
    if ($LASTEXITCODE -ne 0) { throw 'H11-PRE build failed' }
} finally {
    Pop-Location
}
```

诊断仅运行合成的配对、读取、翻页、冲突与撤销序列。宿主测试和诊断编译均属于 H11-PRE。真实设备鉴权、正式在线阅读、端到端授权撤销和实板私有内容隐藏属于后续阶段。