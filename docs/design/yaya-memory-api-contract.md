# 记忆小屋 API 契约

以下接口相对于 `/api/v1/child-profiles/{profile_id}`。使用现有家长会话 Cookie、档案归属校验和写请求 CSRF。私有响应带 `Cache-Control: private, no-store`。成功使用 `{ data, requestId }`，204 无正文。错误采用现有 `{ error, requestId }`。

| 方法与路径 | 请求及响应 |
| --- | --- |
| `GET /memory-settings` | 返回 `enabled, deploymentEligible, agentConsentReady, status, hasConsent, noticeVersion, durationDays, expiresAt`。功能关闭时返回 `enabled: false`，仍报告已有授权及到期时间。 |
| `PUT /memory-consent` | 接受 `confirmed: true`、`noticeVersion: "yaya-memory-v1"`。要求当前模型输入授权和部署资格。重复提交有效授权不延长期限。 |
| `PATCH /memory-settings` | 接受布尔值 `paused`。有效授权可以暂停或恢复，返回设置。 |
| `DELETE /memory-consent` | 返回未授权设置。取消任务并清理记忆、证据关联和搜索索引。功能关闭期间也可撤销，可重试。 |
| `GET /memories` | `page` 默认为 1，`pageSize` 默认为 20、最大 50。`type` 可选。返回 `items, page, pageSize, hasMore`，按更新时间与 ID 降序。 |
| `PATCH /memories/{memory_id}` | 至少提交 `status` 或 `value` 之一，附 `expectedRevision`。共同经历文本由共读事实生成，可审核或归档。 |
| `DELETE /memories/{memory_id}` | 始终只删除当前档案匹配的记忆。已删除或其他档案的 ID 返回相同的 204。 |

授权状态为 `NOT_GRANTED`、`ACTIVE`、`PAUSED`、`EXPIRED` 或 `AGENT_CONSENT_REQUIRED`。暂停时家长仍可查看、编辑和删除已有项。生效状态由服务端按当前授权及部署资格重新确认。

记忆项包含 `memoryId, type, value, status, revision, updatedAt, evidenceCount, sources`。类别为 `INTEREST`、`STORY_PREFERENCE`、`INTERACTION_PREFERENCE`、`SHARED_EXPERIENCE` 或 `OPEN_TOPIC`。状态为 `ACTIVE`、`PENDING_REVIEW`、`ARCHIVED` 或 `REJECTED`。最多显示最近 6 项来源，每项包含 `eventId, sessionId, pageNumber, title, observedAt`。没有原始文字、模型响应、授权令牌或其他档案信息。

无有效登录返回 401，儿童权限或无效 CSRF 返回 403，无归属或关闭的管理路径返回 404，过时修订或过期授权返回 409，无效输入返回 422。SQLite 不可用返回 503。写入结果未知时先查询当前状态。

## 家长自主授权

`deploymentEligible` 表示当前部署允许这个家长与档案组合使用芽芽 2.0；`agentConsentReady` 还要求输入许可仍有效。两者均为真时，新档案仍返回 `NOT_GRANTED`。申请顺序为单独确认 `PUT /yaya-consent` 的当前告知，再单独确认 `PUT /memory-consent`。后台在写入、派发与检索时分别检查，不信任前端展示状态。旧的有效输入许可补确认后沿用原到期时间。
