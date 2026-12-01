# H09 评审清单与 H10 交接

> **DRAFT / 待团队评审 / 未实现** · 2026-12-01 · 审查基线 main `cf9c405e51bd703e9766bd63a80692eb2f18aa4a` · PR #100 HEAD `7def841c27dfd937943d581b2e2dffa540b8f31b` · H08 PR #99 已合并（final head `26a450b18f295cc8a51b2a5e5f2fb1c494d3351d`）
>
> DCL-025 / D-HW-03。H00 已合并。H09 v4.1 收尾继续等待人工评审，H10 为 `BLOCKED_BY_BACKEND`，等待批准版本及后端负责人接手。草案见 [接口](../../docs/design/hardware-api-contract-draft.md)、[安全](security.md)与[验收矩阵](../tests/contract/device-draft/acceptance.md)。
>
> 本轮只修改六个许可文件，未实现 H10-A/H10-B、未调用真实供应商、未改后端/前端/固件/schema/正式 API v0.4/CI/生产配置。H09-01～13 全部仍为待批；PR #100 仍为 Draft，未合并。

## 本轮审查基线

| 对象 | SHA / 状态 |
| --- | --- |
| main | `cf9c405e51bd703e9766bd63a80692eb2f18aa4a`；任务书给定 `267e200`，其后合并 H07 #93（`92c6f4c`）与 H08 #99；复查 fetch 时 remote main 已前进到 `cac17e3`（#123 管理台，涉及管理台前后端、admin 路由、`storybooks.py` 管理端查询与 `schema.sql` 增量）；已核对 `auth.py` 仅新增 no-store helper、`storybooks.py` 仅改管理端，未触设备认证/会话/设备表，本轮仍以审查基线 `cf9c405` 为准 |
| H09 PR #100 | `7def841c27dfd937943d581b2e2dffa540b8f31b`；open / Draft / 未合并；v4.1 从该 HEAD 继续 |
| H08 PR #99 | `26a450b18f295cc8a51b2a5e5f2fb1c494d3351d`；**已合并**（merge `cf9c405`）；任务书基线 `e6312b8`，`device_api` 组件与最终 head 无差异 |
| H09 分支 | `docs/hw-device-contract` |
| H10-A 预定分支 | `feat/hw-device-backend`（本轮不创建） |

第三轮协议核对基线 `cd9640aa6b62d7ac46c4649059f62b6db2bcd854`、PR #100 第三轮起点 `c088338` 作为历史保留。v4.1 实际读取 main `cf9c405` 的 `auth.py`、`reading_sessions.py`、`storybooks.py`、`schema.sql`、`cleanup.py`、`media.py` 与 H08 `26a450b` 的 `transport.c`、`device_api.h`、`http.c`、`dto.c`；任务书给定 main `267e200`、H08 `e6312b8`，重新 `fetch` 后均已前进：`267e200`→`cf9c405` 对上述 H09 相关后端源码 diff 为空，`e6312b8`→`26a450b` 对 `hardware/firmware/components/device_api` diff 为空。`cf9c405`→`cac17e3` 为管理台前后端、admin 路由、`storybooks.py` 管理端查询与 `schema.sql` 的增量；`auth.py` 只新增 no-store helper、`storybooks.py` 只改管理端，不触设备认证/会话/设备表；本轮不把该管理台变更纳入设备协议批准范围。H09 分支仍以 `48844b2` 为基点，不以分支旧副本代替主线事实。

## v4.1 R01–R13 收尾状态

