# 共读聊天浏览器验收

使用 Chrome 运行 Vite 公开模式构建和本地 FastAPI 服务。桌面视口为 1440 × 1050，手机视口为 390 × 844。测试账号、儿童档案和会话来自本地临时数据库。

聊天模型与 TTS 使用可控延迟的本地替身，音频以测试 WAV 验证浏览器加载和播放。请求经过应用实际的事件保存、会话授权、语音合成及音频读取接口。

| 界面 | 等待文字 | 准备语音 | 完整回复 |
| --- | --- | --- | --- |
| 桌面 | [截图](desktop-waiting.png) | [截图](desktop-preparing-audio.png) | [截图](desktop-ready.png) |
| 手机 | [截图](mobile-waiting.png) | [截图](mobile-preparing-audio.png) | [截图](mobile-ready.png) |

[实际浏览器录屏 GIF](reply-transition.gif)

双端均验证了关闭自动播音后，文字保存与语音准备期间同一条消息继续显示三点。音频可播放后，头像节点保留，语音和全文原位显示。点击语音条进入播放状态。手机端也检查了 44px 发送按钮、横向布局和视口缩短时输入区的可见性。
