# H13 答辩前成人语音链路冒烟验证（独立本地工具）

本工具仅用于组长授权的成人自录、虚构绘本页和专用测试额度。不是 H10-B 正式授权，不接收儿童录音、不接入生产数据库或设备 token、不启动 HTTP 服务。H10-R6 密封不变。

## 验证步骤（Windows PowerShell）
1. 在独立 worktree checkout PR #198 的最新 HEAD，使用项目已有 Python 3.12 环境并安装 backend/requirements-dev.txt。
2. 用成人本人录制一句“这一页发生了什么？”或“故事里有谁？”，转换为 16kHz 单声道 PCM16 WAV，0.5～10 秒。不要录入姓名、地址或其他人的声音。
3. 在独立终端通过安全途径配置专用测试密钥 `ZHIYA_DEMO_SPEECH_KEY`、`ZHIYA_DEMO_AGENT_KEY` 和已批准北京工作区 `ZHIYA_DEMO_AGENT_URL`。不要把密钥粘贴到聊天、命令历史或仓库。不要使用生产凭证。语音 URL 固定为项目同类 DashScope 接口，实际供应商配置仍须本地核验。
4. 运行：

```powershell
Set-Location backend
python -m app.services.h13_adult_demo "C:\demo\question.wav" "C:\demo\answer.wav" --adult-consent
```

命令读取最多 320045 字节。ASR 后只显示匹配到的固定问题，输入 YES 才调用 Agent；不匹配则停止。Agent 使用固定虚构书证“小兔在森林里散步。小熊在树下等它。”，仅接收合法原句；TTS 仅发送通过校验的回复。输出为设备可用的 16kHz/PCM16/mono/44-byte WAV，最长 15 秒。每次执行最多各一次 ASR/Agent/TTS 请求，失败无自动重试，结果文件不覆盖。运行可能产生费用，操作者确认测试额度；无生产账本或真实费用结算。

## 离线检查
在仓库根目录执行：
```powershell
python -m pytest -q -c backend/pytest.ini backend/tests/test_device_agent_preflight.py backend/tests/test_h13_adult_demo.py
```
离线测试使用假的网关对象，不代表真实模型成功。网页端未运行 Python 或实板；CI 结果以提交对应记录为准。

## 答辩演示边界
- #150 H07/H11/H12 可继续使用原验收分支；本 PR 未修改其代码。
- 此工具验证电脑端真实 ASR→Agent→TTS、输出 ESP32 兼容 WAV。它不读取实板录音，不上传至板端，也不是 H13 HTTP 实现。
- #150 的 board_audio.h 有 play_wav，但尚无安全的录音导出 API；仍需实现所有权安全的录音导出、网络调度、独立授权及实板测试，不能宣称闭环通过。
- 不临时解除 H10-B 密封、不缩短鉴权复核、不让模拟收据承载真实费用。
- 备用展示：H07 实板录放、H11/H12 实板阅读和该工具的电脑侧语音链路分别演示，清楚注明尚未完成的连线。