| 编号 | 处理结论 | 仍待人工决策 |
| --- | --- | --- |
| R01 P0 | 设备使用独立 `DevicePrincipal`，不扩展 Web 角色；共享业务谓词提取，窄投影 | 是否接受 A1/A3 的共享谓词重构范围 |
| R02 P0 | `device_event_receipts` 按 `(pairing_id, clientEventId)`；内部事件键随机且查 Web 键碰撞；Web/设备收据隔离 | 内部键隔离方案与 `device_event_origins` 表形态 |
| R03 P0 | `auth_sessions.authenticated_at` 非空且 `0 <= now - authenticated_at <= 300000` ms；NULL/未来/300001 均拒；撤销近期认证待签 | 签发/撤销策略、迁移与旧库重登体验 |
| R04 P0 | 扩展现有 `delete_session_rows`；保留 `event_evidence`、`story_versions` 来源清理与 `request_executions` 三条件；设备表前置 | 删除顺序、24 小时保留与审计最小字段 |
| R05 P0 | 五条状态迁移；终态不可逆；权威变化持久撤销/epoch 双轨；零请求、重启、密钥轮换、备份恢复停用/轮换/终止/强制重配 | 具体 epoch 表、持久 hook 与停用流程 |
| R06 P1 | 设备翻页首次 201、同键 200；新代次同字符串键独立 201，旧代次收据 404；先 assignment 再有界恢复 | 有界重放次数、退避与用户提示 |
| R07 P1 | 当前访页独立句柄；固定 RGB Baseline JPEG；400×300、256 KiB 候选；MIME 静态校验不等于实板 JPEG 验收 | 句柄方案、JPEG 上限、H12 实板结论 |
| R08 P1 | H08 未绑定 claim 与绑定 Bearer 两阶段；固定域/禁明文/禁重定向 | `device_assignment_t` 设计与 H11 排期 |
| R09 P1 | 移动扫码、桌面公开串粘贴；`ZYPAIR/1` 版本校验；首次解析允许无 PENDING；`shortCode` 仅短纹 `hhhh-hhhh`；公开串可粘贴，原始秘密/proof/Bearer/一次性码禁入剪贴板、URL、日志 | 桌面入口交互、短纹算法与错误提示 |
| R10 P1 | 错误码/认证/重放/负例/缓存与正文、安全、验收同步；429/409 必带 Retry-After，GET 503 可选 | 是否接受新增 403/415/409 码与无缓存要求 |
| R11 P1（B 阻塞） | 设备 ASK 隔离模型历史/儿童归因/报告/TTS 来源；`consent_generation` 不足 | B 的出站许可、来源表与语音独立批准 |
| R12 P1 | Web 3 秒被动读、不自动引导/付费/重复 STARTED；断线 RAM 单个无正文待确认结构 | 前端轮询实际接入与回归范围 |
| R13 P2 | 15 分钟/120 秒/3/3/7/8 秒候选；到期提示、重配、可控时钟/慢网测试 | 课堂演示参数、时钟与弱网验收 |

**未决产品取舍（不得由本轮执行者代签）**：签发是否强制 5 分钟近期认证与紧急撤销是否免认证；桌面/移动配对入口与短纹强度；JPEG 400×300/256 KiB 是否足够；Bearer 完整复制风险是否接受；限流阈值与审计留存；关闭后失效采用“单代次终态 + 全局 epoch”双轨的具体表与持久 hook。替代方案：严格撤销需重认证但延迟更高；永久绑定/设备证书成本高；延长轮询扩大隐私窗口；多设备或上一页需另立状态语义。

## 需要团队逐项签字

评审人可在 PR 对应条目留言。汇总到正式决策记录时，记录条目 ID、选择、批准人、批准日期、PR/评论链接和批准版本；变更日志或 H00 决策记录由团队指定位置更新。批准前下表均为待决。

