# H09 设备授权接口草案

> **DRAFT / 待团队评审 / 未实现** · 2026-12-01 · 审查基线 main `cf9c405e51bd703e9766bd63a80692eb2f18aa4a` · PR #100 HEAD `7def841c27dfd937943d581b2e2dffa540b8f31b`
>
> 关联 DCL-025、H00 D-HW-03，兼容 DCL-002、DCL-007、DCL-022、DCL-023、DCL-027 和 DCL-031。H00 已合并，D-HW-03 待业务后端和团队确认。本文全部设备路径、字段、额度与行为均为评审候选。正式 API 继续见 [v0.4 文档](api-contract.md)和 [v0.4 JSON](api-contract-v0.4.json)。
>
> 第四轮收尾 v4.1 基于 [PR #100](https://github.com/MumLauds/202610-zhiya/pull/100) 第四轮 HEAD `7def841` 定向修订（第三轮起点 `86de377`），核对 [H08 PR #99](https://github.com/MumLauds/202610-zhiya/pull/99)。#99 已合并，最终 head `26a450b`（任务书基线 `e6312b8`；`device_api` 组件 diff 为空），merge commit 为 `cf9c405`。H09 分支仍以旧 `48844b2` 为基点，本文源码结论统一引用审查基线 main `cf9c405`，不以陈旧分支副本代替主线事实。复查 fetch 时 remote main 已前进到 `cac17e3`（#123 管理台，涉及管理台前后端、admin 路由、`storybooks.py` 管理端查询与 `schema.sql` 增量）；已核对 `auth.py` 仅新增 no-store helper、`storybooks.py` 仅改管理端，未触设备认证/会话/设备表，对 H09 设备合同无影响；本协议仍以审查基线 `cf9c405` 为准，不在本轮扩大审计范围。H08 组件虽已进主线，`device_authorize_formal()` 仍固定 false、无 `Authorization` 与 assignment DTO，正式模式入口待 H10/H11 接入。本轮保留方案 A、H09-01～13 原编号和第三轮全部 B 安全约束，只做 v4.1 收尾，不新增业务接口。
>
> 第三轮历史：从 [PR #100 第二轮 `c088338`](https://github.com/MumLauds/202610-zhiya/commit/c088338f2dd956305c51059c4a77bc6538acd70b) 增量修订，核对 H08 `0a3ec84`。第三轮容量、版本/后继校验、`Retry-After` 传递等结论保留，但“设备成功重放 201”“撤销必须近期登录”“设备媒体沿用 Web MIME”等旧表述已按下文第四轮候选更正，仍待批准。

## 基线和现状审查

核对了根目录协作规范和 README、[SRS](../requirements/软件需求规格说明书.md)、[设计变更日志](../standards/design-change-log.md)、接口契约与评审说明、11 月 27 日项目和硬件交接、硬件详细设计与任务路线 v1.1、[H00](../../hardware/docs/h00-interface-decisions.md)、[H04](../../hardware/docs/ui-flow.md)、[H05](../../hardware/docs/mock-contract.md)，以及下列源码、DDL、迁移、种子、测试与桌面/移动端入口。H00 的逐项实现表基于旧 SHA，按下表校准。远程 [#31](https://github.com/MumLauds/202610-zhiya/pull/31)（会话）、[#43](https://github.com/MumLauds/202610-zhiya/pull/43)（儿童模式）、[#48](https://github.com/MumLauds/202610-zhiya/pull/48)（受控图片）、[#34](https://github.com/MumLauds/202610-zhiya/pull/34)（H00/H01）、[#39](https://github.com/MumLauds/202610-zhiya/pull/39)（H02）、[#45](https://github.com/MumLauds/202610-zhiya/pull/45)、[#94](https://github.com/MumLauds/202610-zhiya/pull/94)、[#95](https://github.com/MumLauds/202610-zhiya/pull/95)（本地资源及 Mock）已合并；H06 #98、H07 #93、H08 #99 均已合并。开放中的 [#100](https://github.com/MumLauds/202610-zhiya/pull/100) H09 为 Draft、未合并。第四轮重新核对了 main `cf9c405` 的认证、会话事务、schema、清理、媒体与 H08 `26a450b` 传输实现；`267e200`→`cf9c405` 对 H09 相关后端源码 diff 为空，H08 `e6312b8`→`26a450b` 的 `device_api` 组件 diff 也为空。未重新逐行审计前端、CI 与生产配置。H09 仅依赖 H00。

下表的测试列是已读到的仓库覆盖。执行记录见 [H10 交接](../../hardware/docs/h09-h10-handoff.md)。

| 层及接口 | 源码证据与实际行为 | 现有测试 | H09 缺口与决策 |
| --- | --- | --- | --- |
| 认证与统一错误 | [main.py](../../backend/app/main.py) 注册 auth、profiles、storybook、reading、guidance、voice 路由，安装错误处理与 requestId。 [auth.py](../../backend/app/api/v1/auth.py) `set_session_cookies`、`_identify`、`authorized_db` 以 Secure/HttpOnly/SameSite=Lax 的 `zhiya_session` 认证，`zhiya_csrf` 可由 Web 读取并作为 `X-CSRF-Token` 回传。每次按摘要、时限、撤销、角色查库。ADMIN 仅在明确允许的入口。 | `test_auth_profiles.py` 注册、登录、注销、CSRF、过期及 ADMIN 隔离 | 当前 principal 只有 GUARDIAN / CHILD / ADMIN。设备走独立鉴权入口和明确的专属投影，复用同一业务授权规则。 |
| API-008 / 009 书架与详情 | [storybooks.py](../../backend/app/api/v1/storybooks.py) `list_storybooks`、`readable_story_version`、`version_object` 对本人私有内容和 CHILD grant 过滤。书架轻量。详情含页和已审核分支，家长有额外续写数据。已固定、审核过的退役版本可按现有会话/授权规则读取，WITHDRAWN 拒绝。 | `test_storybooks.py` 书架可见性、退役、隔离，`test_child_mode.py` 授权书单 | A 仅投影一个固定版本的当前页，排除 Web 书架、完整详情和编辑预览。 |
| API-011 / 013 创建与恢复 | [reading_sessions.py](../../backend/app/api/v1/reading_sessions.py) `create_session` 仅 GUARDIAN + CSRF，核对本人档案和合格版本，普通创建支持 `clientRequestId`，另有续写原子切换。 `get_session`、`owned_session` 检查会话归属、版本及 CHILD 的 grant+profile+version。CHILD 读取当前页事件及可选答案，家长可读历史、小结、档案 ID。 | `test_storybooks.py` 创建/恢复/历史，`test_continuations.py` 续写，`test_child_mode.py` 当前页投影 | A 由 Web 启动会话；设备恢复经 assignment，省去历史、报告、档案 ID。续写新会话须重新授权。 |
| API-015 事件 | `ReadingEvent`、`save_reading_event`、`replay_execution` 支持 STARTED、PAGE_CHANGED、ANSWER、FEEDBACK。STARTED 只能从 CREATED；PAGE_CHANGED 只能到当前页 `defaultNextPageNumber`。ANSWER/FEEDBACK 与当前页及状态相关，儿童答案受选项限制。写入记录事件及 revision，重放查 `request_executions`。 | `test_storybooks.py` 同键、并发、未知结果，`test_answer_revision.py` 修订，`test_reading_guidance.py` 互动 | 首版建议仅合法下一页。需要在线回看的场景另行评审。 |
| API-016 / 017 / 018 问答、引导与分支 | [guidance.py](../../backend/app/api/v1/guidance.py) `process_question_or_guidance`、`finish_guidance` 校验当前页/修订/状态，保存 ASK/QUESTION/FEEDBACK。亲子自由问题先筛隐私及安全，CHILD 只接受两个受限短问题。[reading_agent.py](../../backend/app/services/reading_agent.py) `answer_question`、`run_agent` 约束适龄及阅读语境。 `choose_branch` 仅接受本页、同固定版本的已审核分支。 | `test_reading_guidance.py` 选择、页面、敏感输入、晚到结果及模型重放，`test_reading_agent.py` 内容规则 | 问答候选只开放短题且由家长监督。引导、回答、反馈和剧情分支各自保持拒绝，列作扩展评审。 |
| API-019 结束 | `finish_session` 依赖会话归属、revision、clientEventId。客户端 reason 只接受 USER_FINISH。TIME_LIMIT 由服务端结算，CONTINUED 是续写切换结果。既有家长和有效 CHILD 有各自的响应投影。 | `test_storybooks.py` 重放及结束/翻页竞争，`test_child_mode.py` 到期结算 | 设备退出是本地操作。Web 家长控制结束。设备业务完成权单独待决，撤销不应触发结束。 |
| API-020 / 021 设儿童模式与家长解锁 | `update_mode_settings` 仅家长 + CSRF，CREATED 时创建 grant 和获准版本，转换至 CHILD_SOLO、吊销该家长 Web session、签发 CHILD cookie；另一有效家长会话可缩短授权。 `parent_unlock` 使用 CHILD cookie+CSRF、所属家长密码和限流，允许已到期但未撤销的 child grant 作为解锁上下文，撤销 grant 并签发新家长 cookie。注销及解锁调用 `revoke_grant_and_interrupt`。 | `test_child_mode.py` 角色门槛、缩短、过期、解锁、注销 | 设备不能切换模式/解锁。A 首发限定 PARENT_CHILD，若批准 CHILD_SOLO 扩展则引用原 grant、版本白名单及期限。 |
| API-022 ASR | [voice.py](../../backend/app/api/v1/voice.py) `transcribe` 只收 multipart 的 `file/readingSessionId/pageNumber/revision`，认证后验证会话、页面、修订；转换和供应商调用前后复核，回复 `text/status/reliable`。 [audio_conversion.py](../../backend/app/audio_conversion.py) 当前上限 4 MiB、120 秒并支持格式转换。 | `test_voice_api.py` 边界/并发/失效，`test_voice_auth_integration.py` Cookie/CSRF 和撤销 | 候选缩短设备录音上限；现有 API-022 没有持久的同键去重收据，H13 前先决策计费与未知结果。 |
| API-023 TTS | `synthesize` 通过 [schemas/voice.py](../../backend/app/schemas/voice.py) 只收事件 ID 或会话、页、修订三件套（Web 页来源可选 preload，家长同页 2.0 ANSWER 可用 readReply 朗读已保存回应）。 [voice_access.py](../../backend/app/services/voice_access.py) 检查版本、状态、grant、来源。成功/降级并具输出的 ASK/QUESTION/ANSWER/FEEDBACK 可作有效事件来源，ASK 受本次到页约束。返回 `audioUrl/expiresAt`。 | `test_voice_api.py` 来源、并发及撤回，`test_reading_guidance.py` ASK 音频 | 设备仅允许当前页和经批准的本次到页 ASK 源。禁任意 text、preload、readReply 和其他 Web 事件源。 |
| API-024 受控媒体 | `media` 对图片走 `_read_story_image` 的 Web 鉴权，对音频走 [voice_auth.py](../../backend/app/services/voice_auth.py) 的 VoicePrincipal、[voice_media.py](../../backend/app/services/voice_media.py) 的进程内音频（TTL 300 秒）及来源复核。图片由 [story_media.py](../../backend/app/services/story_media.py) 校验并固定资源。支持预览、可选变体与原图回退；二进制均 `private, no-store`。缺图可为 null。图片 key 的现行语义是版/页，暂无设备会话约束。 | `test_controlled_media.py` 快照、图片鉴权/撤回、变体，`test_voice_api.py` 音频过期和跨主体 | 设备媒体必须同时绑定授权、会话、版与当前页/事件。图片的单独 Web 入口和仅携带 guardian/grant 的 VoicePrincipal 都不足以作为设备授权。 |
| 数据库和种子 | [schema.sql](../../database/schema.sql) 以 `child_profiles.guardian_id` 表示家庭归属，`child_grants` 有签发 Web session、摘要、有效期和撤销字段，`child_grant_books` 固定允许版本，会话以 grant/profile 与 grant/version 复合外键约束 CHILD。事件、`request_executions` 保存幂等与修订；`event_evidence`、`admin_write_receipts` 用途各异。 [connection.py](../../backend/app/db/connection.py) 开启外键，[初始化](../../database/init_db.py)和[导种](../../database/import_seed.py)校验并固定媒体，[迁移说明](../../database/migrations/README.md)记录旧库行为。 | `database/tests/test_database.py`、`test_continuation_migration.py`、`test_controlled_media.py` | 没有设备、配对、凭证撤销或设备审计模型。把上游引用和设备操作标记作为 H10 提案。 |
| 桌面/移动端 | 桌面 [client.js](../../frontend/src/api/client.js)、[auth.js](../../frontend/src/api/auth.js)、[useZhiya.js](../../frontend/src/stores/useZhiya.js) 管理 Web Cookie、CSRF、角色恢复、儿童模式与解锁。移动 [App.vue](../../frontend/mobile/App.vue) 管理目录和会话入口，[client.js](../../frontend/mobile/api/client.js)、[readingSessions.js](../../frontend/mobile/api/readingSessions.js) 复用 Cookie/CSRF，[readingSessionMachine.js](../../frontend/mobile/services/readingSessionMachine.js) 以原键、修订和会话读回恢复。 | `frontend/src/api/client.test.js`、`frontend/src/stores/useZhiya.test.js`、`frontend/tests/readingSessionMachine.test.js`、`frontend/mobile/App.test.js` | Web 家长增加授权/撤销入口。设备独立处理状态与原键恢复，不共享浏览器认证。 |
| H04/H05 | [ui-flow](../../hardware/docs/ui-flow.md) 是交互设计。[mock/server.py](../../hardware/mock/server.py) 加载 5 个固定 fixture，`demoOnly=true`。H03/H05 已有 104 个本地内页和 `localPageAsset` 映射，仍可能显示缺图占位。 | `hardware/tests/mock/test_mock.py`、`hardware/tests/assets/test_page_assets.py` | 本地资源路径不能映射为正式媒体 key。H09 样本独立于 H05 server 和固件。 |


### 第三轮证据与风险

源码链接固定到审查 SHA。旧工作树基于 `48844b2`，以下以远程 `main` 的实际代码为准。审查了 #97、#103、#105、#107、#108、#102、#116、#109 的合并代码，以及主线 [接口文档](https://github.com/MumLauds/202610-zhiya/blob/cd9640aa6b62d7ac46c4649059f62b6db2bcd854/docs/design/api-contract.md)、[自然对话设计](https://github.com/MumLauds/202610-zhiya/blob/cd9640aa6b62d7ac46c4649059f62b6db2bcd854/docs/yaya-natural-conversation-design.md)、[授权/回退验收](https://github.com/MumLauds/202610-zhiya/blob/cd9640aa6b62d7ac46c4649059f62b6db2bcd854/docs/production-readiness/authorization-fallback-acceptance.md)、[发布与回滚](https://github.com/MumLauds/202610-zhiya/blob/cd9640aa6b62d7ac46c4649059f62b6db2bcd854/docs/production-readiness/deployment-and-rollback.md)和现有测试。下列风险针对 H10 接入，评级是本轮评审建议。

| 风险 | 最新实现及证据 | 现有测试 | 第二轮缺口与第三轮候选决策 |
| --- | --- | --- | --- |
| P0 家长/设备/出站授权混用 | [profiles.py](https://github.com/MumLauds/202610-zhiya/blob/cd9640aa6b62d7ac46c4649059f62b6db2bcd854/backend/app/api/v1/profiles.py#L178) GET/PUT/DELETE 仅本人 GUARDIAN，写校验 CSRF，成功 200 + no-store。告知 `yaya-parent-v2`，30 天，时间字段为 Unix 毫秒或 null。有效重复 PUT 沿用原记录。本人主动按当前告知确认且历史纪录尚未到期时，补齐元数据、生成新代次并保留原到期。DELETE 重复可用。 | `test_auth_profiles.py`、`test_yaya2_enrolled_family_must_grant_and_keep_consent_per_profile`、桌面和移动授权 UI 测试 | 原设备代次只约束配对。H09-11 审批出站独立门槛、失败关闭与最小能力投影。授权路径以主线源码及契约 Markdown 为准，当前机器可读 v0.4 JSON 尚未列该管理端点。 |
| P0 部署资格、异常记录与版本漂移 | [yaya_agent_config.py](https://github.com/MumLauds/202610-zhiya/blob/cd9640aa6b62d7ac46c4649059f62b6db2bcd854/backend/app/services/yaya_agent_config.py#L80) off/allowlist/default、双名单及全局批准，固定北京 `qwen3.8-flash`。 [pin_new_session](https://github.com/MumLauds/202610-zhiya/blob/cd9640aa6b62d7ac46c4649059f62b6db2bcd854/backend/app/db/yaya_agent.py#L79) 按家长部署入组固定新会话（含续写），无需档案 consent 才 pin。已有会话保留原路径。 [check_consent](https://github.com/MumLauds/202610-zhiya/blob/cd9640aa6b62d7ac46c4649059f62b6db2bcd854/backend/app/db/yaya_agent.py#L110) 核有效期、合法 grant 时间、告知、非空代次/期望代次。有效期可判定已过为 EXPIRED，其余存量不齐为 REVIEW_REQUIRED。当前部署参数未从线上确认。 | `test_default_enrollment_needs_release_approval_and_separate_credentials`、`test_yaya2_migration_pins_existing_and_new_sessions`、`test_reservation_and_dispatch_require_current_consent_metadata` | 原问答表没有固定 Agent 版/授权修复边界。H09-11 候选只对已固定 2.0 的合法会话启用设备 ASK，旧会话继续阅读，不改绑或接旧付费模型。 |
| P0 不同授权代次的历史、提交及回读 | [reading_context](https://github.com/MumLauds/202610-zhiya/blob/cd9640aa6b62d7ac46c4649059f62b6db2bcd854/backend/app/services/yaya_agent.py#L279) 从合法到页事件取已读书证，现行语音/书证资格另查；Web 发言取同会话/版本/页/到页、晚于 grant 起点、同代次的 2.0 ASK/ANSWER，最近四个合格查询候选再过滤；来源归因查完整当前访页，仅返回是否已确认提及。助手回复不是儿童原话。 [finish_guidance](https://github.com/MumLauds/202610-zhiya/blob/cd9640aa6b62d7ac46c4649059f62b6db2bcd854/backend/app/api/v1/guidance.py#L94) 校验 Web 权限、revision/页和执行标识，绑定原代次；[finalize_answer_reply](https://github.com/MumLauds/202610-zhiya/blob/cd9640aa6b62d7ac46c4649059f62b6db2bcd854/backend/app/api/v1/reading_sessions.py#L935) 校验 Web 权限与已提交结果。两者不以读取最新 consent 作为额外写回门槛；旧事件可作为 Web 历史存在，但新代次查询过滤。 | `test_inflight_turn_is_excluded_after_consent_changes`、`test_incomplete_consent_blocks_provider_and_history`、`test_yaya2_idea_attribution_uses_child_history` | 原草案只复核设备代次和访页。H09-11/12 候选增加出站许可的原代次复核，设备 ASK 标记来源并与 Web 模型历史隔离。 |
| P0 重派与重复扣费 | [reserve_or_reason/_reserve/settle](https://github.com/MumLauds/202610-zhiya/blob/cd9640aa6b62d7ac46c4649059f62b6db2bcd854/backend/app/db/yaya_agent.py#L208) 在写事务复核代次及 UTC 日、家长/会话量和 lease；[YayaAgent.turn](https://github.com/MumLauds/202610-zhiya/blob/cd9640aa6b62d7ac46c4649059f62b6db2bcd854/backend/app/services/yaya_agent.py#L723) 使用 requestId 作账本 call_id，派发前再复核，供应商结果后结算。已确认派发拦截时结 0；缺 usage 保留预留，释放 lease。账本默认 2 个 UTC 日，限额/保留可配置。 [request_executions](https://github.com/MumLauds/202610-zhiya/blob/cd9640aa6b62d7ac46c4649059f62b6db2bcd854/database/schema.sql#L198) 和 [replay_execution](https://github.com/MumLauds/202610-zhiya/blob/cd9640aa6b62d7ac46c4649059f62b6db2bcd854/backend/app/api/v1/reading_sessions.py#L659) 管业务幂等、RUNNING、原结果/UNKNOWN，不保存外部发送权。 | `test_yaya_budget.py`、`test_reading_session.py`、`test_yaya2_timeout_replays_original_and_allows_new_explicit_turn` | 原设备收据与共享账本关系未定义。H09-12 审批持久关联、单一计费权威、崩溃结算及跨日保留。 |
| P1 回退与前端状态 | [guidance.py](https://github.com/MumLauds/202610-zhiya/blob/cd9640aa6b62d7ac46c4649059f62b6db2bcd854/backend/app/api/v1/guidance.py#L147) 2.0 API-016 家长亲子场景走 `turn` 且关闭追问，保存 ASK 并增加 revision；2.0 API-017 本地引导，保存 QUESTION/FEEDBACK，沿用固定儿童选项；[API-015](https://github.com/MumLauds/202610-zhiya/blob/cd9640aa6b62d7ac46c4649059f62b6db2bcd854/backend/app/api/v1/reading_sessions.py#L776) 家长 ANSWER 先落原回答再异步更新，追问可能再增 revision；旧会话保留旧链路，2.0 CHILD 问答走受限本地路径。Web ASK 许可拦截通常是已保存的 201 FALLBACK + `agentReceipt.reason`，原因也可能被优先的本地逻辑、资格或书源拦截覆盖。 [授权面板](https://github.com/MumLauds/202610-zhiya/blob/cd9640aa6b62d7ac46c4649059f62b6db2bcd854/frontend/src/components/YayaConsentPanel.vue) 提示联系管理员并保留撤回；[移动状态机](https://github.com/MumLauds/202610-zhiya/blob/cd9640aa6b62d7ac46c4649059f62b6db2bcd854/frontend/mobile/services/readingSessionMachine.js) 处理重放、超时和脱敏回执。 | `test_reading_guidance.py`、`test_yaya_agent2_api.py`、`YayaConsentPanel.test.js`、移动阅读测试 | H09-11 审批设备泛化错误和安全回退。Web 回执不是设备授权或数据契约。 |
| P0 语音授权与私有媒体 | [voice.py](https://github.com/MumLauds/202610-zhiya/blob/cd9640aa6b62d7ac46c4649059f62b6db2bcd854/backend/app/api/v1/voice.py) / [voice_access.py](https://github.com/MumLauds/202610-zhiya/blob/cd9640aa6b62d7ac46c4649059f62b6db2bcd854/backend/app/services/voice_access.py) Web Cookie、来源和 grant 前后复核，ASR 的 4 MiB/120 秒与 TTS 的进程内复用不等于持久设备去重。音频 TTL 300 秒，受来源复核；图像路径/格式独立。Agent 档案许可只覆盖芽芽 2.0 文本。 | `test_voice_api.py`、`test_voice_auth_integration.py`、`test_controlled_media.py` | H09-13 候选独立签批 ASR/TTS 治理；绑定来源/全部适用代次，禁止把 Agent 同意用作语音许可。 |
| P1 轮询/传输与 P2 演示可用性 | #99 的正式鉴权 seam 默认拒绝，单网络 owner、TLS/时钟校验、共享截止、POST 最多一次、媒体限流式。#98 `reader_core`、`reader_ui.c`、`reader_media.c` 用演示目录、版本/页及异步代次隔离，解码 Baseline JPEG。#93 `board_audio` 公开录音/播放/停止/清理/WAV 头，尚无安全分块录音读取。 | [#99](https://github.com/MumLauds/202610-zhiya/pull/99) 网络回归、#98 读页/解码及异步回归、#93 音频主机记录，实板/组合余量另验 | H09-09/10 维持硬截止及 DTO，H09-13 审批录音与图片格式，避免把本地 DEMO 当在线成功。 |


## 方案比较

| 评审维度 | A 家长先开会话，设备领取限权授权 | B 持久设备绑定及任务 |
| --- | --- | --- |
| 架构与数据 | 一个授权引用一个真实会话和固定版本，复用 Web 选择/创建及现有访问谓词。新增配对、凭证状态、小范围 adapter。 | 新增设备注册、持久关系、任务模型、切换、管理及迁移。可授予已批准的版本集合，必要时允许显式选书、建会话。 |
| 家长和设备交互 | 由家长端选书、开读、核对设备并确认。设备显示领取和当前页。更换任务或到期时由家长重新授权。 | 家长另有设备列表、家庭转移、儿童档案/版本或任务管理；设备有受限书架和任务选择。 |
| 最小权限与设备丢失 | 限单会话及操作，撤销或到期切断访问，丢失风险随短时窗口收敛。家庭更换只发新授权。 | 持久身份、任务与访问 token 都要分层撤销，丢失时查资产归属，儿童和设备授权的交集更复杂。 |
| 儿童、并发与结束 | 家长 Web 参与，首发 PARENT_CHILD，单设备槽、Web 可并行，结束后设备失效，续期重配。CHILD_SOLO 需 grant 扩展。 | 持久绑定可配置儿童任务、多设备和家庭转移，但仍须复核 grant、已审版本及会话有效期。完整解绑还需清理全部令牌、旧任务及媒体。 |
| 成本与延展 | 首发降低后端、Web 及设备改动量，优先验证权限和会话同步。 | 适合长期绑定及跨次自助阅读，需额外身份治理、运维与迁移。 |

**推荐待决**　A，先允许 assignment、受控当前页图片及向前翻页。由家长在 Web 开始并结束会话。问答和语音用独立开关与审批，所有未知操作默认拒绝。B 可在持久绑定和多任务成为明确需求后另行评审。

| 需求 | A 的支持范围 |
| --- | --- |
| HW-01 | H10/H11 交付后可从家长选定会话读取绘本、固定版本和当前页。 |
| HW-02 | 部分覆盖。首版在线设备显示当前页、缺图占位及合法下一页，禁用上一页。分支操作与实板解码另行验收。 |
| HW-03 | 候选二阶段受控 ASR，须完成限额、计费幂等、短录音和设备真联调。 |
| HW-04 | 候选二阶段仅当前页朗读或受限、已保存的当页 ASK；真实回答和播报依赖 H13。 |
| HW-05 | 候选第一阶段支持设备翻页写入同一会话并供家长读回，以及撤销后拒绝访问。设备问答记录依赖二阶段，Web 如何标记设备来源待决。 |

## 候选流程与状态

```mermaid
sequenceDiagram
    participant W as 家长 Web
    participant S as 设备授权与阅读服务
    participant D as 4.3C 设备
    W->>S: API-011 创建并以 API-015 开始会话
    D-->>W: 本机显示配对二维码及校验短纹
    W->>S: 确认设备和会话，签发一次性码
    S-->>W: pairingId、一次性码、过期时刻
    W-->>D: 家长在设备输入一次性码
    D->>S: claim，送码、设备标识和本次持有证明
    S-->>D: 短时设备凭证，只发一次
    loop 阅读前台轮询
        D->>S: GET assignment 读取权威当前页和修订
        W->>S: API-013 读回会话进度
    end
    D->>S: PAGE_CHANGED，原事件键和期望修订
    S-->>D: 保存事件 ID 和新修订
    opt 二阶段审批后
        D->>S: 已批准的当前页短问题，可选先受控转写
        S-->>D: 经校验的回答与已保存事件 ID
    end
    alt 家长撤销
        W->>S: 本人 Cookie+CSRF；候选免近期认证，严格备选 5 分钟内重认证
        S-->>W: 204，事务内 PENDING/ACTIVE→REVOKED
    else 码过期且未领取
        S->>S: PENDING→EXPIRED，释放设备与会话槽
    else 版本撤回/原会话终止/档案删除/功能关闭
        S->>S: 权威事务先置 REVOKED，递增单代次或全局 epoch
    end
    Note over S,D: 服务端在权威状态变化时立即失效，不等待设备下一次请求
    D->>S: 下一次轮询或重连复核
    S-->>D: 401/404 或终态，设备清理授权与私有缓存
```

设备本机先产生随机 `deviceId`（每次安装生成，允许重置）和本次配对随机秘密。二维码只显示标识与秘密的摘要 `deviceCommitment`，设备显示由摘要导出的校验短纹，家长在 Web 核对并显式确认再签发。家长发出的短码在设备输入，服务端以短码定位绑定至该摘要的 pending 记录，领取同时核验随机秘密。二维码短纹用于现场比对，不作凭证。公开标识、MAC、序列号和固件常量均不能证明物理板卡身份。此流程确认的是本次秘密的持有和家长选定关系。证书、出厂信任或签名持有证明需要单独评审。二维码无法扫描时可在 H10 评审替代的等强流程，首版不以裸短码退化。

公开配对串候选规范：`ZYPAIR/1:<deviceId>:<deviceCommitment>[:<shortCode>]`。版本段必须精确为 `ZYPAIR/1`，字段数只允许 3 或 4，各段无空白/控制字符；`shortCode` 仅为短纹字段名，若存在必须是重算得到的小写十六进制 `hhhh-hhhh`，绝不是八位领取码；省略时 Web/设备仍各自独立重算并核对，带值时必须与重算结果完全一致。Web 首次扫描/粘贴时只解析版本、字段数、字符集、规范 Base64URL 和长度，重新计算短纹并由家长核对；此时允许数据库不存在对应 PENDING，不得按 `deviceId`/`deviceCommitment` 查库或要求已有记录。家长显式确认后，才由 POST pairing-sessions 在服务端事务内校验本人当前会话、近期认证、上游权限、既有签发幂等及设备/会话占槽，创建 PENDING；占槽冲突按合同泛化，不能跨家庭查询设备或其承诺。claim 阶段才用一次性码定位 PENDING 并验证 proof；恢复查询只按本人 `readingSessionId` 和明确 `pairingId` 处理，不开放设备 ID 查配对接口。公开配对串可由家长手动粘贴（含剪贴板粘贴）；原始秘密、proof、Bearer、一次性领取码绝不进入剪贴板、URL、日志或二维码。版本或结构不符统一 422 `VALIDATION_ERROR`，不得降级到旧版本猜测。

| 事件 | 权威授权与设备界面 |
| --- | --- |
| 无记录/新装，或用户本机退出 | 无本次授权可用。设备显示未授权，退出清理本地状态。已发行授权只有 Web 撤销、到期或权威上游失效才在服务端终止。 |
| 家长确认并签发 | PENDING；允许 `PENDING→ACTIVE`、`PENDING→EXPIRED`、`PENDING→REVOKED`。码只在有效期限内进入一次兑换。 |
| 成功 claim | ACTIVE；设备收到凭证，经 assignment 复核后进入阅读。只允许 `PENDING→ACTIVE`，不得跳代次或复用旧收据。 |
| 超过期限 | `PENDING` 未领取则 `PENDING→EXPIRED` 并立即释放设备/会话槽；已 `ACTIVE` 的 token 到期则 `ACTIVE→EXPIRED`，设备有可信时间锚时本地先停用，无时间锚时停止直至可信在线复核。 |
| 家长领取前取消 | `PENDING→REVOKED`，码立即失效并释放槽；不得等待设备首次请求或重启清扫。 |
| 家长撤销或终态/上游权限失效 | `PENDING`/`ACTIVE→REVOKED`；版本撤回、原签发 Web 会话失效、会话终止、档案删除、设备功能关闭在权威状态变化时立即持久失效，不等待设备请求；设备收到终态拒绝后停止任务、清理凭证和私有缓存。 |
| 失联或 Wi-Fi 在线但业务不可达 | 服务端状态照常演进。设备先隐藏私有页并停止媒体及写操作，业务恢复后先 GET assignment 核对原未确认写入。 |
| 重新授权/更换家庭 | 新配对代次及凭证；旧代次清理，已有有效槽先由原家长撤销或等到期。新家庭不能查看或替换旧授权；新代次使用相同字符串键是独立收据，读取旧代次收据才 404。 |

## 第四轮定向修订与 v4.1 收尾（R01–R13）

本节是 2026-12-01 v4.1 对 PR #100 第四轮 HEAD `7def841` 的收尾修订，不是批准记录。所有“候选”“待批”字样仍是工程建议；H09-01～13 的批准人、日期、选择、PR 评论和批准 SHA 均未填写，也不得由本轮执行者代填。

| 编号 | 本轮合同处理 | 主要落点 | 状态 |
| --- | --- | --- | --- |
| R01 / P0 | DEVICE 不再作为 `Principal.role` 扩展；设备独立主体、窄投影、共享业务谓词 | 身份隔离、assignment DTO、H10-A A1/A3 | 候选待批 |
| R02 / P0 | 设备原键按配对代次独立持久化；服务端内部事件键；Web/设备收据隔离 | `device_event_receipts`、翻页事务、内部键碰撞 | 候选待批 |
| R03 / P0 | `auth_sessions.authenticated_at`；`0 <= now - authenticated_at <= 300000 ms`；NULL/未来/300001 均拒绝；撤销近期认证策略待签 | 签发、撤销、迁移 | 参数待批 |
| R04 / P0 | 扩展现有 `delete_session_rows`；保留 `event_evidence`、`story_versions` 续写来源清理与 `request_executions` 三条件；设备表前置 | 清理顺序、来源表、保留期 | 候选待批 |
| R05 / P0 | 终态不可逆；`PENDING→ACTIVE/EXPIRED/REVOKED`、`ACTIVE→EXPIRED/REVOKED`；权威状态变化持久撤销，全局 epoch 与单代次并用；重启/密钥/备份失败关闭 | 状态机、默认关闭、密钥轮换 | 机制待批 |
| R06 / P1 | 设备翻页首次 201、同键成功重放 200；新代次同字符串键独立 201，读旧代次收据 404；先 assignment 再原键有界恢复 | events、恢复流程、验收 C07/C10 | 候选待批 |
| R07 / P1 | 当前访页独立媒体句柄；设备固定 RGB Baseline JPEG；不复用 Web 预览/原图回退 | media、媒体转换、H12 | 规格待批 |
| R08 / P1 | H08 区分未绑定 claim 与绑定后 Bearer；正式域固定；禁明文/重定向/任意 URL 带 token | H08 适配、H11 | 实现待 H10/H11 |
| R09 / P1 | 手机浏览器扫码；桌面完整公开配对串粘贴（公开串可经剪贴板）；原始秘密/proof/Bearer/一次性码禁入剪贴板/URL/二维码/日志/跨账号临时状态 | Web 家长入口、二维码/短纹 | 入口待批 |
| R10 / P1 | 错误码、认证类型、重放状态、负例与正文/安全/验收矩阵同步；429/409 必须 `Retry-After`、GET 503 可选；全部响应禁缓存 | 错误表、examples、validator | 本轮同步 |
| R11 / P1（B 阻塞） | 设备 ASK 若入库必须隔离模型历史、儿童归因、报告与 TTS 来源；`consent_generation` 不足 | B 独立关口 | B 待批 |
| R12 / P1 | Web 配对期 3 秒被动读；轮询不自动引导、不付费、不重复 STARTED/事件；断线 RAM 仅一个无正文待确认结构 | 双端同步 | 候选待批 |
| R13 / P2 | 15 分钟/120 秒/3/3/7/8 秒候选；到期提示、重配路径、可控时钟与慢网测试 | 时限、演示可用性 | 参数待批 |

### 身份隔离与共享业务谓词（R01）

- `Principal.role` 继续只有 `GUARDIAN`、`CHILD`、`ADMIN`。设备**不是** Web Principal：不得新增 `DEVICE` 角色，不得构造 `Principal` 冒充家长或儿童，不得把 Bearer 写进 Cookie/会话，也不得进入任何 `role != CHILD`、`guardian_only` 或 `allow_admin` 分支。`owned_session`、`readable_story_version`、`SESSION_ACCESS` 只可按原签名服务 Web；H10 不得用 `Principal(role="DEVICE")` 调用它们。
- H10-A 新增独立 `DevicePrincipal`（候选字段：`pairing_id`、`guardian_id`、`profile_id`、`session_id`、`version_id`、`scopes`、`expires_at`、`generation`、`auth_epoch`）。所有资源身份由服务端配对行和会话行派生，客户端 `deviceId`、`readingSessionId`、`pageNumber` 只作匹配校验。设备响应不投影 `childProfileId`、昵称、报告、历史发言、Agent 同意、预算、Cookie 或 Web 管理字段。
- 共享业务谓词只提取**纯业务判断**：家庭/档案/会话归属、固定版本可见性、`PARENT_CHILD` + `IN_PROGRESS`、`grant_id IS NULL`、当前页与合法后继、版本未撤回、内容可投影。候选新增 `device_session_visible(db, pairing, now)` 与 `device_page_projectable(db, pairing, page, now)`，内部调用与 Web 相同的版本/状态/后继规则，但主体参数是 `DevicePrincipal`，不借用 Web 角色。Web 的 `owned_session`/`readable_story_version` 可重构为“薄 wrapper + 共享底层函数”，但不得改变现有 Web 行为。
- 设备只允许 A 的七个端点：签发、查询、撤销、claim、assignment、events、media。B 的 questions/ASR/TTS/receipt 在独立批准前不注册或返回明确禁用，不产生业务副作用。设备 `capabilities` 三项在 A 均为 `UNAVAILABLE`，`capabilityRevision` 固定 `0`。

### 配对证明、短期凭证与不可逆撤销（R02/R03/R05）

- 配对秘密：设备用安全随机源生成 32 字节本次秘密；`deviceCommitment` 为 `SHA-256(原始秘密字节)` 的无填充 Base64URL（43 字符），`deviceProof` 为原始秘密字节的无填充 Base64URL（43 字符）。服务端严格检查 43 字符、`[A-Za-z0-9_-]`、无 `=`、无空白、规范解码后恰为 32 字节；Base64URL 区分大小写，不得做大小写折叠；不接受长短变体、URL 编码、二次编码或填充。HTTP 样例保留 `MOCK[]` 占位符，但校验器必须另用独立虚构向量实际验证 32 字节、43 字符、规范尾部位、无填充、大小写敏感和 commitment/proof 摘要匹配，不能把占位符替换失败当作规范编码验证。`deviceId` 是可重置安装标识（16～64 字符不透明串），不具备抗克隆或物理认证能力。
- 二维码只含协议版本、公开 `deviceId`、`deviceCommitment`，不含码、token、proof 或家长/儿童信息。短纹从承诺派生，候选固定算法为 `SHA-256(UTF-8(deviceCommitment))` 的前 8 个十六进制字符（小写，展示为 `hhhh-hhhh`）；设备与 Web 各自计算并人工核对，短纹只用于现场比对，不是凭证，也不能替代完整承诺。
- 一次性码：CSPRNG 生成 8 位数字串并保留前导零，有效期 120 秒。服务端用**独立用途 HMAC** 保存查找摘要并避免活跃码碰撞；禁止对低熵码做普通 SHA-256 裸哈希后直接当查找键。码输入允许前导零，拒绝非 8 位、全角数字、空白和 Unicode 变体。
- 设备凭证：32 字节随机值，只下发一次，设备只存 RAM；服务端保存独立用途摘要。秘密、码、proof、token 不得进入日志、URL、Git、设备 Flash/NVS/SD 或浏览器持久存储。各用途密钥由服务端安全环境变量提供，缺配置时签发/领取失败关闭，不得回退到硬编码或空密钥。
- 单会话与同安装标识的 `PENDING/ACTIVE` 槽由写事务和唯一约束保障；跨家庭占槽不能覆盖或泄露另一家庭。先复核实时有效性并结算失效槽，再占新槽。一次领取原子消费并发行；失效条件与领取/撤销串行。同一 `deviceId` 在不同会话的活跃槽互斥。
- 候选限流：每来源 10 次领取尝试/分钟，每家长 5 次签发/分钟，每 pending 5 次失败，并设服务级预算。来源只取可信代理链解析结果，不信任任意 `X-Forwarded-For`；未知码、过期、已消费、错证明统一 404 `RESOURCE_NOT_FOUND`，限流统一 429 `RATE_LIMITED` + `Retry-After`，不泄露命中情况。错误证明不能让知道码的旁观者无限锁死合法配对；具体失败计数、取消 pending 和恢复策略待批，必须测试合法用户被阻断与恢复。
- 近期认证：现行 `auth_sessions` 只有 `token_digest`、`expires_at`、`revoked_at`，没有认证时间；`login`/`parent_unlock` 直接插入 session。H10-A 候选增量 `auth_sessions.authenticated_at`（nullable，毫秒 UTC）：登录/解锁成功写真实 `now`；签发要求 `authenticated_at` 非空，且 `0 <= now - authenticated_at <= 300000` 毫秒（含 300000，300001 即拒绝）。`NULL`、未来时间（负差值）或超过 5 分钟均返回 403 `REAUTH_REQUIRED`；禁止把 `expires_at`、Cookie 签发时间或客户端时间伪造为认证时间。原文曾把条件写反，v4.1 已明确为“超过 5 分钟或时间在未来才拒绝”，不存在“签发不足 5 分钟返回 403”的规则。
- 撤销候选只要求有效本人 GUARDIAN Cookie + CSRF + 授权所有权，**不要求**近期认证；这是对第三轮的待批准放宽。严格备选保留同一近期认证条件（`authenticated_at` 非空且 `0 <= now - authenticated_at <= 300000` ms）并返回 403 `REAUTH_REQUIRED`。两种方案都必须实时查撤销，不依赖客户端时钟；安全负责人签字前按严格备选实现或保持关闭。
- 15 分钟从 claim 成功开始，取原 Web session 到期、会话/档案/版本及其他上游期限的交集；不发 refresh token。码到期与 token 到期分别定义。状态机只允许 `PENDING→ACTIVE`、`PENDING→EXPIRED`、`PENDING→REVOKED`、`ACTIVE→EXPIRED`、`ACTIVE→REVOKED`。`EXPIRED`/`REVOKED` 是终态，不存在终态→`ACTIVE` 或终态→同代次重签的 SQL 路径。`PENDING→EXPIRED` 释放设备/会话槽；`PENDING→REVOKED`（家长领取前取消）立即作废码并释放槽；`ACTIVE→EXPIRED` 使 Bearer 立即无效。
- 权威触发清单：`story_versions.status` 变为 `WITHDRAWN` 的同一事务、`auth_sessions.revoked_at` 被置为非空或原签发 session 被删除、`reading_sessions` 进入结束/删除、`child_profiles` 删除、设备功能开关从开启变为关闭，都必须先持久化目标代次 `REVOKED`/全局 epoch，再提交业务变化。版本先撤回再恢复、session 重登、功能再开启都不是重新授权；设备在这段时间零请求也必须已失效，不能等 3 秒轮询或下次 Bearer 校验才处理；恢复只允许新建配对代次。跨服务场景必须由权威事务写入持久 outbox/同事务更新驱动 hook；hook 未完成时目标代次一律拒绝新请求并失败关闭，后台重试或补偿，不能留下可继续使用的旧授权窗口。
- R05 的持久机制候选：`device_pairings` 保存 `generation`、`terminal_at`、`terminal_reason`、`auth_epoch`；另设全局 `device_auth_state.auth_epoch`。单代次撤销（版本撤回、原签发 Web 会话失效、会话终止、档案删除、家长取消/撤销）必须在权威业务状态变化的同一事务或提交后立即执行的持久 hook 内置 `REVOKED`，同时写入 `terminal_at`/`terminal_reason`，不得依赖设备下一次请求才发现；撤回后再恢复内容也不得复活旧代次，只能新建配对代次。功能关闭、密钥轮换或安全事件递增全局 `auth_epoch`，所有旧 token/receipt 因 epoch 不匹配统一 401。
- 区分范围：单代次撤销只终止目标 `pairing_id`，保留其他家庭/会话的合法代次；全局 epoch 用于全量失效，必须与单代次终态同时持久，不能只靠其中一种。重启只恢复已合法提交的状态，不恢复旧设备授权；若终端行、epoch 或密钥版本不可判定则失败关闭（401/503，不签新凭证）。密钥轮换后旧 epoch 的 token/receipt 不得回退兼容。恢复旧数据库备份前先关闭设备功能；恢复后禁止沿用旧设备凭证摘要/签名密钥或旧授权，必须轮换设备凭证摘要、短码查找及媒体用途密钥（不动 Web Cookie/Agent 密钥），在恢复后的数据库内原子终止全部 PENDING/ACTIVE、更新全局 epoch 和密钥版本、清除旧私有临时媒体；只有业务数据校验通过且旧 token/收据/媒体均被拒绝并强制重新配对，才允许经人工批准重新开启。无法确认恢复流程已完成时维持关闭。不得宣称仅 SQLite 内的计数器能识别整个数据库回退，也不能把低水位备份当成重新授权。
- 响应丢失：码/token 不再返回秘密。Web 状态查询只给本人会话最近配对元数据；签发同键同内容返回 409 `PAIRING_ALREADY_ISSUED`，异内容返回 409 `IDEMPOTENCY_CONFLICT`；签发幂等作用域为家长账号 + 签发键（摘要包含会话、`deviceId`、`deviceCommitment`）。claim 重试返回 404；家长按原 `pairingId` 撤销后重配。终态最少元数据与配对重放证据候选保留 24 小时，不保留秘密；会话删除优先隐私清理，可早于 24 小时删除。查询另一代次不自动撤销它。

### 翻页 201/200、内部键与 Web 隔离（R02/R06）

- 设备 `POST /me/events` 只收 `eventType`、`pageNumber`、`expectedRevision`、`clientEventId`；`clientEventId` 为 1–64 ASCII `[A-Za-z0-9_-]`。服务端根据授权决定会话、版本、档案和合法后继，不接受客户端资源身份。
- 合法后继以 `story_pages.default_next_page_number` 为准，不按页号 +1；`null` 禁用下一页，自环拒绝。Web 分支仍按原规则。设备不得发送 `STARTED`、ANSWER、FEEDBACK、分支或结束。
- 设备写入与 Web 共用底层 `PAGE_CHANGED` 的会话状态、合法后继、`visited_pages_json`、事件与 revision 更新，但**不得直接调用 Web `save_reading_event` 冒充家长 principal**。候选新增 `save_device_page_event`：在 `BEGIN IMMEDIATE` 写锁内重新核验 `DevicePrincipal` 与作用域 → 查 `(pairing_id, client_event_id)` 设备收据与规范请求摘要 → 比较 `expectedRevision` → 写业务事件、revision、`visited_pages_json` 与设备收据。
- **顺序必须是先查收据、再比较 revision**。否则旧的成功事件会被当前 revision 误判为 409。收据命中且摘要一致时返回 200 与最小结果（`interactionEventId`、`revision`），不新增事件；摘要不一致返回 409 `IDEMPOTENCY_CONFLICT`。首次成功写事件返回 201。
- 设备原键按 pairing 代次独立持久化：`device_event_receipts` 唯一键 `(pairing_id, client_event_id)`，保存规范摘要、最小结果、内部事件 ID、写入 revision、创建时间。**新配对代次使用相同字符串 `clientEventId` 必须按独立首次事件处理并允许 201**，因为唯一键包含当前 `pairing_id`，不得搜索或复用旧代次收据。只有读取其他代次旧收据时才统一 404，不泄露另一代次是否存在；不得把“同键跨代次”误判为 409 或重放 200。
- 服务端生成内部事件键并保证会话内唯一；不得只用 `dev:` 前缀拼接就宣称隔离，因为 Web 的 `interaction_events.request_key` 可由客户端指定。内部键用 32 字节随机值或等强不可预测值，插入前在 `(session_id, request_key)` 唯一约束下检查与 Web 键碰撞；碰撞则有限重试，仍失败返回泛化 409。内部键只用于业务事件行，**不得**直接作为 Web 幂等收据或 `request_executions.client_request_id`。
- 设备不插入可被 Web 查询的设备专属 `SESSION_EVENT` 收据；如采用经过验证的隔离方案，也必须保证 Web 用相同 `clientRequestId` 查询时无泄露、无额外写入、无 500。候选允许返回泛化 `IDEMPOTENCY_CONFLICT` 或 `SESSION_CONFLICT`。对 Web 恶意提交恰好相同内部键：唯一约束只允许一方提交，另一方得到泛化冲突；不得把设备收据、token 或来源信息回给 Web。
- 持久来源标记与短期收据分开：`device_event_origins`（候选）以 `interaction_event_id` 为 FK 记录 `pairing_generation` 和最小来源，随事件删除；`device_event_receipts` 可在 24 小时后清理，但来源提示仍可由事件行/来源表恢复。API-013 家长侧仅追加可选“设备翻页”提示，CHILD 投影不变；不得把设备来源写成儿童发言或模型历史。
- 写与撤销以提交先后为边界；并发 Web/设备同 revision 仅一个成功。原键异内容 409；同键已成功 200 且不新增事件；明确失败的同键结果稳定，用户明确触发下一操作才可用新键。断线/504 先 GET assignment：若 `lastDeviceEvent` 已确认原键与 revision 则不重放；否则允许纯翻页在授权有效且保留原键、原请求体、原 revision 和原配对代次的前提下有界重放（候选最多 2 次，服从 3 秒截止与退避）。无收据不等于未提交；回放仍靠唯一约束保证至多一次效果。旧回执不可重绘当前页；重启丢键后只读取权威状态，不自动补写。断线 RAM 最多保留一个不含阅读正文的待确认结构，字段固定为 `clientEventId`、规范原请求体、`expectedRevision`、`pairing_generation`；不得扩展为离线队列，不得离线补写，不得重启自动补发。

### 当前访页媒体与设备 JPEG（R07）

- A 图片只允许同授权代次、固定会话/版本、当前访页的已验证不可变资源。资源键候选为服务端 HMAC 不透明句柄或数据库随机引用；选择 HMAC 时固定域分离、规范编码、绑定 `(pairing_generation, session_id, version_id, page_no, page_event_id)` 而非仅页码、时效、常量时间验证及密钥轮换。不得把儿童/家长明文 ID 塞进可解码引用。句柄泄露不等于访问权，必须 Bearer 再核验；错误目标 404，撤销后 401。重复轮询同一访页不得无界产生数据库记录。
- 设备输出固定 **RGB Baseline JPEG**，最大边界 400×300，等比不裁切，压缩体 ≤256 KiB（均为候选上限，待 H12 实板确认）。透明/CMYK 源先按产品确认的固定底色合成为 RGB，禁止直转黑底；仅接受可解码单帧源。由已核验的固定媒体快照转换；拒绝不支持/超限源，限制源像素、源字节、转换并发和缓存体积；缺图或确定不可投影可用 `null` 占位，占位不冒充正文，依赖故障按合同返回 503。
- **禁止**设备降级返回 PNG/WebP 或未受控原图，禁止复用 Web `delivery_image` 的 WebP/原图回退语义；Web API-024 行为不变。转换在短事务外完成，首字节前再次复核；已发字节不可撤回。响应 `Content-Type: image/jpeg`、`Cache-Control: private, no-store`、`X-Content-Type-Options: nosniff`；反代/审计不记原始 key。
- 合同校验只证明 `Content-Type: image/jpeg` 和响应头的**静态 MIME 声明**，不证明字节确实是 JPEG、能解码、尺寸/颜色/压缩体符合上限，也不证明实板可显示。H12 必须实际解码并测 400×300、RGB、≤256 KiB、PSRAM/缓存/首字节时限；未实测前仍是候选，不得把 MIME 校验写成 JPEG 编码或实板验收通过。
- H12 实板确认上限、颜色、PSRAM 余量、缓存和 JPEG 解码后才最终开放；未确认前保持候选值并在合同中标注“待 H12”。

### H08 两阶段凭证适配与固定域（R08）

- 现行 H08 `transport.c` 的 `device_authorize_formal()` 固定返回 `false`；`exchange()` 只组装 `Host`、`Connection`、`Accept`、`Content-Type`、`X-Mock-Error`，没有 `Authorization` 头；formal 模式拒绝 `demo_ca`/`mock_scenario`；TLS 前要求 `device_wifi_clock_ready()`。`device_api.h` 只有 `device_session_t`，没有 assignment DTO。以上是 H08 现状，不是 H10 已实现。
- H10/H11 必须分两阶段：
  1. **未绑定 claim**：设备只发 claim JSON（`deviceId`、`pairingCode`、`deviceProof`），不带 Bearer、Cookie、CSRF；只允许固定正式域名 + TLS，不允许 `demo_ca`、明文 HTTP、重定向或任意 URL。未绑定阶段不得调用 assignment/events/media。
  2. **绑定后 Bearer**：claim 成功后在 RAM 装 token；`device_authorize_formal()` 只在 token 已装载、正式域名/CA/时钟校验通过时返回 true；`exchange()` 增加 `Authorization: Bearer <token>`，token 只来自 RAM。禁止 query 参数、URL userinfo、Cookie 或混合凭证。
- `device_url()`/`device_request()` 增加固定 host/port/path allowlist；formal 模式拒绝绝对 URL、其他 host、明文、`demo_ca`、`mock_scenario` 和 3xx 跟随；`Location` 不得带 token 或改写目标。H08 必须新增 `device_assignment_t` 解码、错误码映射和 200/201/401/403/404/409/413/415/422/429/503/504 状态映射；否则 H11 实板接入维持 `BLOCKED_BY_H08`，H10-A 后端可并行但不能宣称已联调。

### 桌面/移动配对入口与短纹（R09）

- 移动端：家长用本人已登录的浏览器在**同一账号、同一会话**内扫描设备屏幕二维码，核对短纹并显式确认后签发；二维码只含公开信息，不含一次性码/token/proof。
- 公开配对串仅允许候选格式 `ZYPAIR/1:<deviceId>:<deviceCommitment>[:<shortCode>]`：版本段必须精确为 `ZYPAIR/1`；字段数只允许 3 或 4；`deviceId` 16–64 个 `[A-Za-z0-9_-]`，`deviceCommitment` 43 字符 Base64URL；`shortCode` 仅为短纹字段名，若存在必须是重算得到的小写十六进制 `hhhh-hhhh`，绝不是八位领取码，省略时仍须 Web/设备独立重算并核对。Web 首次扫描/粘贴只校验版本、字段数、长度、字符集和规范 Base64URL，重新计算短纹供家长核对，并允许数据库不存在对应 PENDING；不得按 `deviceId`/`deviceCommitment` 查当前 PENDING。家长确认后由 POST pairing-sessions 在事务内创建 PENDING；claim 才用一次性码定位并验证 proof。版本或结构不匹配统一 422 `VALIDATION_ERROR`，不得猜测旧版本或降级成裸 ID。
- 桌面端允许粘贴完整公开配对串（`ZYPAIR/1` + 三/四段），由 Web 解析并展示短纹供人工核对；不得只接受短纹或裸 `deviceId`。首次解析/粘贴只做格式与规范校验、短纹重算，允许不存在 PENDING，家长确认后才创建 PENDING。公开配对串可由家长手动粘贴（含剪贴板粘贴）；但设备原始秘密、proof、Bearer 和一次性领取码绝不进入剪贴板、URL、二维码、日志、聊天工具或跨账号临时状态。配对码只在设备端输入，token 只在设备端 RAM。短纹只用于核对，不是凭证。账号切换时前端清空配对输入、二维码和响应；新家庭不能替换他家槽。
- 二维码无法扫描时，H10 评审等强替代流程；首版不以裸短码退化，也不允许“只输 8 位码即完成绑定”。

### 双端 revision、被动同步与 3/3/7/8 秒（R12/R13）

- 设备前台每 3 秒发起 `GET /me/assignment`，单次总截止 3 秒（含 H08 读重试），同一时刻只发一个请求；claim 成功、前台恢复、重连、写结果/冲突后立即读取。assignment 同时验证业务可达性和授权。
- Web 在配对活动期间前台每 3 秒**被动**读 API-013，单在途请求，合并新 revision，不覆盖未确认本地写入；轮询不得自动触发引导、追问、STARTED、付费调用或重复事件。家长原有显式操作和合法功能保持不变；其他会话不无条件启用高频轮询。
- 双方共用同一会话 revision；同 revision 只确认同一页，旧 revision、旧代次、取消后的响应不得覆盖页面或续期。设备写回执只确认提交，图文由最新 assignment 渲染；家长翻页后设备由轮询跟进。设备 RAM 只保留一个待确认事件（原 `clientEventId`、规范原请求体、原 `expectedRevision`、原 `pairing_generation`，不含阅读正文），重连先核对 `lastDeviceEvent`，无离线补写、无重启自动补发。
- 撤销发现：服务端撤销提交后立即拒绝后续授权检查；健康链路候选从撤销提交起 7 秒内发现并隐藏（3 秒轮询 + 3 秒请求 + 1 秒 UI）。硬截止取“最近一次验收通过的 assignment **发起时刻** + 8 秒”的单调计时与 token 到期中较早者。坏包、DNS/TLS/时钟失败、轮询超时、503、422 立即隐藏私有图文，停止录音、播放与写操作；Wi-Fi、health、媒体成功、旧 revision、迟到/取消响应均不续期。媒体占网络也不能阻止屏幕按时清除，需独立计时和 LVGL 刷新实测。
- 恢复需隐藏后新发起的有效 assignment；暂时不可达可在 RAM 保留未过期 token 和一个不含正文的原请求结构（`clientEventId`、规范原请求体、`expectedRevision`、`pairing_generation`），其他私有缓存清除。401/过期清除全部，禁止离线补写或私有数据持久化。设备与家长界面都显示明确到期提示和“重新配对”路径；不得通过延长授权、跳过 TLS 或关闭硬截止来消除课堂演示失败。

### 增量迁移、删除与回滚（R04/R08）

- 候选增量：`auth_sessions.authenticated_at INTEGER NULL`；`device_pairings`（家长、原签发 auth_session、档案、会话、固定版本、配对代次、独立摘要、状态、期限、终态、auth_epoch）；`device_event_receipts`（代次 + 原键唯一、摘要、最小结果、内部事件 ID、revision）；`device_event_origins`（事件生命周期来源）；`device_auth_state`（全局 epoch）；必要的限流/脱敏审计状态。
- 迁移必须覆盖：新库、旧库重复迁移、FK 顺序、旧版本读写兼容、过期槽清理、终态/收据保留清理、备份恢复。SQLite 用 `BEGIN IMMEDIATE` 写锁内重核权限；锁内不做网络、图片转换、付费调用。迁移不修改正式 API v0.4、不新增 Agent 金额账本或语音表。
- 删除必须**扩展现有** `cleanup.delete_session_rows`，不得用不完整设备顺序替换原函数。候选前置设备表：`device_event_receipts` → `device_event_origins` → `device_pairings`；随后保留原函数既有顺序与条件：`event_evidence`（按 `interaction_events` 子查询）→ `interaction_events`（按 `session_id`）→ `reading_reports` → `request_executions`（`session_id = ? OR source_reading_session_id = ? OR (scope_type = 'SESSION_CREATE' AND json_extract(response_body, '$.data.readingSessionId') = ?)`）→ `story_versions` 续写来源清理（`DRAFT`/`PENDING_REVIEW` 转 `CHECK_FAILED`，并清空 `source_version_id`、`source_session_id`、`source_revision`、`source_page_no`、`resume_page_no`、`source_visited_pages_json`）→ `reading_sessions`。`profiles.delete_profile` 复用同一扩展，并在删除 grants/档案前完成会话清理。不得只删会话留下配对/收据/来源，也不得保留完整设备身份、密钥或删除后的儿童关联。终态元数据与重放证据最多 24 小时且无秘密；会话/档案删除优先隐私清理。
- 回滚：先关闭 H10-B 出站与新派发，停止/隔离在途请求并结算既有费用；必要时关闭 H10-A 入口、递增 epoch、吊销全部设备凭证。保留已合法提交的阅读事件、Web 档案许可和增量状态供诊断；按批准保留政策清理。不得用重启清除业务事实，不得让重新启用复活旧授权。main 的 `deploy-hk.yml` 在 push main 时触发部署，合并前必须独立批准发布边界。
- 默认关闭：候选 `ZHIYA_DEVICE_API_ENABLED=false`（实际名称按仓库规范），隔离环境显式开启。关闭时不注册设备路由（404/405）或使现有 token 因 epoch 失效；不得产生业务副作用。停用要吊销旧授权并确保重新启用不复活；重启不得清除已合法提交的业务事实。H10-A 与 H10-B 分别审批，A 通过不等于 B 通过。

### 错误码、缓存与样例一致性（R10）

统一候选错误码及适用场景：

| HTTP | 错误码 | 适用场景与可重试 |
| --- | --- | --- |
| 401 | `AUTH_REQUIRED` | 设备 token 无效/过期/撤销/epoch 不匹配；Cookie 单用或混用；不可重试，清理私有态 |
| 403 | `FORBIDDEN` | 已识别但动作超范围；不可重试 |
| 403 | `CSRF_INVALID` | Web 写请求 CSRF 失败；不可重试 |
| 403 | `REAUTH_REQUIRED` | `authenticated_at` 为空、未来时间（负差值）或超过 300000 ms；严格撤销备选；不可重试 |
| 403 | `CAPABILITY_UNAVAILABLE` | B 能力关闭/许可失效；不可重试 |
| 404 | `RESOURCE_NOT_FOUND` | 目标不存在/不可见/错代次/错页/错版本；统一不泄露存在性；不可重试 |
| 409 | `SESSION_CONFLICT` | revision/状态/后继冲突；不可重试，先读 assignment |
| 409 | `PAIRING_CONFLICT` | 跨家庭/设备槽冲突；泛化，不泄露占槽家庭；不可重试 |
| 409 | `PAIRING_ALREADY_ISSUED` | 同签发键同内容重复；不再显示码；不可重试 |
| 409 | `IDEMPOTENCY_CONFLICT` | 同键异内容/内部键碰撞；不可重试 |
| 409 | `REQUEST_IN_PROGRESS` | 原请求仍在执行；可重试，带 `Retry-After` |
| 413 | `REQUEST_TOO_LARGE` | JSON POST 超 2048 B 或声明体超限；不可重试 |
| 415 | `UNSUPPORTED_MEDIA_TYPE` | ASR/媒体类型不支持；不可重试 |
| 422 | `VALIDATION_ERROR` | 字段/编码/长度/值非法；不可重试 |
| 422 | `DEVICE_CONTENT_UNSUPPORTED` | 当前页正文/图片不可投影；不可重试，设备隐藏并等新快照 |
| 429 | `RATE_LIMITED` | 领取/签发/新键/读频率超限；可重试，必须带 `Retry-After` |
| 503 | `DEPENDENCY_UNAVAILABLE` | 只读依赖故障；GET 可重试，`Retry-After` **可选**；写仅当可证明无副作用才可重试 |
| 504 | `REQUEST_OUTCOME_UNKNOWN` | 写/付费结果未知；不可重试，禁止换键自动补发 |

B 专属保留：`PAID_RESULT_UNAVAILABLE`、`PAID_SOURCE_UNRESOLVED`、`PAID_BUDGET_EXHAUSTED` 及语音/账本既有映射；A 不得用这些码伪装已实现。代理生成的 HTML/连接错误不是契约错误；未知未实现 B 路由返回 404/405 或明确禁用，不产生业务副作用。所有设备及配对响应（含 4xx/5xx/429）必须 `Cache-Control: private, no-store`；媒体另加 `X-Content-Type-Options: nosniff`；204 无体。校验器必须拒绝：重放 201、Cookie/Bearer 混用、非规范 proof/commitment、错误代次、A 能力 `AVAILABLE`、旧页媒体、PNG/WebP、可缓存错误、重复 JSON 键、U+0000、非法 UTF-8/代理字符、超限、429/409 `REQUEST_IN_PROGRESS` 缺失 `Retry-After` 以及 503 出现非法 `Retry-After`。`examples.json` 顶层解析也必须用重复键钩子和非法常量钩子拒绝 `NaN`/`Infinity`，不能只校验内层响应。GET 503 无 `Retry-After` 是合法样例，不得误判。

### B 的独立关口（R11，仍阻塞）

A 的设备请求、被动同步、当前页 JPEG 和 assignment 不派发任何 AI/语音供应商调用。B 若未来入库设备 ASK，必须分别批准：出站许可、部署资格、固定 Agent 2.0、书证、原档案 `consent_generation`、设备代次和语音独立许可。设备 ASK 行必须显式隔离模型历史、儿童发言归因、阅读报告与 TTS 来源；仅标注 `consent_generation` 不足。第三轮 B 的双代次、历史、账本、UNKNOWN、语音、付费替身验收全部保留，不能为通过 A 测试删除或弱化。

## 候选端点与 DTO

下列均为 **DRAFT / 未实现**。JSON 成功 `{data, requestId}`，错误 `{error:{code,message,retryable},requestId}`；204 无体，媒体成功二进制。**所有设备及配对响应（含错误、限流）** 均 `Cache-Control: private, no-store`；媒体另 `X-Content-Type-Options: nosniff`。所有字段必填且非 null，除表中另述。原请求键使用 1–64 B 的 `[A-Za-z0-9_-]`。拒绝未知字段、重复 JSON 键、非法 UTF-8、U+0000 和无效代理字符。`Id` 表示严格整数 1～9007199254740991；页码同范围且按有效页面限制；`Rev` 是 0～9007199254740991 的严格整数。 `storyVersionId` 是版本主键，`versionNumber` 是同书版本的业务序号（正整数），`readingSessionId` 是会话主键，`revision` 随会话事件变化。时间为 UTC RFC 3339。设备/配对标识为不透明字符串，候选 16～64 Base64URL 字符，非业务 ID。新端点及 adapter 的路径和编号须正式登记。

| 方法与候选路径 | 身份、请求与前置条件 | 成功投影 | 失败、竞态与审计 |
| --- | --- | --- | --- |
| POST `/api/v1/devices/pairing-sessions` | GUARDIAN + Cookie/CSRF + 近期认证（候选 `authenticated_at` 非空且 `0 <= now - authenticated_at <= 300000` ms，待批）；显式确认本机短纹和本人 IN_PROGRESS PARENT_CHILD 会话。JSON `readingSessionId:Id, deviceId:string, deviceCommitment:string, clientRequestId:string(1–64)`。摘要候选为 32 字节的 Base64URL 表示（43 字符）。 | 201 `pairingId:string, pairingCode:string, expiresAt:time`（码期限）。码候选 8 位数字串，保留前导零。 | 401/403 `REAUTH_REQUIRED`/404/409/422/429。签发先核对权威归属，事务内占用设备和会话槽。原键同内容重复用 409 `PAIRING_ALREADY_ISSUED`（不再显示码），异内容 409 `IDEMPOTENCY_CONFLICT`。记签发/拒绝与请求标识。 |
| GET `/api/v1/devices/pairing-sessions?readingSessionId={id}` | 当前登录 GUARDIAN + Cookie，严格校验唯一 `readingSessionId:Id` 及本人会话，无请求体。 | 200 `{pairing:null}` 或 `{pairing:{pairingId,status,expiresAt}}`，状态为 PENDING / ACTIVE / EXPIRED / REVOKED，仅投影本会话最新代次。 | 401/403/404/422/503；实时计算上游失效，成功只聚合，禁止返回配对秘密。 |
| POST `/api/v1/devices/pairings/claim` | 只接受专用兑换。JSON `deviceId:string, pairingCode:string, deviceProof:string`，证明为本次随机 32 字节 Base64URL（43 字符），服务端比较其摘要。拒绝携带 Cookie 或设备 Bearer 的兑换请求。 | 201 `deviceId:string, accessToken:string, expiresAt:time`。不透明 token 候选 32 字节随机值，Bearer，仅响应中交付。 | 无效、过期、已消费、错设备/证明统一 404 `RESOURCE_NOT_FOUND`；结构错误 422、限流 429。复核上游后原子消费和发证。记录成功/拒绝及限流，丢失响应由家长撤销原代次并重配。 |
| GET `/api/v1/devices/me/assignment` | 设备 Bearer，无请求体或资源选择查询。重新检查授权及 `assignment:read`。 | 200 完整当前页快照，见下。 | 401 无效/过期/撤销、403 缺 scope、404 无可见目标、422 `DEVICE_CONTENT_UNSUPPORTED`、503 依赖；幂等读。按需要审计拒绝，重复成功读只聚合必要指标。 |
| DELETE `/api/v1/devices/pairing-sessions/{pairing_id}` | GUARDIAN + CSRF + 授权所有权，空体。第四轮候选**不要求近期认证**（待安全签字）；严格备选保留 5 分钟重认证。现行 `auth_sessions` 无可检查的认证时间，H10 候选增加 `authenticated_at`，旧记录为空需重登。 | 204，覆盖 PENDING 取消或 ACTIVE 撤销；无体。 | 本人同代次重复撤销仍 204；不存在/跨家庭 404、严格备选 `authenticated_at` 为空/未来/超过 300000 ms 时 403 `REAUTH_REQUIRED`。与 claim 串行；若 claim 先提交，则撤销其 token。记录一次状态转移。 |
| POST `/api/v1/devices/me/events` | Bearer + `reading:page-change`。JSON `eventType:"PAGE_CHANGED", pageNumber:Id, expectedRevision:Rev, clientEventId:string(1–64)`，只许当前页的合法后继。 | **首次 201；同键成功重放 200** `interactionEventId:Id, revision:Rev`，重放不新增事件。 | 401/403/404/409/413/422/503/504。与 Web 共用会话状态和事务，但设备不冒用 Web principal；按 `(pairingId, clientEventId)` 独立收据隔离回放，内部事件键不得成为 Web 收据。 |
| POST `/api/v1/devices/me/questions`（二阶段） | Bearer + `reading:ask`。JSON `pageNumber:Id, expectedRevision:Rev, clientEventId:string(1–64), inputText:string(1–200)`，首轮只允许「这一页发生了什么？」或「故事里有谁？」。 | 201 `interactionEventId:Id, revision:Rev, status:GENERATED/FALLBACK/BLOCKED, outputText:string`。BLOCKED 使用安全提示内容，不返回可播事件能力。 | 422 校验失败、409 状态冲突、429 配额拒绝、504 结果未知。付费调用前后查授权及到页，按原键执行；审计仅记状态及计费调用标记。 |
| POST `/api/v1/devices/me/voice/transcriptions`（二阶段） | Bearer + `voice:asr`。multipart `file` 二进制，`readingSessionId/pageNumber/revision` 十进制字段，另候选 `Idempotency-Key` 头（1–64 字符）。设备短录音候选 0.5–10 秒、16 kHz 单声道 PCM16 WAV，384 KiB 文件防护上限；格式、multipart 上限及独立语音许可见下文。 | 200 `text:string, status:"RECOGNIZED", reliable:boolean`。低可信或非允许短题不自动派发问答。 | 401/403/404/409/413/415/422/429/503/504，复用语音错误映射及同键计费占位，禁止从未知结果自动重发。录音不入审计。 |
| POST `/api/v1/devices/me/voice/syntheses`（二阶段） | Bearer + `voice:tts`，同上候选幂等头。JSON 恰为 `{interactionEventId:Id}`（本设备与适用出站许可的当前代次、本次到页的可播 ASK）或 `{readingSessionId:Id,pageNumber:Id,revision:Rev}`。无 text、preload、声线选择。 | 201 `audioUrl:string, expiresAt:time`，URL 为对应设备媒体相对路径，期限取媒体及有效授权中较早者。 | 401/403/404/409/422/429/503/504。核验来源、同键计费和媒体授权，记录受控事件/页来源及结果。 |
| GET `/api/v1/devices/me/media/{resource_key}` | Bearer + `media:image` 或 `media:audio`，空体。候选资源键为服务端不透明引用，1–256 B 的 `[A-Za-z0-9_-]`，登记为授权/会话/版本/当前访页或当前到页事件范围。A 只允许同代次、固定会话/版本、当前访页图片。 | 200 二进制；A 固定 RGB Baseline JPEG，候选 ≤400×300、等比不裁切、≤256 KiB；`private, no-store` + `nosniff`。不返回 PNG/WebP/未受控原图。 | 401/403/404（错会话/页/版本、过期、失效来源）/503 安全读；同键须实时复核。审计拒绝与聚合读取，无原始 key。 |
| GET `/api/v1/devices/me/paid-operations/{operation}`（二阶段） | Bearer + 对应原动作 scope；路径 `operation` 为 `ask`、`asr` 或 `tts`。头 `Idempotency-Key` 取原 `clientEventId` 或原语音幂等键，无请求体。 | 200 `{state:"SUCCEEDED",result:原成功 data 或 null}` 或 `{state:"FAILED",error:{code,message}}`。 | 401/403/404/409/429/503/504，复核设备与适用出站许可代次和来源。只读，无供应商调用或额度消耗。 |

A 省略持久 `/devices/{device_id}/binding`、常驻 heartbeat 和家庭书架。撤销按代次定位。任务字段 `childProfileId` 与 `grantId` 仅服务端使用。设备 DTO 如下，均必填，只有明示字段可为 null。

| 字段 | 含义与约束 |
| --- | --- |
| `deviceId, readingSessionId, storybookId, storyVersionId, versionNumber` | 不透明设备标识、正整数业务 ID、版本序号。 |
| `mode, status, expiresAt, currentPage, revision` | 首阶段固定 PARENT_CHILD、IN_PROGRESS；返回有效授权截至时间及权威页/修订。 |
| `page.text, page.imageRef, page.defaultNextPageNumber` | 当前页正文最多 768 B UTF-8；受控图片引用或 null；合法后继页或 null。先校验设备当前页，缺图用占位。 |
| `capabilities, capabilityRevision` | 必填最小能力位及配对内递增提示版本。A 三项均为 `UNAVAILABLE`，`capabilityRevision` 固定 `0`；B 独立批准后才可出现 `AVAILABLE`，且每次变化递增。 |
| `lastDeviceEvent` | null 或 `{clientEventId, interactionEventId, revision}`，仅该授权代次最近一次成功设备事件的最小回执。Web 并行写入不覆盖它。设备同一时刻仅一个待确认写入；其他设备及家长事件、文本、报告均不投影。 |



### Agent 授权与设备能力（第三轮待批）

H10-A 只开放 assignment、当前页图和合法下一页。配对、查询及撤销不写载入 Agent 档案授权。推荐阅读能力独立于 Agent/语音同意，设备上游整体失效才撤销所有能力。H10-B ASK、ASR、TTS 默认关闭，按项审批。服务端不信任设备提供的角色、档案、Agent 版本、许可或历史。

| 判定层 | 权威来源、检查与期限 | 撤销及设备结果 |
| --- | --- | --- |
| 家长身份及会话所有权 | 签发/管理使用实时 Web GUARDIAN Cookie，写用 CSRF；签发候选要求 `authenticated_at` 非空且 `0 <= now - authenticated_at <= 300000` ms（`auth_sessions.authenticated_at`，待批），撤销候选只要求本人 Cookie + CSRF（严格备选保留同一近期认证条件，均待批）。设备从原签发会话和会话/档案归属派生，使用独立 `DevicePrincipal`，禁止把 Bearer 转成 Web principal。 | 家长注销或原签发会话失效后，设备整体失效，401 并清理；终态/epoch 不因重登或恢复配置复活。别家、同家其他档案或会话的资源统一不可见。 |
| 会话、正式 CHILD grant、固定书版 | 每操作核同家长/档案、固定会话和版、当前页/访问、状态、revision 和合法后继。首版只有正在进行的 PARENT_CHILD。CHILD grant 的版本白名单、档案、时限和撤销仅用于以后单独获批的模式。 | 会话结束、档案删除、固定版撤回或模式脱离范围，401 并隐藏。只错目标/访页返回 404 或 revision 冲突 409。 |
| 配对代次和 scope | 每次查设备 Bearer 摘要、服务器保存的代次、动作和候选 15 分钟有效期；签发时间/到期与现有设备上游取交集。 | 解绑、重配停用旧代次的执行/结果/媒体。单纯重配不改变 Agent 代次。 |
| Agent 版本与部署资格 | 读取现有会话 pin 和实时部署资格，候选 ASK 限 pin 2.0、家长监督和可出站的馆藏书证。部署 off、名单移除或缺 pin 均禁止该 ASK 出站。 | 原会话版本固定。任何一关失败不向旧模型、其他模型或其他角色转派。正常阅读可继续。 |
| 档案 Agent 出站许可 | 当前档案的活跃确认、告知、grant 起点、到期（正常确认 30 天）和 `consent_generation`，在取历史、预留、派发前、设备写回、回执和 ASK 派生媒体时核对应原代次。 | 撤回、过期和重授使旧任务不可交付，即使设备未重配。合法历史按 Web 规则保留。明细仅由家长 Web 查看。 |
| 语音供应商许可 | ASR/TTS 分别要求批准的独立处理范围、当前来源及家长许可；ASK 派生音频同时要求原 ASK 的 Agent 许可和当前语音许可。 | 可继续当前页图文。撤销受影响的录音、转写、音频和在途任务，独立许可的其他操作按各自条件判定。 |
| 内容与费用 | 当前访页书证/许可、短题、适龄筛查、同键幂等、共享 Agent 账本和设备开销门槛由服务端判定，不写入凭证。 | 内容阻断、已批准本地回退、费用拒绝与未知执行按下表分别处理。已发生外部调用据实结算。 |

候选沿用 11 个端点，只给 assignment 增加必填 `capabilities:{ask,asr,tts}`，值为 `AVAILABLE` 或 `UNAVAILABLE`，以及 `capabilityRevision:Rev`。H10-A 返回全关闭与 0。展示许可是提示，实际操作始终实时检查。候选版本号仅在配对代次内递增；服务端比较隐藏的许可及策略依赖，即使两次轮询之间有撤回再授、有效位没有净变化，也递增。允许同一阅读 revision 上更新能力，旧配对、旧阅读 revision、旧能力版本、取消或迟到响应不能复开。能力变化清除既有可选功能产物，用户可在通过新快照后重新开始仍获准的其他操作。设备发起可选操作时在 RAM 关联当时的 capabilityRevision 和访页，回调只可更新仍匹配的视图。无法给出可信能力版本时拒绝整个快照。此字段不携带或编码 `consent_generation`、档案 ID 或告知详情。独立能力查询会争用单网络通道，首版保留在 assignment。

| 条件 | 主线 Web 语义 | 候选设备结果与提示 |
| --- | --- | --- |
| 无许可、已过期、待核对 | GET 分别 NOT_GRANTED / EXPIRED / REVIEW_REQUIRED；2.0 出站可为 `PROFILE_CONSENT_REQUIRED` 安全回退。元数据异常包括缺代次、缺/未来 grant、旧告知版本和无法成立的期限。 | 相关能力 UNAVAILABLE，操作或本代次的旧收据访问 403 `CAPABILITY_UNAVAILABLE`，提示「暂不可用，请家长在网页查看」。不传 Web 枚举/原因或自行确认；仍可读图文。 |
| 部署关停/未准入、旧版、语音许可不满足 | Web 依原版本/路径及负责人策略，`deploymentEligible` 与档案同意分开。 | 受影响操作统一 403，禁止临时放宽或重新 pin。 |
| 重配、重授、换页、旧媒体 | Web 历史的展示、提示、出站上下文判定各自独立。 | 旧设备 Bearer 401；新有效凭证查旧代次/访页收据或媒体 404。原许可丢失时同一设备的相关操作 403；读取不重新派发。 |
| 授权/账本依赖故障、预算、内容 | 实际回执可区分 `BUDGET_LEDGER_UNAVAILABLE`、次数/并发和 `SAFETY_BLOCK`。 | 仅可选依赖失败时 assignment 可返回阅读，受影响能力关闭，操作 503 `DEPENDENCY_UNAVAILABLE`；共享预算、并发与设备配额见费用段。内容拒绝不出站；经批准的纯本地安全回应可为 FALLBACK/BLOCKED，禁作为可播 ASK。 |
| HTTP/TLS/业务不可达、设备自身授权失效 | 上游连接失败和设备凭证的有效性不同。 | assignment 失败按显示硬截止清理。设备 401 停录、停播、清凭证及所有私有数据；纯能力关闭无需移除有效图文/下一页。 |

ASK 设备入口只接受两条获准短题，校验服务端固定版本、当前访问的到页事件、`revision`、设备与许可两代次。H10-B 候选复用 Agent 输入/输出筛查与当前书证的安全谓词；设备模型上下文仅本次获准短题、当前页及经验证的已读书证，不携带 Web 或设备历史对话。服务端保存来源、到页、Agent 版和双代次。已接受的设备 ASK 可作为标记来源的阅读事实给 Web 家长展示；明确排除出站历史资格和「儿童说过」归因，不能只依赖当前表中的 consent 标签实现隔离。若后来批准共享历史，另审真实说话者证明、同访页、同许可代次且严格晚于授权起点及适龄过滤。设备不接收 Web `agentReceipt`、历史或费用详情。

浏览器既有的主动 PUT 保留原业务规则。许可异常联络管理员，修复/迁移必须核证原授权并单独人工批准、留审计，设备不造代次、不延长记录。设备操作中既无合规许可也无审批允许的本地应答时，返回 403 或依赖错误，不生成假成功。成功 201 `GENERATED` 只用于通过校验的真实回答；批准的本地安全回退为 `FALLBACK` 或 `BLOCKED`，技术中断、未知结果和未确认费用按各自错误处理。仅合法 `GENERATED` 设备 ASK 候选可作后续 TTS 来源。


### 按 H08 DTO 校验

候选边界按 #99 HEAD `26a450b` 的 [`device_api.h`](https://github.com/MumLauds/202610-zhiya/blob/26a450b18f295cc8a51b2a5e5f2fb1c494d3351d/hardware/firmware/components/device_api/include/device_api.h)、[`dto.c`](https://github.com/MumLauds/202610-zhiya/blob/26a450b18f295cc8a51b2a5e5f2fb1c494d3351d/hardware/firmware/components/device_api/dto.c)、[`transport.c`](https://github.com/MumLauds/202610-zhiya/blob/26a450b18f295cc8a51b2a5e5f2fb1c494d3351d/hardware/firmware/components/device_api/transport.c)、[`http.c`](https://github.com/MumLauds/202610-zhiya/blob/26a450b18f295cc8a51b2a5e5f2fb1c494d3351d/hardware/firmware/components/device_api/http.c) 对齐。H08 已合并进 main；其诊断 DTO 提供容量依据，但现行 `device_authorize_formal()` 固定 false、无 `Authorization` 头、无 assignment 解码；H11 仍需实现两阶段凭证并验收 assignment。

| 范围 | 候选限制和失败动作 |
| --- | --- |
| 字段与编码 | 页文 `page.text` 最多 768 B。二阶段 `outputText` 和转写 `text` 同样建议最多 768 B。先校验合法 UTF-8、解码 JSON 转义，再按 UTF-8 字节计数，不含 C 终止符。拒绝 U+0000、非法 UTF-8、无效代理字符、重复键和不符合 53 位范围的 ID。`requestId` 最多 80 B，错误 `message` 最多 192 B，错误 `code` 最多 64 B。 |
| 媒体引用 | `imageRef` 和 URL 中的 `resource_key` 是 1–256 B 的 `[A-Za-z0-9_-]`；空缺使用 JSON `null`。拒绝斜杠、百分号、路径或绝对 URL，禁用重定向。仅 TTS 的 `audioUrl` 返回同服务 `/api/v1/devices/me/media/{resource_key}` 相对路径。组合 URL ≤500 B，路径及查询 ≤383 B。 |
| JSON 报文 | 设备 JSON POST 请求 ≤2,048 B，JSON 响应（成功或错误）≤32,768 B，含结构、转义与空白。每侧校验深度 ≤12、词法节点 ≤2,048、每容器 ≤128 项。请求超限 413 `REQUEST_TOO_LARGE`。ASR multipart 和媒体二进制走独立限额。 |
| 超限降级 | 签发或设备翻页前发现目标页超限，候选 422 `DEVICE_CONTENT_UNSUPPORTED`，不创建授权或事件。Web 前进后若当前页超限，assignment 返回同一 422，设备隐藏私有页并提示家长用 Web 继续；收到下一可用快照后恢复。设备整包拒绝非法响应，无静默截断，不刷新可见截止。已调用的二阶段操作若结果无法投影，记录失败和已用额度；只有 ASK 已批准的本地安全回退可作为合法结果，不再次付费。 |

### 轮询、同步与撤销发现（待批）

- 设备 claim 成功、前台进入、重连及本机写入完成或报告冲突/结果未知后立即拉取 assignment。阅读前台从上次请求发起算每 3 秒轮询，单次总截止 3 秒（含 H08 读重试），同一时刻只发一个 assignment GET。后台隐藏私有内容，回前台先读。assignment 同时验证业务可达性和授权。Wi-Fi、健康接口和媒体成功都不延长可见时间。
- 家长共读页也候选每 3 秒通过现有 API-013 读回，在前台恢复、写入或冲突后立即拉取。双方共用同一会话 revision。同 revision 只确认同一页，旧 revision、旧代次或取消后的响应不得覆盖页面或续期。设备写回执只确认提交，图文由最新 assignment 渲染；家长翻页后设备由轮询跟进。仅保留一个待确认设备事件，重连先核对 `lastDeviceEvent`，无离线补写。
- 服务端撤销提交后立即拒绝后续授权检查。健康链路、前台调度下，候选从撤销提交起 7 秒内发现并隐藏（3 秒轮询 + 3 秒请求 + 1 秒 UI）。设备硬截止取最近一次验收通过的 assignment **发起时刻** + 8 秒的单调计时与 token 到期中较早者。已知断网、TLS/时钟失败、轮询超时、503、422 或坏包立即隐藏私有图文，停止录音、播放与写操作。即便 Wi-Fi 在线或媒体请求占用队列，独立计时也会关闭显示。抢占或收尾媒体/上传给轮询让出通道，无法及时轮询即隐藏。迟到、取消和排队结果不能延长截止。触发隐藏后，以进入恢复状态后新发起且校验通过的 assignment 恢复显示。
- 暂时不可达时丢弃私有缓存，RAM 只保留未到期 token 和一个不含正文的原请求结构（`clientEventId`、规范原请求体、`expectedRevision`、`pairing_generation`），以 3/6/12 秒封顶退避；业务恢复前先通过 TLS 校验，读取新 assignment。401 或本地到期清除 token、旧请求结构与缓存，要求重新配对。assignment 的 403/404 隐藏内容并提示家长处理，单个媒体的 404 可用当前页缺图占位。家长界面仅确认服务端已撤销。

### 浏览器配对恢复（待批）

查询和撤销使用当前登录家长的账号所有权；设备授权另固定到原签发 Web 会话。原签发会话注销、过期或失效时，旧代次仍可查询但无法重新激活。新 Cookie 不改变旧凭证的上游关系。`expiresAt` 在等待时为码期限，在有效时为设备凭证期限，终态保留最近一次有效期限。自然到期用 EXPIRED，家长主动撤销及其他上游状态失效用 REVOKED。候选保留终态元数据和重放判定 24 小时。仅已过保留期的终态或从未签发时返回 `pairing:null`。查询在验证会话归属后仍可报告终态，即使阅读内容已因版本撤回而不可见；已删除或非本人的会话统一 404。

- 签发 201 可一次性显示码，只放当前网页内存。响应丢失或页面刷新先查本人阅读会话。PENDING 且家长已输入码时等待兑换；码丢失时按返回的 `pairingId` 撤销，由家长再次确认签发。同签发键同内容只返回 409 `PAIRING_ALREADY_ISSUED`，异内容返回 409 `IDEMPOTENCY_CONFLICT`。查询到 null 只说明当前快照尚无记录。用户可手动重新确认签发，事务保证最多一代占槽；发生冲突先查已有代次，浏览器无自动重签。
- claim 201 丢失后，再次兑换原码只返回 404。Web 可能已查到 ACTIVE；设备没有 token 时由家长撤销该代次再重配。查询、重登、回执和错误的 DTO 不包含码、证明、摘要或 token。
- 撤销按明确 `pairingId` 操作，验证当前家长 Cookie、CSRF 和所有权。第四轮候选不要求近期认证（待批）；严格备选保留 5 分钟重认证并返回 `REAUTH_REQUIRED`。若撤销响应丢失，查同一代次是否已终止，必要时对原 ID 重试。发现另一代次时不得自动撤销它。保留期限内本人同代次重复撤销仍为 204；跨家庭或不存在返回 404。撤销后即使重登、恢复配置或重新开启功能，该代次也不得复活。

### 付费执行、同键恢复及额度（待批）

适用于 ASK、ASR、TTS。按授权代次、操作和原键建立持久收据，绑定规范请求摘要、会话、版本及本次到页。ASR 请求摘要覆盖来源和音频内容摘要，原始录音不落盘，摘要和键不入日志。授权及来源校验、额度预占和创建 `RESERVED` 同一事务。工作进程以不可复用的执行标识推进状态。

| 持久状态 | 允许的转换与恢复 |
| --- | --- |
| `RESERVED` | 未获外部请求发送权。发送前复核授权和额度，先提交 `DISPATCHED` 和扣额，再调用供应商。占位超时且确认未获得发送权时置 `FAILED`、释放预占，无自动接管执行。 |
| `DISPATCHED` | 可能已送达并计费。持有效执行标识的原工作进程提交 `SUCCEEDED` 或已确证的 `FAILED`。超时、崩溃或无法证明未送达时置 `UNKNOWN`，进程重启不会回滚额度。 |
| `SUCCEEDED` / `FAILED` | 成功 ASK 保存业务事件和修订，与收据同事务；回读复核本次到页，允许该 ASK 自身产生的修订增长。ASR 转写仅短时 RAM（候选最多 60 秒），TTS 音频在 RAM 中，受媒体 TTL 和授权约束。进程重启或缓存过期仍可查询成功状态，结果为 null。失败只保留脱敏错误；已取得发送权的调用保守计费。 |
| `UNKNOWN` | 返回不可重试的 504 `REQUEST_OUTCOME_UNKNOWN`。保留额度，禁止旧工作进程覆盖终态、同键重发及自动改键。只可用可信供应商回执与批准的人工流程核对结算，无再次派发。 |

结果不明时先读 assignment 判定权限及当前页，再以原键走只读收据。`RESERVED` 或 `DISPATCHED` 返回 409 `REQUEST_IN_PROGRESS` 和 `Retry-After`，候选在 10 秒内最多查三次，仍不明则保留原键等待人工确认；无收据 404 仍不能证明未送达。重复 POST 只返回同键同摘要的状态或原结果，异摘要返回 409 `IDEMPOTENCY_CONFLICT`；临时成功结果不可取时，POST 返回 409 `PAID_RESULT_UNAVAILABLE`，GET 继续报告成功及 null。旧页、失效凭证及其他代次不得读取收据。收据与额度记录保留到结算结束并超过重放窗口（候选至少会话结束后 24 小时）。

额度计入设备 adapter 发起的付费调用。预算候选为单会话跨代次累计 12 次供应商调用，单项 ASR 4、ASK 4、TTS 6；家庭滚动一小时 40 次。单会话同时只允许一个付费执行；家庭每分钟最多准入 4 个新键，同一会话/操作/到页/来源的新键至少间隔 10 秒。来源由服务端归并，ASR 按本次到页、ASK 按本次到页与获准短题、TTS 按批准页面或事件及服务端语音配置；原始音频摘要只参与同键请求校验。有未结算 `UNKNOWN` 的同一来源不能换键重试。换凭证、重连、重启或设备并行不会重置预算。每次取得外部调用发送权即占额度，包括可能已送达的未知调用，关闭 SDK 自动重试。缓存命中与只读查询不扣供应商额度，仍设请求频率上限。会话硬预算返回 429 `PAID_BUDGET_EXHAUSTED`（`retryable:false`）；短时限流返回 429 `RATE_LIMITED` 和 `Retry-After`；同来源未知阻断返回 409 `PAID_SOURCE_UNRESOLVED`（`retryable:false`）。共享 Agent 的全局/家长/会话额度耗尽也映射 429 `PAID_BUDGET_EXHAUSTED`；共享并发忙映射短时 429，原键仍在执行则用 409 `REQUEST_IN_PROGRESS`。设备不取得限额详情。可识别的纯读依赖故障用 503 `DEPENDENCY_UNAVAILABLE`（`retryable:true`，可带 `Retry-After`），不延长私有显示。


#### 已有账本与设备收据的边界（第三轮待批）

| 权威记录 | 主线行为 | H10-B 复用/新增边界 |
| --- | --- | --- |
| `request_executions` / `interaction_events` | 以 scope/会话/原键唯一性及摘要隔离业务重放，持久执行标识防晚提交。ASK 可在成功时同事务写事件/修订/回执；Web ANSWER 已先合法提交，过期 RUNNING 可读回原结果。 | 设备共用会话业务幂等，服务端分命名空间映射原事件键，防 Web 或其他设备撞键跨读。验证原会话/版/访页/revision、双代次、执行标识及 digest 后，事件与设备业务终态同事务。保留已合法提交的家长历史。 |
| `yaya_agent_calls` | 当前计费权威，按预留当天 UTC，实际 usage 可结算为微元；未知保持预留。默认 10,000,000 微元/日、家长 40、会话 20、并发 6，配置可变。过期 lease 释放并发槽，不能证明未发送。旧单位账本当日防出站。 | 设备 ASK 与 Web 共用限额及同会话竞争，仍只有一条真实费用记录；稳定服务端 `call_id` 一对一关联设备执行。ASR/TTS 各自核对供应商结算，Agent 账本不覆盖。第二轮设备预算是额外的访问限额，不重复计入真实费用。 |
| 候选设备持久收据 | 目前无设备派发权、持久语音重放或跨代次设备额度。 | 记录 `配对代次 + 操作 + 原键`、规范摘要、原会话/版/页/访页/revision、适用的授权代次、唯一执行标识及稳定 call_id。只读查询不增加额度或派发，原键异体 409，不跨主体回读。ASR 原文留 RAM，收据存状态与最小引用。 |

```mermaid
sequenceDiagram
    participant D as 设备
    participant S as 会话与设备授权
    participant L as Agent 账本
    participant P as 供应商
    D->>S: 已获准设备动作与原键
    S->>S: 读取权威会话/访页/双代次，构建最小上下文
    S->>S: 事务一，设备 RESERVED 与原键占位
    S->>L: 事务二，复核双代次并预留 Agent 费用
    Note over S,L: 候选同事务持久关联 call_id 与 DISPATCHED
    S->>S: 实际派发前再次复核权限和当前访页
    S->>P: 仅原 worker 发一次，网络边界不可逆
    P-->>S: 结果和 usage 或未知
    S->>L: 按原 call_id 和 UTC 预留日结算
    S->>S: 复核双代次及执行标识，事务提交事件与收据
    D->>S: assignment、原键收据或受控媒体读回
    S-->>D: 再校验授权/来源，仅交付允许的投影
```

- **发送权**。建议在同一 SQLite 写事务内用可传连接的账本预留入口建立唯一 call_id、确认仍是原 worker、校验读写/双代次、扣设备额度并标记 DISPATCHED，提交后才有发送权。主线 `reserve_or_reason` 和 `settle` 各自打开连接，需 H10 审批最小改造。若拆成两事务，先持久确定唯一 call_id，再保留额度，持有原执行标识的 worker 仅在持久对账已完成后才可授予发送权。任一步落地不明则阻断派发，按同一 call_id 修复索引/结算，禁止新建调用。无法建立此不变量则维持 H10-B 关闭。
- **崩溃和保留**。可证明还在 RESERVED 且未获发送权才释放设备预占；如果 Agent 已预留且能证明未发送，可按获批政策结 0，保持主线次数计数约定。DISPATCHED 崩溃/回执丢失则 UNKNOWN，未知仍保留额度和原账本估计；过期 lease 或 UTC 换日都不授予新派发权。结算失败只以原 call_id 核对并重试可证明的结算步骤，禁止再次访问供应商。业务写入失败可按原标识尝试短事务，确定未提交则记录失败和已产生费用，不确定则 UNKNOWN。保留无正文的去重记录超过两侧重放和结算窗口；Agent 金额记录被清理后也不能归零重派。金额和业务写回横跨事务，外部不可逆，无第三方绝对一次保证。
- **撤销窗口**。上下文之后、预留之前撤销应拒绝，零新 Agent 预留和上游。预留后至真正发送前撤销，尽力拦截，已留预留按已证未发送处理。发送后只尝试取消并据实结算；设备/许可代次、访页、会话或 revision 失效时丢弃尚未合法提交的设备结果。合法提交保留在 Web 历史，设备的后续回执和音频首字节前仍复核。已出站或已在途的字节无法回收。轮询/页面硬截止不能取代服务端复核。
- **设备失去原键**。重启/清 RAM 后请求中止，设备不生成替代键续跑。家长查看同一 Web 会话的已提交事件，无法证明结果时联系获准的后端支持按脱敏收据核对。不自动续跑、不重发音频或发言，人工确认也不能重用旧授权。


### 语音和硬件边界（第三轮待批）

- H07 #93 的 PCM16/16 kHz/单声道采集范围为 0.5–15 秒，峰值 240000 样本 / 480000 B PCM。标准 44 B WAV 头下最大 480044 B；multipart 头、边界和字段另计。H10-B/H13 候选仍收紧到 0.5–10 秒，最多 320000 B PCM / 320044 B WAV（同时受 384 KiB 文件防护上限），multipart 总体另设 400 KiB 候选上限并流式核验。H08 的 2 KiB 是 JSON POST，不可套用到音频。缺安全分块读取、H07/H08 实板协同和治理批准时保持关闭。
- 继续使用 `file/readingSessionId/pageNumber/revision` 与原语音幂等头。录音需主动开始、可见、可取消并有家长监督。低可信或非获准短题的转写只做本地提示，不能自动上送 ASK；高可信也需确认且满足全部 Agent 授权。语音供应商留存、计费、数据传输及合成成人语音验收须各自审批。
- **Web** API-024 图片可能 PNG/JPEG/WebP，`delivery_image` 可能返回 WebP 或原图；这是 Web 语义，**不得**复用到设备。设备 A 必须从已核验固定快照另行转换为 RGB Baseline JPEG（候选 ≤400×300、≤256 KiB），错误目标 404、撤销 401，绝不降级返回 PNG/WebP/原图。H12 核类型、尺寸、字节、解码/字体并评审受控 JPEG 变体。TTS 禁止任意 text、音色注入、preload 和 Web 的 readReply，绑定当页来源或同次访页合法 ASK，引用、缓存和回执同时约束设备及适用出站代次。图、音、转写、token 只放受控 RAM，禁止持久化和普通日志。
- H08 单网络 owner 上行音频或长媒体挤占轮询时，优先收尾或取消；无法获得新 assignment 就按 8 秒候选单调截止隐藏并停录/停播。取消已发请求仍可能产生计费 UNKNOWN。H11/H13 需要验证独立定时器、并发内存、迟到回调隔离与 UTF-8 整包，公开 DEMO 继续独立，不把演示当在线成功。


### 首版上一页及失败恢复（待批）

- 401 `AUTH_REQUIRED` 用于设备凭证无效/过期/撤销/epoch 不匹配；403 `FORBIDDEN` 用于已识别但动作超范围；Web CSRF 用 `CSRF_INVALID`；签发近期认证不足用 `REAUTH_REQUIRED`（严格撤销备选同）；B 能力关闭用 `CAPABILITY_UNAVAILABLE`。有效授权查询他人或不可见业务资源用不泄漏存在性的 404 `RESOURCE_NOT_FOUND`。设备路径中 Web Cookie 不建立设备身份，混用 Cookie 和 Bearer 拒绝；设备 Bearer 不能进入原 Web 路由。
- 409 `SESSION_CONFLICT` 先读 assignment 并按权威页和修订重绘；需要新操作时使用新键，由用户明确触发。409 `REQUEST_IN_PROGRESS` 可按 `Retry-After` 有界查询原请求或取回原键已完成的收据；409 `IDEMPOTENCY_CONFLICT` 拒绝同键异内容；配对用 `PAIRING_ALREADY_ISSUED`、`PAIRING_CONFLICT` 均待决；冲突响应不暴露占槽家庭。限流 429 `RATE_LIMITED`，必须附 `Retry-After`。413 `REQUEST_TOO_LARGE`、415 `UNSUPPORTED_MEDIA_TYPE`、422 `VALIDATION_ERROR`/`DEVICE_CONTENT_UNSUPPORTED` 按上表区分，不静默截断。
- 504 `REQUEST_OUTCOME_UNKNOWN` 或断线先看 assignment 的本代次回执和权威进度。已确认提交时使用返回的修订；缺少收据只能视为未确认。没有经审批的无扣费恢复语义时，保持未确认并交由家长处理；禁止换键自动补发和语音/Agent 自动重试。API-022/023 当前进程内并发保护/TTS 缓存与 H10 候选持久计费幂等有不同覆盖范围。
- 503 `DEPENDENCY_UNAVAILABLE` 的只读短退避可沿用现有语义。写入仅当能够证明未进入副作用，且明确获准，才可引导重试。原键回放也须满足实时授权；跨主体以原键查回执不得泄露另一个主体的响应。通用错误码与新增候选码按正式审批的路径登记；代理生成的 HTML/连接错误不是契约错误。
- **设备翻页首次 201，同键成功重放 200**；重放不新增事件。原键异内容 409，明确失败的同键结果稳定。旧回执不可重绘当前页，重启丢键只读权威状态，不自动补写。B 专属 `PAID_RESULT_UNAVAILABLE`、`PAID_SOURCE_UNRESOLVED`、`PAID_BUDGET_EXHAUSTED` 保留，A 不得伪装已实现。
- 首版在线设备禁用「上一页」及对应手势，不开放私有历史页预览；「返回/退出」仅退出本地阅读。设备只可按服务端 `defaultNextPageNumber` 写入 `PAGE_CHANGED`，该字段为 null 时禁用下一页。后继以已审核页面链接为准，允许页号不连续且不能指向当前页。请求历史页或任意跳页而目标不等于合法后继时返回 409 `SESSION_CONFLICT`，业务事件、修订及页码不变。公开 DEMO 可独立验收本地前后翻页。在线上一页、STARTED、结束、分支、反馈、任意问答及跨会话访问另行评审。
- [安全模型](../../hardware/docs/security.md)、[合同样本与验收矩阵](../../hardware/tests/contract/device-draft/acceptance.md)、[H10 交接](../../hardware/docs/h09-h10-handoff.md)补充安全控制和后续验收。
