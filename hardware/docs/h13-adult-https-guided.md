# H13 成人隔离答辩演示（候选，非正式儿童语音）

配套后端 Draft #198（分支 feat/hw-device-r7-agent-preflight），本固件 Draft #199 基于 #150。两条分支各自独立，不合并、不部署生产。仅用于本人同意的成人固定短题、固定虚构书证、专用测试额度和独立有界会话令牌。不是正式 H10-B 授权或真实绘本阅读业务；H11/H12 原固件不受影响。

## 1. 本地准备（不需要 Codex）
- Windows Git、Python 3.12、ESP-IDF v5.5.5 已有环境。先 git fetch origin；从现有仓库根目录创建两个独立 worktree：
  `git worktree add --detach ../zhiya-h13-backend origin/feat/hw-device-r7-agent-preflight`
  `git worktree add --detach ../zhiya-h13-board origin/feat/hw-h13-voice-integration`
- 选择电脑与板共用的 RFC1918 IPv4 私网；使用已信任的测试 CA、对应 HTTPS 服务器证书和私钥。服务器证书需有电脑实际 IPv4 的 SAN、在有效期内。不要把私钥或令牌提交仓库；板只嵌入公开 CA。
- 使用专用测试语音/Agent 凭证，先验证额度及配置，不使用生产密钥，不把密钥放在命令历史或聊天。测试服务进程最多 50 轮尝试，每轮最多一次 ASR、一次模型和一次 TTS。令牌仅在进程和设备 RAM 中保留，最长 24 小时。重启必须重新确认同意，会生成新令牌，不能当成自动重试。新旧协议不兼容，必须同时更新两条分支。

## 2. 固件编译与烧录
在 IDF PowerShell 中切到 zhiya-h13-board 根目录。下面 IP/路径/COM 都是示例，换成实际值：

```powershell
.\hardware\tools\Build-H13AdultDemo.ps1 -Origin "https://192.168.1.10:8443" -Ca "C:\testtls\ca.pem" -BuildDir "C:\zhiya-build\h13-adult"
Set-Location hardware\firmware
idf.py -B C:\zhiya-build\h13-adult -p COM7 flash monitor
```

构建脚本要求全新的 build/sdkconfig，不覆盖 #150/H14。仅支持 DEMO_COMBINED + ZHIYA_H13_ADULT_DEMO=ON，禁止同时启用产品 UI、H11、H12 Mock。屏幕仍是原离线阅读界面，语音通过串口命令控制；这一轮不声称回答了屏幕当前页。实板烧录改变板上正在运行的固件，保留原已验收固件用于恢复。

## 3. 启动真实演示服务
完成板端烧录后，在另一个终端切到 zhiya-h13-backend 根目录，使用项目 Python 环境（必要时安装 backend/requirements-dev.txt）。通过批准的本地秘密配置方式设置 ZHIYA_DEMO_SPEECH_KEY、ZHIYA_DEMO_AGENT_KEY、ZHIYA_DEMO_AGENT_URL；不要设置生产开关。执行：

```powershell
.\hardware\tools\Start-H13AdultDemo.ps1 -Bind "192.168.1.10" -Port 8443 -Cert "C:\testtls\server.pem" -Key "C:\testtls\server.key"
```