| 决策 | 推荐与理由 | 替代方案及风险 | 影响 | 决策人 | 状态和审批证据位置 |
| --- | --- | --- | --- | --- | --- |
| H09-01 D-HW-03 绑定深度 | A 会话级，先交付限权读取与事件 | B 持久设备/任务，增加身份、换家庭和清理成本 | HW-01/05、API-011/013 | 后端、组长、硬件 | 待决；评审 PR H09-01 与 D-HW-03 |
| H09-02 设备信任、码方向与确认 | 设备先显示短纹/承诺，家长确认后输入 Web 一次性码，降低单码冒领 | 设备先注册持有证明/制造证书，需密钥分发成本；裸短码不满足候选防冒领 | 签发/claim、HW-01 | 安全评审人、后端、家长前端、硬件 | 待决；评审 PR H09-02 |
| H09-03 动作范围 | 固定已开始会话和版，仅 assignment、当前图片、合法后继页；问答/ASR/TTS 分门审批 | 只读降低初期风险，HW-05 不全；设备建会话或随意选书扩大权益，在线禁用上一页和私有预览，回看需另立语义 | API-008/009/011/013/015–019/022–024、HW-01～05 | 后端、前端、Agent、语音、硬件 | 待决；评审 PR H09-03 逐动作表 |
| H09-04 模式/授权/结束与续期 | 亲子共读首发，已有 Web 会话、固定版本和当前状态为上游，家长结束及重配 | 接 CHILD_SOLO 必须设计独立家长授权来源、grant 绑定与短时交集；设备主动结束或换书会影响报告、撤销和事件 | API-011/019–021、FR-14/16 | 后端、安全、组长 | 待决；评审 PR H09-04 |
| H09-05 token、期限与撤销 | 不透明摘要，120 秒/8 位码、15 分钟设备凭证、RAM，单次消耗、分桶限流与实时撤销；可重新授权；刷新/重登用不含秘密的状态查询 | 签名后依然需实时吊销查询；持久或持有证明方案需密钥管理，bearer 复制风险须显式接受 | 签发、claim、撤销，NFR-04/05 | 安全、后端、硬件 | 待决；评审 PR H09-05 及参数定稿 |
| H09-06 并发与恢复 | 单设备槽、Web 可以竞争；共用 revision，双方候选 3 秒刷新；付费任务持久化发送权、只读同键收据及 UNKNOWN，原键禁止再次派发 | 多设备增加冲突与主体隔离；设单写者需变更家长体验。外部调用已提交或字节已传输有不可逆边界 | API-013/015/016/019/022/023、HW-05 | 后端、数据库、家长前端 | 待决；评审 PR H09-06 与竞态验收 |
| H09-07 媒体、缓存、隐私 | 当前页授权，短时音频及私有 RAM，硬截止 8 秒，Wi-Fi 在线但业务失败也隐藏；审计候选 30 天且仅授权维护人员可访问 | 严格私有离线缓存须补加密、上限和设备清理机制；无法承诺远程立即擦除 | API-024、FR-08/14、NFR-05、HW-02～04 | 媒体、语音、安全、硬件 | 待决；评审 PR H09-07 与脱敏记录 |
| H09-08 迁移与客户端兼容 | 独立设备 adapter 和增量表，Web 沿旧 Cookie/CSRF/角色。正式 API 路径、编号和版本由后端批注；先桌面家长入口并评估移动入口 | 扩展现有路由输入会增加角色分支误放行和旧客户端风险，页面及回退工作量另估 | v0.4、数据库、桌面/移动端 | 后端、数据库、前端、组长 | 待决；评审 PR H09-08 与批准版契约 |
| H09-09 H08/H11–H13 输入和验收 | H08 提供可信 TLS、时间、取消及 #99 DTO 边界；H11 轮询、冲突和隐藏时限；H12 媒体；H13 崩溃与累计额度验收 | 维持独立 H06/H07 Demo；未获批语音只做本地演示 | HW-01～05、H08–H14 | 硬件负责人黄锦培、后端、组长、媒体/语音 | 待决；评审 PR H09-09 及各阶段验收链接 |
| H09-10 设备保密与费用参数 | 审批 3 秒轮询、7 秒撤销发现目标、8 秒显示硬截止、768 B 正文与 256 B 媒体键；审批会话/家庭累计量、不同键和同来源限制 | 加长可见间隔可降低轮询开销，会延长不可达时的私有内容可见时间；临时结果随进程重启丢失 | H08/H11/H13、HW-02/05 | 后端、安全、硬件、语音/Agent | 待决；评审 PR H09-10 及测试协议 |
| H09-11 Agent 同意/代次/降级 | 首发图文阅读独立。ASK 限固定 2.0、部署资格、对应档案当前许可与书证；最小能力位；隔离设备 ASK 历史，旧版保持固定 | 将阅读和 Agent 状态联动会中断图文；共享历史须另审批说话者和来源。Web 授权状态仅家长可读 | `profiles.manage_yaya_consent`、`check_consent`、`reading_context`、API-015–017、A01–A08 | 后端、Agent、安全、家长端 | 待人工批准，PR H09-11 |
| H09-12 设备派发及 Agent 账本 | 原键/固定 call_id，优先同事务关联预留与发送权；共享 Web 费用，独立设备滥用额度；UNKNOWN 无重派 | 分事务需持久对账；不能证明不变量时保持关闭。保留期、回滚和供应商实际次数逐项验证 | `request_executions`、`reserve_or_reason`、`settle`、V01–V03、A09–A13 | 后端、数据库、Agent、组长 | 待人工批准，PR H09-12 |
| H09-13 独立语音治理 | ASR/TTS 分批审批，仅当页短录音/合规来源。许可、供应商留存、音频上限和媒体回收分别验证 | 保持纯图文；任何扩大自然对话或永久缓存需另立授权与安全验收 | API-022–024、`voice_access`、H07/H08/H12/H13、A14–A16 | 语音、媒体、安全、家长端、硬件 | 待人工批准，PR H09-13 |

