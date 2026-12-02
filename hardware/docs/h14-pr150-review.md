# H14-PRE 对 #150 的只读审查

审查对象为 GitHub [#150](https://github.com/MumLauds/202610-zhiya/pull/150) 的 `282f3b71b6b90d70905a426758d40b42a75186af`。H14 集成基线由已合并的 `5c56908` 单独派生。以下判断仅适用于所列候选提交，供负责人安排修复与补测。

| 优先级 | 发现 | 精确位置与复验 |
| --- | --- | --- |
| P0 | 在本次抽查的触摸录音资源仲裁和在线授权边界中，未发现已确认的 P0。 | 仍需完整业务与实板评审。 |
| P1 | H11 在线模式下，本地阅读页触摸录音首次初始化未拿 AUDIO gate。`PRODUCT_RECORD` 的 acquire 和失败释放被 H12 Mock 宏保护，而 CMake 禁止 H11 在线与 H12 Mock 同时启用。H11 网络 owner 仍拿 NETWORK gate，因此存在退出在线页后网络 owner 清理与触摸录音并发的路径。与 #150 已登记的发现一致。 | [触摸初始化](https://github.com/MumLauds/202610-zhiya/blob/282f3b71b6b90d70905a426758d40b42a75186af/hardware/firmware/main/product_device.c#L71-L94) · [模式互斥](https://github.com/MumLauds/202610-zhiya/blob/282f3b71b6b90d70905a426758d40b42a75186af/hardware/firmware/CMakeLists.txt#L5-L10) · [串口音频对照](https://github.com/MumLauds/202610-zhiya/blob/282f3b71b6b90d70905a426758d40b42a75186af/hardware/firmware/main/demo_audio.c#L68-L109) · [H11 网络 gate](https://github.com/MumLauds/202610-zhiya/blob/282f3b71b6b90d70905a426758d40b42a75186af/hardware/firmware/main/h11_online.c#L336-L377)。修复后用 H11 宏验证 NETWORK 持有时拒绝触摸录音、AUDIO 持有时拒绝联网、释放后恢复。当前是静态审查，实板未复现。 |
| P1 | #150 交接引用的旧隔离后端 `3e4029d` 会拒绝合同允许的空正文。既有隔离证据记录签发、claim、Assignment 和后继页投影的影响。 | [后端空正文校验](https://github.com/MumLauds/202610-zhiya/blob/3e4029d591d38d151e18d8d7ce12d6d56196c370/backend/app/services/device_pairing.py#L151) · [既有复现](h11-reading-sync-predevelopment.md#h10-a-兼容性核对)。负责人应对准备采用的后端 SHA 用合成空正文重验。本轮未启动隔离后端。 |
| P2 | 候选的实板屏幕隐藏、停止录放与栈余量没有 H14 新证据。在线图片仍为占位。 | [H11 协调任务及网络 owner](https://github.com/MumLauds/202610-zhiya/blob/282f3b71b6b90d70905a426758d40b42a75186af/hardware/firmware/main/h11_online.c#L315-L377) · [候选交接](https://github.com/MumLauds/202610-zhiya/blob/282f3b71b6b90d70905a426758d40b42a75186af/hardware/docs/h11-isolated-integration.md#私网实板步骤)。用真实输入日志记录截止点及栈余量，以现场视频或人工观察记录物理屏幕与录放停止。 |

候选构建可在独立脱离 HEAD 的工作树使用 H14 的 `-SourceRepo` 与 `-ExpectedCommit`。隔离流程使用合成库、私网 HTTPS、独立 CA 与私有交互终端。正式业务、私有像素租约、实板截止与资源释放均需独立验收。