成人本人确认提示并输入 YES。服务在本地终端显示43 字符会话令牌（只在设备隐藏提示处输入一次）；最长 24 小时，最多 50 轮尝试。此程序不连接项目数据库，不挂载 /api/v1/devices/*，不接收儿童录音。

## 4. 串口现场演示步骤
1. 输入 `join`，按照隐藏提示连接 Wi-Fi；`status` 确认 IP 和时钟 SYNCED。
2. 输入 `h13 setup`，在隐藏提示输入本次会话令牌。等待串口 ARMED。
3. 输入 `h13 record`，看到 RECORDING 后，由同意的成人本人说“这一页发生了什么？”或“故事里有谁？”。录音最长 6 秒，会自动停止；也可在 RECORDING 时输入 `h13 stop`。等待 CAPTURED，120 秒内上传。
4. 输入 `h13 send`。ASR 在服务器异步执行，板每秒读取状态，无自动重复 POST。识别为预定题时串口会提示 CONFIRM 和数字 1/2。
5. 本人确认识别正确，输入 `h13 confirm`，否则 `h13 abort`。虚构书证为“小兔在森林里散步。小熊在树下等它。”模型只能选择安全原句，随后合成语音。
6. 等待 AUDIO_READY，输入 `h13 play`。设备下载固定长度 WAV、验证 PCM16 mono 16kHz、释放网络资源再初始化音频并播放。完成显示 `turn=DONE`，清理单轮数据并在服务确认下一轮后返回 ARMED，直接再次输入 `h13 record`，无需再次配置令牌。
7. `h13 abort` 放弃当前轮并尝试返回 ARMED；`h13 retry` 在 FAILED 后重新查询服务状态并尝试恢复，绝不重新发送旧录音；`h13 cancel` 结束会话并清除设备 RAM 令牌，若网络不可用应同时关闭后端。每轮采用独立编号，旧上传、确认和重置不能触发新一轮；失败或放弃也占用尝试次数。独立 3 秒 HTTPS 请求、8 秒播放/采集授权窗口；单轮后端最长 300 秒，音频最多保留 120 秒。太长或迟到的音频拒绝，不延长授权。达到 50 轮或 24 小时后须由操作者明确重启服务。

## 5. 验收/回归与保底
- #198 的纯语音工具和 HTTPS API 有假的供应商测试；此前 e38545850e2ab0602f3bd4ff340ba35934344ac9 的完整 CI 已成功。
- #199 有 H07/H08/H13 主机回归及 ESP-IDF 编译工作流。最终 HEAD 以各自 PR checks 实际结果为准。首轮云编译缺 Pillow，已按 hardware/tools/requirements.txt 补依赖。
- 仍需：实际专用密钥调用、电脑防火墙/证书/局域网配置、板端烧录、声音识别与扬声器播放验收，未实际运行不得标记 PASS。
- 保底：恢复 #150 原 H07/H11/H12 已验收固件；用 #198 的 `h13_adult_demo.py` 在电脑独立展示成人语音 ASR→Agent→TTS，明确说明板端连线尚未验证。
- 正式 H10-B（儿童许可、部署 epoch、正式付费账本、事件写回和多轮）仍密封；成人演示不是正式出站审批，不能直接上线。

- 凭证及 Wi-Fi 持久化不是本次改动的一部分；保持服务及板供电，即可重复测试。后端或板重启后需要重新配置相应 RAM 凭证。

## 6. 实板上传崩溃修复回归（2026-12-05）
- 5341c43 固件两次在 CAPTURED 后发起 SEND 时出现 h08_http stack overflow，随后 panic 重启。旧回溯已损坏，不能从它定位具体函数。
- H13 独立构建将 h08_http 栈从 12 KiB 调至 24 KiB；multipart 游标和上传响应缓冲区转到 PSRAM，结束后擦除并释放；不改变正式 H08/H11/H12 的栈配置或 TLS 协议。
- 新版串口应出现 h08_http stack allocated=24576 B，以及 upload prepare/start/end、stack_low_water、transport、http、sent。上传成功后应继续 WAIT_ASR；保留无敏感内容的诊断日志。
- 现场复验：一次有效成人录音上传不应再 panic；记录上传后的历史最低栈余量（目标至少 2048 B，非实测结论）和内部堆剩余；再走完整两轮，不重复付费 POST。若旧服务的上一轮状态不明，先检查本机日志和状态，必要时由操作者明确关闭旧进程、启动新会话。
- 旧日志中录音 PCM RMS 仅 14/25，需现场近距离说话验证实际拾音质量；当前修复不擅自改动音频增益或硬件配置。