## H09-01～13 v4.1 待批状态

下表只记录第四轮与 v4.1 收尾补充，不改变原编号、不填写批准人/日期、不把建议当批准。每项最终需组长/指定评审人记录选择、批准日期、PR 评论链接和批准 SHA。

| H09 | 第四轮/v4.1 补充 | 状态 |
| --- | --- | --- |
| 01 | A 会话级绑定；`DevicePrincipal` 独立；单会话单有效槽；不建永久设备资产 | 待批（A 必须） |
| 02 | 32 字节承诺/证明、8 位码、短纹固定算法 `hhhh-hhhh`、二维码只含公开信息；不支持裸短码 | 待批（A 必须） |
| 03 | 仅 assignment、当前图、合法后继；禁 Web 书架/预览/上一页/建结束会话/分支/问答 | 待批（A 必须；扩展另批） |
| 04 | `PARENT_CHILD`、`grant_id NULL`；家长开始/结束；重配不改会话；`CHILD_SOLO` 另批 | 待批（A 必须；CHILD_SOLO 另批） |
| 05 | 8 位/120 秒、15 分钟不透明 Bearer、RAM、实时撤销；签发 `0 <= now-authenticated_at <= 300000` ms，撤销是否免近期认证待签 | 待批（参数待签） |
| 06 | 共用 revision、事务内双端竞争、代次收据、首次 201/重放 200；新代次同字符串键独立 201；有界恢复 | 待批（A 必须；付费派发留 B） |
| 07 | 当前访页独立媒体、RAM 清理、禁私有离线缓存、30 天审计候选；JPEG 400×300/256 KiB 与 MIME 静态校验待 H12 实测 | 待批（A 必须；音频留 B） |
| 08 | 独立 adapter、增量迁移、扩展现有 `delete_session_rows` 并保留既有清理条件、家长最小入口、默认关闭、兼容回滚 | 待批（A 必须） |
| 09 | H08 两阶段 TLS/取消，H11 同步/硬截止，H12 JPEG 实板，H13 后置 | 待批（A/H11/H12 门槛） |
| 10 | 3 秒轮询/3 秒请求/7 秒发现/8 秒硬截止；正文 768 B、引用 256 B | 待批（A 必须；付费参数留 B） |
| 11 | 图文不依赖 Agent 同意；A 能力全关、`capabilityRevision=0`；B 出站另批 | 待批（A 确认隔离） |
| 12 | 共享 Agent 金额账本 + 独立持久派发收据，UNKNOWN 禁重派 | 待 B 批准 |
| 13 | 独立 ASR/TTS 许可、语音隐私/限额、来源与生命周期 | 待 B 批准 |

**结论**：本轮没有新增任何批准。H09-01～13 的“推荐”仍只是候选；A 的七个端点、JPEG、3/3/7/8、近期认证和撤销策略均需组长/安全负责人签字后才能进入 H10-A。

## H10 后端工作包

### H10-A A1–A7（待协议批准后实施，本轮不写业务代码）

| 顺序 | 工作包 | 预计复用/改动 | 验收入口 |
| --- | --- | --- | --- |
| A1 | 迁移及独立设备鉴权 | `backend/app/main.py`、`api/v1/auth.py`、`db/connection.py`、`database/schema.sql`；新增设备迁移、`DevicePrincipal`、`authenticated_at` | P09/P10/I04/I05、A18/A19 |
| A2 | 签发/领取/查询/撤销 | 新设备路由、配对服务；短码 HMAC、原子槽、近期认证和限流 | P01–P12、S04/S05 |
| A3 | Assignment 窄投影 | `api/v1/reading_sessions.py`、`api/v1/storybooks.py`；共享业务可见性谓词 | P09、S02/S03、C05 |
| A4 | 翻页事务/幂等 | `save_reading_event` 底层翻页规则、独立设备收据与来源；保持 Web API 兼容 | C02/C07/C08/C09 |
| A5 | 受控媒体 | `services/story_media.py`、`api/v1/voice.py`（只参考图像流程）；独立 JPEG 适配 | M02–M05 |
| A6 | 家长最小入口 | `frontend/src/pages/ReaderPage.vue`、`frontend/src/stores/useZhiya.js`、`frontend/mobile/components/ReaderView.vue`、`frontend/mobile/services/readingSessionMachine.js`；确认扫码与认证切换路径 | P07/P08/R04/R05 |
| A7 | 自动化、迁移、回滚 | `services/cleanup.py`、`database/migrations/README.md`、现有后端/前端测试、CI/部署门禁 | L06/L07/A18/A19、R02 |

