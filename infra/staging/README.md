# Yaya Agent 2.0 独立 Staging

Compose 项目固定为 `zhiya-agent-stg`。后端只接受 Compose 网络内的 Caddy 请求。HTTPS 默认绑定本机 8443，远程测试需经批准的私网访问或 SSH 转发。Caddy 私有 CA 只在专用测试客户端信任，私有 API 返回 `private, no-store`。SQLite 和 TLS 分属独立命名卷，日志使用容器本地轮换。

1. 在已获批的独立主机复制 `.env.example` 为本地 `.env`，限制读取权限。保留默认模式从空卷启动。容器只初始化 schema 和合成绘本《松鼠的纸风车》。用不同的合成监护人账号完成注册，再查取允许入组的账号 ID。
2. 获批北京百炼专用凭证和预算后，填写 `YAYA_AGENT2_API_URL`、`YAYA_AGENT2_API_KEY` 和独立的 `YAYA_AGENT2_LEDGER_SECRET`。以逗号分隔设置 `YAYA_AGENT2_ALLOWLIST` 的合成账号。只将已获独立出站许可的测试监护人和合成档案以 `guardian_id:child_profile_id` 成对加入 `YAYA_AGENT2_INPUT_ALLOWLIST`。改为 `allowlist` 后重启 backend。合成探针在自己的隔离数据库中调用 `app.db.yaya_agent.grant_input_consent(guardian_id, profile_id, expires_at_ms, notice_version=YAYA_CONSENT_NOTICE_VERSION)` 登记获批许可。撤回使用 `revoke_input_consent(guardian_id, profile_id)`。家长档案的既有记录缺少当前说明确认时，通过现有家长端补确认。2.0 始终使用 `qwen3.8-flash`。
3. 从一名入组账号和一名未入组账号分别新建会话。核对回执、权限、数据库状态、预算和缓存头。用原会话演练关闭、重开和仅本地回退。按发布计划记录 Gate 1 回执。

全绘本真实合成验证从仓库根目录运行 `python -m infra.staging.yaya_story_access_probe --approved-synthetic-staging --evidence <新建的 JSONL 路径>`。将 `backend` 加入 `PYTHONPATH`，通过进程环境提供已批准的北京专用 Key、端点、独立账本密钥及 `YAYA_AGENT2_STAGE=staging`。探针创建临时 SQLite，用真实 API 完成原创审核、阅读、续写审核和会话切换。只对馆藏发出一次真实 Flash 请求，断言私人原创、退休原创和续写均在本地回应，并核对未审核、撤回、越权和未读页均未出站。

```bash
docker compose --env-file infra/staging/.env -f infra/staging/compose.yaml config --quiet
docker compose --env-file infra/staging/.env -f infra/staging/compose.yaml up -d --build --wait
```

使用专用空卷和合成输入。线上账号、凭证、数据卷、备份和模型配置均不得用于此环境。详见 [Staging 计划](../../docs/production-readiness/staging-plan.md) 和 [发布与回滚](../../docs/production-readiness/deployment-and-rollback.md)。

## 长期记忆验收

先保持 `YAYA_MEMORY_ENABLED=false`、`YAYA_AGENT2_MODE=off`，确认候选镜像、回环 HTTPS、独立 SQLite 卷和合成家长档案。登录后，`GET /api/v1/child-profiles/{profile_id}/memory-settings` 应返回 200、`enabled=false` 和 `private, no-store`。等到试运行范围和预算获得批准，独立北京凭证、账本密钥及两份 allowlist 就绪后，才将隔离环境改为 `YAYA_AGENT2_MODE=allowlist`、`YAYA_MEMORY_ENABLED=true`。Compose 固定注入 `YAYA_AGENT2_STAGE=staging`。

从儿童档案查看两种授权，在记忆小屋分别勾选和确认。使用已批准的馆藏合成绘本，读完第一场以排队提取记忆，再创建第二场核对记忆使用。用同家庭的另一档案和另一合成家庭核对隔离。撤回后检查待处理任务、来源关联和记忆检索，同时检查阅读历史保留。

本地可运行 `qa/yaya_memory_self_service.py`。它使用 Chrome、真实 FastAPI 路由、临时 SQLite 和合成模型响应。测试可验证两步授权、Worker 提取及管理流程。香港隔离站开通和百炼真实调用须分别记录对应环境的证据。

## 候选版本失败后的回滚演练

在有本机 Linux Docker、Compose、curl、jq 和 Python 的环境，从仓库根目录运行下列命令。演练复用 staging 已构建的前后端镜像，另外分配一个 Compose 项目、两个空卷、随机回环端口和临时 TLS 证书。

```bash
STAGING_ROLLBACK_REVISION=42bd04626979d3c93f36f8619e92072ca6fe654a bash infra/staging/smoke_ci.sh
```

家长在旧版本创建一条合成档案，原发布脚本备份 SQLite。候选镜像启动后，同一家长通过 HTTPS 创建第二条档案，其首页探针随后收到预设的 HTTP 503。演练检查发布脚本的退出状态、恢复的前后端镜像 ID、数据库文件身份、备份中只有第一条档案、旧 API 能读出两条档案并接收第三次写入，以及下次定时执行恢复旧发布回执。

设置 `CUTOVER_EVIDENCE_DIR` 后还会保存机器可读的结果和恢复后首页的 Chrome 截图；此模式需要 OpenSSL 和 Google Chrome。CI 将两者上传为 `isolated-cutover-evidence`。时长覆盖候选切换、故障探测、旧版本恢复及上述核验，单位为秒。

语音默认关闭。真实语音验收时，在独立主机的受限环境文件注入 `STAGING_SPEECH_API_KEY`，使用获准调用 `qwen3-asr-flash` 与 `qwen-audio-3.1-tts-flash` 的独立测试 Key。Agent 文本模型继续使用 `YAYA_AGENT2_API_KEY`。在北京语音测试空间的专属 Host 下，将 `STAGING_ASR_API_URL` 设置为 `/compatible-mode/v1/chat/completions`，将 `STAGING_TTS_API_URL` 设置为 `/api/v1/services/audio/tts/SpeechSynthesizer`。两项均填写完整 HTTPS URL。使用成人朗读的虚构绘本测试句验证录音、转写、确认提交与播放。[百炼 ASR](https://help.aliyun.com/zh/model-studio/qwen-asr-api-reference) · [百炼 TTS](https://help.aliyun.com/zh/model-studio/non-realtime-tts-user-guide)

在 CI 或有 Docker Compose 的本机可执行 `bash infra/staging/smoke_ci.sh`。测试使用另一个 Compose 项目和独立卷，从构建一直验证到关闭和版本隔离。其北京工作空间和密钥值是合成占位符，运行时检查无需供应商调用。

CI 用固定的迁移桥接提交 `42bd04626979d3c93f36f8619e92072ca6fe654a` 构建上一版镜像，切换前后核对两组镜像 ID、SQLite 文件身份、同一 Caddy CA 和原有会话。Chrome 共读另在同一 GitHub 托管运行器用合成供应商执行。实际云测试站、Android 设备和真实语音需要各自的运行记录。

Windows 有 Python、项目依赖和 FFmpeg 时，可用 `run_voice_preflight.ps1 -Python <python> -AudioPath <private-new-wav> -ApprovedSyntheticStaging` 先验证北京真实 ASR 和 TTS。输入获批的语音空间 Host 和隐藏 Key。脚本合成固定的虚构测试句并用真实 ASR 转写，供核对识别结果。此步骤覆盖语音适配器，独立云端的麦克风、提交和播放流程另行验收。
