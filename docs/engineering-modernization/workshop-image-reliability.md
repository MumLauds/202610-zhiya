# 创作工坊插画可靠性与诊断

## 香港站只读核对

开发开始时，公开发布回执与 ECS 后端容器的 revision 均为 `9707838734718ebc3c37921ca035c2a12afe63fa`（PR #131，[香港部署工作流](https://github.com/MumLauds/202610-zhiya/actions/runs/46662210854)）。容器在运行，健康检查通过。文字模型配置为 `qwen3.6-plus`，图片模型为 `qwen-image-2.1-turbo`。两个 Token 环境变量均未覆盖默认值，普通调用上限为 512，工坊含插画文字调用上限为 1536。文字与图片服务均配置了 HTTPS 接入，图片工作空间与语音配置一致。图片服务在后端通过配置校验。上述结果只说明配置存在及格式有效，工作空间权限、供应商响应与实际用量仍待联调。

只读快照覆盖两次已结束的工坊任务。均执行过一次文本任务，图片尝试和已完成图片均为 0。脱敏日志分别记录一次文字阶段的 `ValidationError` 与 `ValueError`。故障位于图片派发前。旧日志无法区分 JSON、故事结构、插画元数据和内容安全，具体根因应从新回执或获准后的合成联调核实。未读取儿童内容、生产密钥或完整模型输出。

查阅了[百炼原生图片接口文档](https://help.aliyun.com/zh/model-studio/qwen-image-generation-and-editing-api-reference)。保持同步单页请求和 1024 × 1024 参数，使用返回的单页地址下载图片，供应商可提供可信张数时保留该字段。

## 实现范围

- 工坊异步入口先验文字 JSON、页数、分支和安全，再验插画元数据。正文有效时允许插画降级。重复正文的场景、当前页角色映射和共有角色档案继续校验。
- 逐页持久化 AI 成功、模板降级及原因。超时、5xx 与进程退出等不明确结果保留未知计数。重领租约后跳过已派发的未知页，继续其他页。
- 每页图片受 HTTPS、结果主机、重定向、媒体类型、8 MiB 和文件解码限制。短暂存储错误复用同一批字节重试一次。
- 明确被限流拒绝的页允许家长主动重画一次。审核时验证最新插画审核标识，防止批准旧预览中的配图。家长审核、蓝图文字、旧页和分支保持原来的权限约束。
- 管理中心保留 PR #132 的调用历史和运行指标，增加可审计的工坊逐页查询。运行诊断不记录正文、提示词、签名地址、密钥或原始响应。无法从 API 确认实际费用时，页面显示暂未接入。

## 故障类别

| 环节 | 回执分类 |
| --- | --- |
| 文字 | `TEXT_MODEL_NOT_CONFIGURED`、`TEXT_MODEL_TIMEOUT`、`TEXT_MODEL_PROVIDER_ERROR`、`TEXT_OUTPUT_TRUNCATED`、`TEXT_JSON_INVALID`、`STORY_STRUCTURE_INVALID`、`CONTENT_SAFETY_REJECTED` |
| 插画元数据 | `ILLUSTRATION_METADATA_INVALID`、`ILLUSTRATION_SCENE_MISSING`、`ILLUSTRATION_CAST_MISMATCH`、`ILLUSTRATION_ROLE_MISSING` |
| 图片调用 | `IMAGE_NOT_CONFIGURED`、`IMAGE_AUTH_FAILED`、`IMAGE_RATE_LIMITED`、`IMAGE_PROVIDER_TIMEOUT`、`IMAGE_PROVIDER_ERROR`、`IMAGE_RESULT_INVALID`、`IMAGE_OUTCOME_UNKNOWN` |
| 图片落盘 | `IMAGE_DOWNLOAD_FAILED`、`IMAGE_DECODE_FAILED`、`IMAGE_STORAGE_FAILED` |

## 审查与部署

隔离合成验收覆盖六页全成功、单页失败、两页失败及全失败。真实业务路由接收模拟 HTTP 429 和超时，验证第 3 页限流后可重画、第 5 页结果不明时拒绝重画。已完成页继续沿用，内容保持待家长审核。故障测试另外覆盖文字超时、503、截断及无效 JSON。连续生成与媒体测试覆盖旧 Worker 迟到、请求重放、家庭隔离、写入失败与家长审核。

Chrome 158 的桌面 1440 × 900 与移动 390 × 844 使用隔离 SQLite、合成账号和合成供应商。刷新后恢复同一任务，移动端重画一页后收到 HTTP 202，四页共尝试五次，草稿继续等待审核。管理中心可以展开首次请求与重画回执。

实现和数据库迁移见 [持久化任务设计](../design/workshop-generation-jobs.md) 与 [API 契约](../design/api-contract.md)。服务端仅为被限流的页保留重画所需素材，审核时清理，超过 24 小时失效并由 Worker 定期清理。旧任务没有逐页诊断时显示暂无明细。

部署检验应采用独立 SQLite 和私有媒体备份，参考已有 Docker Staging 流程。回退应用镜像前先停止受理新生成并等在途任务和重画都结束，避免旧 Worker 拿到新版带模板占位的检查点。保留配套数据库与媒体快照。真实百炼验收需获准的隔离 Key 和独立计费证据，使用单、双、三、五、八角色合成绘本；本次生产检查未发起模型调用。