建议新增 `backend/app/api/v1/devices.py`、`schemas/device.py`、`services/device_auth.py`、`services/device_pairing.py`、`services/device_reading.py`、`services/device_media.py`、`db/device_migration.py` 与 `backend/tests/test_device_*.py`。这些为拟议路径，实施前核实项目规范；不要求为分层制造空模块。最高复杂度在身份隔离、翻页原子性和前端同步，而非路由数量。

### H10-A / H10-B 独立审批

A 与 B 必须分开签字、分开验收、分开开关。A 的批准不表示 B 的许可、Agent 出站、语音供应商、数据库付费结构或前端配对入口获批；B 的驳回也不影响 A 的当前图/翻页。

| 包 | 可独立批准的投入、实现及验收 |
| --- | --- |
| H10-A 首发阅读（阻塞 H11/H12） | 后端在新设备路由/服务增加独立 `DevicePrincipal` 与配对签发/兑换/查询/撤销；共享业务谓词只复用纯归属/版本/页规则，**不得**用 Web `Principal` 调用 `owned_session`/`readable_story_version`。候选增量授权表约束 guardian、原 Web 会话、阅读会话、档案/固定版、配对代次和到期；活跃槽、凭证摘要唯一，FK/删除泄漏按迁移评审。家长端新增会话内配对/撤销入口，H11 使用 assignment 的 revision 与最小能力位，H12 使用获准当前图 JPEG 和清理边界。设备启用 ASK/ASR/TTS 前必须通过 H10-B。验收用临时家庭、测试域和 H05/H08 对照，覆盖 P/I/S/M/L/C/R 及 A01–A04/A16/A17–A19。 |
| H10-B 可选 Agent/语音（阻塞 H13） | 单独批准 scopes、同意/出站治理及签字后，复用 `guidance`、`YayaAgent.reading_context/turn`、`check_consent`、`reserve_or_reason/settle`、`voice_access`、`voice_media` 的已审业务谓词，补设备来源与复核。数据库评审增量持久收据唯一 `(配对代次,操作,原键)`、去重/配额窗口索引、原会话/事件引用和唯一非空 call_id（与 Agent 保留期解耦）；敏感转写不落库。前端沿现有授权面板展示家长明细，语音许可和隐私告知由负责人另审；设备只见能力状态/版本与最小错误。H13 输入为固定允许的录音/回执/媒体合同及凭证生命周期。使用临时数据库、可控时钟、故障注入和替身供应商计数，A01–A16/V01–V03 通过后才提交验收。 |

两包均需向后兼容的增量迁移、备份恢复、失败重入和字段清理证据。数据库备份恢复必须离线执行：恢复前关闭设备功能；恢复后禁止沿用旧设备凭证摘要/签名密钥或旧授权，轮换设备凭证摘要、短码查找及媒体用途密钥（不动 Web Cookie/Agent 密钥），在恢复后的数据库内原子终止全部 PENDING/ACTIVE、更新全局 epoch 和密钥版本、清除旧私有临时媒体；只有业务数据校验通过且旧 token/收据/媒体均被拒绝并强制重新配对，才允许经人工批准重新开启；无法确认恢复流程完成时保持关闭，不得把低水位备份当成重新授权，也不得宣称仅 SQLite 计数器能识别整库回退。回滚先关闭 H10-B 出站与新派发，停止或隔离在途请求，结算既有费用；必要时再关闭 H10-A 入口、递增 epoch 并吊销设备凭证。保留已经合法提交的事件、现有 Web 档案许可和增量状态/收据，按批准的保留政策清理；不得用重启清除业务事实，重新启用不得复活旧授权。A/B 默认关闭候选 `ZHIYA_DEVICE_API_ENABLED=false`（名称按仓库规范），隔离环境显式开启。批准包 A 不表示批准包 B。详见 [主线部署与回滚](https://github.com/MumLauds/202610-zhiya/blob/cf9c405e51bd703e9766bd63a80692eb2f18aa4a/docs/production-readiness/deployment-and-rollback.md)。


| 工作项 | 责任与交付 |
| --- | --- |
| 身份、授权和配对 | **现有业务后端负责人**实现经批准的设备路由、独立 `DevicePrincipal` 及授权服务；Web 入口沿用 `authorized_db` 的 GUARDIAN + CSRF，核验上游所有权。用当前家长账号查询/撤销原代次，原签发 Web 会话仍控制设备凭证有效性。验证首响丢失、刷新、重登和无秘密回执。新增专用鉴权，不修改现有 Cookie/CSRF 语义。设备 token 比较摘要，每次读取有效代次、状态、scope、`auth_epoch` 和上游会话。近期认证候选增量 `auth_sessions.authenticated_at`，登录/解锁写真实时间；要求非空且 `0 <= now - authenticated_at <= 300000` ms，旧记录为空必须重登，禁止伪造或回填。撤销候选只要求 Cookie+CSRF（严格备选保留同一近期认证条件），待安全签字。 |
| SQLite 迁移与回滚 | **数据库负责人配合后端**评审授权/配对状态（家长/签发 Web 会话/儿童/会话/固定版本/可选 grant/代次/期限）、唯一摘要和事件设备归因、计费收据及脱敏安全审计。暂定拆为配对授权及设备回执两组表，阶段二评审持久付费收据及累计额度的事务结构。活跃/待领设备与会话槽用受事务约束的唯一键，先结算过期尾行再占槽；凭证摘要与一次性码查询摘要用独立用途，消费与发行同事务。说明 FK 清理、老库迁移幂等、并发、备份/可恢复性与部署前后核验；备份恢复按 A0 离线流程先停用、轮换设备专用摘要/短码/媒体密钥、终止全部 PENDING/ACTIVE、更新 epoch/密钥版本、清理临时媒体并拒绝旧凭证，人工批准后才重开。回退先关闭设备入口并使所有设备凭证失效，保留增量表供诊断，若需删列/表另评审并保全已提交业务事实。 |
| 阅读和媒体安全 | **会话/媒体后端**把 `owned_session`、`SESSION_ACCESS`、`readable_story_version` 中必要的归属/版本/页规则提取为共享纯业务谓词；Web wrapper 行为不变，设备以 `DevicePrincipal` 调用，不能借用 GUARDIAN/CHILD principal 执行设备请求。以现有事务/修订/幂等设施保存事件，落授权代次归因和 `device_event_origins`。扩展媒体 source 及快照、版本和设备代次查验，A 输出另行转 RGB Baseline JPEG，不继承 Web WebP/原图回退。以已合并 Agent #97、#102、#116 等实际落地复核设备作用域与现有读写语义。 |
| 语音和 Agent（选批） | **语音/Agent 后端**复用 `voice_access`、供应商网关与内容护栏，扩展专用身份及终态来源二次校验。ASK/ASR/TTS 提供持久收据、派发前扣额、崩溃 UNKNOWN、只读同键恢复与跨代次额度。注入崩溃分别验证发送权前后，验证不同键限流及过期缓存空结果。建立严格短题、低可信拦截、已保存 ASK TTS 来源，并和 Web 路径复测。缺少该项批准时保留二阶段关闭。 |
| Web 家长入口 | **现有前端负责人**在本人共读会话增加核对设备、确认及显示一次性码、本人会话的配对状态查询、按原 ID 撤销和重登恢复。配对码只在本次页面内存显示，设备凭证仅在设备端。共读页通过现有 API-013 轮询并标记设备事件来源。桌面先交付内容由评审确认，移动端复用同一 Web 通路或给出过渡路径。验证并行浏览器、儿童模式、退出、跨家庭和 409/504。 |
| 固件适配与联调 | **黄锦培**以 H08 TLS/可信时间和 H04 交互为基础，实现获准的设备 DTO/错误映射、RAM 凭证、单在途事件、按有效快照轮询、显示硬截止和素材回收，区分 Wi-Fi 与业务可达；按 #99 实测 DTO，首版在线禁用上一页和私有历史预览。后端、前端和安全评审人共同见证 [验收矩阵](../tests/contract/device-draft/acceptance.md)，组长记录批准和发布边界。 |

## 启动和验收关口

| 阶段 | 输入与验收 |
| --- | --- |
| H08 | H09 起草可以并行。真实设备联动前，硬件负责人提交 TLS 域名/证书/时钟、断网、错误映射和取消证据，后端提供可信测试域和证书链。 |
| H10 | 需要明确的批准决策记录、负责人、冻结字段和版本、迁移/回滚及权限验收通过。后端负责实施和提供隔离测试环境，组长确认联调开放。 |
| H11 | H06+H08+H10；#31 已合并。硬件/会话后端验证任务领取、双端轮询、新旧 revision、409/504、首次 201/同键 200、上一页禁用、3/3/7/8 秒候选时限以及 Wi-Fi 在线故障下的隐藏。 |
| H12 | H03+H08+H10 媒体授权输出；main 已有 Web 图片 API-024，设备仍须专用检验。硬件/媒体后端验收 RGB Baseline JPEG（候选 400×300/256 KiB）、null、损坏降级、PNG/WebP 不降级、缓存清理、句柄伪造及跨会话访问拒绝。 |
| H13 | H07+H08+H10 语音子项+H11、必要时 H12，且 Agent/语音签字。语音/硬件验收短录音、受控 ASK/朗读、真实播放、可靠性、取消、付费去重、发送权前后崩溃、UNKNOWN 与同键查询、跨代次额度和在途撤销。临时语音使用成人测试样本，付费调用另行授权。 |

## 验证与评审摘要


### 第三轮实际验证

| 命令/环境 | 退出码与实际结果 |
| --- | --- |
| `python -B hardware/tests/contract/device-draft/validate_examples.py` · H09 工作树 | 0。68 个 HTTP 样例，11 个候选端点，49 个验收编号，7 个可见性、13 个 DTO、6 个能力、9 个历史、24 个执行轨迹、3 个 Web 授权拒绝夹具。仅校验合同结构与候选预期。另用临时命令构造了 5 个负向变体（泄露代次、旧快照、助手误归因、重复发送权、设备访问 Web 授权），校验器均拒绝。 |
| `python -B -m unittest discover -s hardware/tests/mock -v` · H09 工作树 | 0。43 项通过，使用本机回环和合成资料。 |
| 文档与 Git · H09 工作树 | 0。4 份 Markdown 草案标识、48 个相对链接、表格及围栏；JSON/端点/ID 检查和 `git diff --check`。保留第二轮 45 个 HTTP ID、33 个验收 ID 的顺序、可见性与 DTO 夹具。 |
| 以下 Pytest · `cd9640a` 临时导出，Python 3.12.14 与主线固定依赖 | 首跑退出 1，491 项及 104 个子测试通过，两项因临时快照遗漏 `infra/` 缺文件而失败。补导出同一 SHA 的 `infra/` 后定点复测退出 0，两项通过。两次均有 Starlette TestClient 弃用警告。无真实供应商调用或生产数据。 |
| 其他回归/验收 | 完整主线后端套件、前端回归、H08/H06/H07 实板、本轮设备鉴权/供应商和 H11～H13 正式联调未执行。基础设备能力及费用原子性须在 H10 隔离环境实现后验收，H13 另需真机。 |

```powershell
python -B -m pytest -q -p no:cacheprovider -c backend/pytest.ini `
  backend/tests/test_yaya_agent2.py backend/tests/test_yaya_agent2_api.py backend/tests/test_yaya_budget.py `
  backend/tests/test_auth_profiles.py backend/tests/test_child_mode.py backend/tests/test_reading_session.py `
  backend/tests/test_reading_guidance.py backend/tests/test_voice_api.py backend/tests/test_voice_auth_integration.py `
  backend/tests/test_controlled_media.py backend/tests/test_storybooks.py database/tests
python -B -m pytest -q -p no:cacheprovider -c backend/pytest.ini `
  backend/tests/test_yaya_agent2_api.py::test_yaya2_reads_private_stories_locally_with_only_profile_consent `
  backend/tests/test_controlled_media.py::test_docker_image_packages_every_seed_cover
```

### 第四轮历史实际验证（7def841 提交时，2026-12-01）

| 命令/环境 | 退出码与实际结果 |
| --- | --- |
| `python -B hardware/tests/contract/device-draft/validate_examples.py` | 0。74 个 HTTP 样例、11 个候选端点、70 个验收编号、7 个可见性、13 个 DTO、6 个能力、9 个历史、24 个执行轨迹、3 个 Web 授权拒绝夹具、13 个负向控制。仅校验合同结构与候选预期。 |
| 13 个负向临时副本（`--materialize-negative` 到仓库外） | 每个单独复检均退出 1：重放 201、混合 Cookie、非规范承诺/证明、跨代次撤销、A 能力开启、旧页媒体、PNG、可缓存错误、重放体变化、STARTED、未知字段、缺失 Retry-After 均被拒。未修改提交样例。 |
| `python -B -m unittest discover -s hardware/tests/mock -v` | 0。43 项通过，8.034 秒，使用本机回环和合成资料。 |
| `git diff --check` · 四份 Markdown + JSON/Python | 0。仅六个许可文件变更；48 个相对链接存在，31 张表格列数一致，代码围栏成对。 |
| 文档结构检查（临时脚本，仓库外） | 0。JSON 可解析、无重复用例 ID、所有 `matrix` 编号存在于验收矩阵、无重复验收编号。 |
| 定向后端 Pytest | **未执行**：当前 Python 环境无 `pytest` 模块（`python -B -m pytest --version` 退出 1）。未安装依赖、未修改环境。 |
| 真实设备/数据库/安全验收 | **未执行**。合同样例通过不代表真实设备认证、数据库事务、撤销、迁移、并发、隐私清理或 H11/H12 实板验收通过。 |

### v4.1 实际验证（本次收尾提交前，2026-12-01）

| 命令/环境 | 退出码与实际结果 |
| --- | --- |
| `python -B hardware/tests/contract/device-draft/validate_examples.py` | 0。75 个 HTTP 样例、11 个候选端点、76 个验收编号、7 个可见性、13 个 DTO、6 个能力、9 个历史、24 个执行轨迹、3 个 Web 授权拒绝夹具、2 个独立编码向量、15 个负向控制。仅校验合同结构与候选预期。 |
| 15 个负向临时副本（`--materialize-negative` 到仓库外） | 每个单独复检均退出 1，全部为明确 `ValueError`：重放 201、混合 Cookie、非规范承诺/证明、跨代次撤销、A 能力开启、旧页媒体、PNG、可缓存错误、重放体变化、STARTED、未知字段、429 缺 Retry-After、409 `REQUEST_IN_PROGRESS` 缺 Retry-After、503 非法 Retry-After 均被拒。未修改提交样例。 |
| `python -B -m unittest discover -s hardware/tests/mock -v` | 0。43 项通过，本次复跑 10.263 秒，使用本机回环和合成资料。 |
| 顶层坏 JSON（仓库外三份副本） | `duplicate-key.json`、`nan.json`、`infinity.json` 均被 `--examples` 拒绝并退出 1；重复键、`NaN`/`Infinity` 在进入样例结构校验前失败。 |
| `git diff --check` | 0。仅六个许可文件变更；换行提示为工作区 LF/CRLF 转换警告，不是内容空白错误。 |
| 文档结构检查（临时脚本，仓库外） | 0。JSON 可解析、无重复用例 ID、所有 `matrix` 编号存在于验收矩阵、无重复验收编号；87 个 Markdown 相对链接目标存在，32 张表格列数一致，代码围栏成对；样例中的 17 个错误码全部出现在设计文档。 |
| 定向后端 Pytest | **未执行**：当前 Python 环境无 `pytest` 模块。未安装依赖、未修改环境。 |
| 真实设备/数据库/安全验收 | **未执行**。合同样例通过不代表真实设备认证、数据库事务、撤销持久化、迁移、并发、隐私清理或 H12 JPEG 实板验收通过。 |

### 第二轮历史记录

- **第二轮历史记录｜结构校验通过**　`python -B hardware/tests/contract/device-draft/validate_examples.py` 核对 45 个 HTTP 样例、11 个候选端点、33 个验收编号、7 个可见性样例及 13 个 DTO 边界样例。
- **第二轮历史记录｜H05 Mock 回归通过**　`python -B -m unittest discover -s hardware/tests/mock`，43 项通过。本地回环和临时资料。
- **第二轮历史记录｜文档检查通过**　检查 4 份 Markdown 草案标识、48 个相对链接、表格列数、代码围栏及 `git diff --check`。
- **H10 验证待执行**　设备凭证和迁移尚无生产实现。新增的授权、跨家庭、数据库、并发、媒体及撤销用例等 H10 后端交付后在隔离环境运行。付费供应商、公网、实际设备、部署和样机安全配置本轮未验证。
- **给后端队友的摘要**　请分别评审 H10-A 和 H10-B。A 先做家长授权的单设备、固定会话读图/翻页，验证撤销、进度同步和回滚。B 在独立签批后复用 Agent 2.0 档案同意、固定版本和账本；设备代次与出站许可双重复核，隔离历史，配对无权修复 REVIEW_REQUIRED，原键与账本对账避免重派。ASR/TTS 需要自己的出站治理及费用验收。H09-01～13 均待人工批准。
