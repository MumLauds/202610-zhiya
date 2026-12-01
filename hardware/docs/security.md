# H09 设备授权与安全评审

> **DRAFT / 待团队评审 / 未实现** · 2026-12-01 · 审查基线 main `cf9c405e51bd703e9766bd63a80692eb2f18aa4a` · PR #100 HEAD `7def841c27dfd937943d581b2e2dffa540b8f31b`
>
> DCL-025 / D-HW-03。H00 已合并，设备授权与第三、四轮新增行为仍待批准。适用于可选硬件扩展 E。候选细节见 [H09 接口草案](../../docs/design/hardware-api-contract-draft.md)。第四轮按 R01～R13 收敛身份、秘密、限流、不可逆撤销、来源、保留、清理与近期认证候选；未获得组长签字，不构成正式协议或 H10 实施批准。

## 信任边界

家长浏览器经现有 Secure/HttpOnly Cookie 和 CSRF 向业务服务认证。设备经 H08 校验域名、证书、可信时间后建立 HTTPS，只持有设备限权凭证。本机显示的二维码与家长现场核对用于建立本次配对关联。业务服务是唯一授权权威，按数据库与事件决定状态、归属、范围、期限和访问。语音/模型供应商只从受控服务取得最少必要输入，设备和浏览器均无供应商密钥。设备 Wi-Fi、现场观察者、客户请求字段、固件存储、日志及媒体缓存都位于潜在失密边界。

| 威胁 | 候选保护 | 剩余风险与责任 |
| --- | --- | --- |
| 旁观二维码、短码，抢绑、跨家庭或并发重放 | Web 核对短纹并确认会话。短码一次性、短期，且关联本次随机秘密摘要、家长、会话与设备标识。兑换验证秘密并在写事务内消费。 | 旁观者能尝试诱导家长扫描错误二维码。家长前端明确显示目标与实际短纹，安全负责人评估确认流程和短纹比对强度。物理在场证明和出厂身份仍待评审。 |
| 猜码、刷签发或阻断合法配对 | 用保密键生成短码查找摘要，限制同窗口活跃码碰撞。对来源、领码事务及签发家长分桶，设整个服务上限，可信代理解析来源。错/过期/已消耗响应统一；限流对命中与不存在目标一致，回执不透露家庭。 | 设备 ID 可轮换，不能单独依赖该维度。单桶失败预算、反分布式滥用及共享网络误判由后端验证。 |
| 复制 token、调试口、设备丢失 | 默认 RAM、短期限、单活跃槽、任意请求查撤销。家长能立即撤销失物授权。发布后可另评审每请求持有证明及防重放。 | A 的 bearer 在被完整复制且仍有效时可在其范围内使用。设备 ID、UA、IP 和重发 header 检查不能防止复制。复制风险必须实测并接受，或在上线前批准密钥绑定。 |
| 签发/兑换响应丢失、刷新及重登 | 只按当前登录家长的账号所有权查询最新代次元数据及撤销。短码与 token 只给各自首次响应，原签发 Web 会话始终是设备凭证上游。 | 家长未收到或丢失秘密时须明确撤销原代次并重配。无记录快照不证明在途写入没提交；并发占槽必须串行，重试撤销只操作原代次。 |
| 恶意设备越权、替换业务 ID、滥用报告或家长入口 | 固定授权行衍生 guardian、profile、session、version、grant、scope，客户端字段仅作匹配校验。所有动作逐次检查；与 Web 角色、Cookie、CSRF 分开。 | H10 要覆盖每个入口及原键回放。禁止把 DEVICE 填进未审计的 `role != CHILD` 分支。 |
| 已撤回内容、跨会话媒体、遗留缓存 | 媒体引用按授权代次及来源绑定，服务端读取时复核，返回 private/no-store；私有数据仅停留于授权期间的设备 RAM。 | 客户端失联时服务端无法抹除在用内存或用户已保存内容。H12 验证连接丢失、失效、复位后设备清理。 |
| 出站许可串用或旧任务借新许可 | 设备代次和 Agent/语音许可代次均由服务器衍生。设备不进入 Web 授权管理，首版只读图文/合法翻页。二阶段从上下文、预留、派发到提交、回读和媒体逐关核验。 | 已在上游的字节及已发生费用不可回收；关闭受影响能力、丢弃不可交付的结果，并保留合法业务事实。 |
| 付费调用重放、代理超时或儿童敏感内容 | 持久收据、事务扣额、进程崩溃后 UNKNOWN、不同键和同来源限流。调用前、写入及回读复核授权。 | 外部服务已收到的音频/文本或已发生费用无法撤销。后端/语音负责人确认供应商保留政策、计费上限和本地替身测试。 |

### 凭证候选与设备存储

| 选择 | 授权成本与撤销 |
| --- | --- |
| 随机不透明 token（推荐） | 一次下发，持久层存有域隔离的 token 摘要，随机源供给高熵 token；每次查授权行及实时上游，立即停用后续请求。支持多进程一致，需上游 DB 就绪。日志、URL、错误、浏览器存储中无 token。 |
| 签名 token | 验签能独立确认签发，但实时撤销仍需检查授权行/版本或拒绝列表，还需签名密钥轮换、受众与时钟治理。仅依靠短期过期不能满足解绑。 |

建议配对码 8 位、有效期 120 秒，任一授权 15 分钟，最终期限取授权、会话、签发 Web 会话、适用 grant 和其他上游有效期中最早者。可讨论每配对最多 5 次失败、每来源 10 次/分钟、每家长 5 次签发/分钟和服务级限额，结合代理、设备与家庭测试后再定。失败计数达到上限取消 pending；为降低恶意耗尽，记录候选计数策略，未知码及错设备应共享公开失败形态。短码经加密随机源生成，服务端只存独立作用域密钥的校验摘要。**第四轮候选**：签发要求 `auth_sessions.authenticated_at` 非空且 `0 <= now - authenticated_at <= 300000` ms；撤销只要求本人 Cookie + CSRF，不要求近期认证；两项均待安全负责人签字，严格备选保留同一近期认证条件和 `REAUTH_REQUIRED`。有效期、码长、速率、首发证据和具体存储方式均待批准。无需常驻 refresh token。续期由家长按新代次再次确认，旧授权先到期或撤销，无并行有效窗口；终态不可复活。

本机在 claim 后及时清除配对秘密与码，token 首发仅放 RAM，重启后重新配对。设备不保存家长账号、口令、Cookie、CSRF 或云模型 API Key。NVS 可用于经评审的非秘密设置和可重置安装标识。若日后支持持久 token，须另评审 NVS 加密与密钥保护、不使用明文故障转储、擦除残留和复位流程。NVS 加密保护写入的条目，Flash 加密保护外部闪存读取，Secure Boot 验证固件来源，调试口限制及签名/升级保护各有职责。当前源码审查未取得样机上这些保护实际开启的证据；默认按缺少抗物理提取保护评估。本阶段保留现有分区和启动配置。H08 必须证明证书链与服务域名校验、可信时钟、请求取消及错误处理。断网或校验失败时阻断私有操作，设备不可切换明文连接。

### 每次授权检查

1. 在设备专用入口认证 Bearer，验证摘要、授权代次、状态、时钟、scope、`auth_epoch`。拒绝 Cookie 混用，拒绝客户端断言角色、家长、档案、范围。校验当前签发 Web session 所属 GUARDIAN、可用状态及过期/撤销；设备主体构造独立 `DevicePrincipal`，不构造 Web `Principal`。
2. 同一事务/快照确认授权关联的家庭、儿童档案、会话和固定版本仍有效，会话保持允许的模式与状态，授权范围仍是 Web 家长授权的交集。WITHDRAWN、草稿和待审核版本一律拒绝。已固定的审核后退役版本遵循现有会话读取规则；现有 Web 家长/管理员预览权限不进入设备。共享业务谓词以服务端派生身份调用，不得进入 `role != CHILD` 分支。
3. 首发仅允许已开始的 PARENT_CHILD 且 `grant_id IS NULL`，设备不能要求转换。若获批 CHILD_SOLO，授权记录必须引用该真实会话的真实 grant 与版本白名单，每次检查 `issued_at <= now < expires_at`、未撤销、同 profile/guardian/版本，服从缩短时限、家长解锁、注销与结算。该扩展需另定独立家长授权来源，因为 API-020 会撤销转换时的 Web session。
4. 读写核对当前页、操作及修订。图片只限当前页，音频只限已校验的页或本次到页的合规事件。任何媒体句柄和收据读取都经过同一检查。设备审计使用已认证主体系，跨家庭和不存在使用同样 404，终止或无效凭证统一 401。
5. 写入占位和最终提交时均复核。无效或不可用依赖时拒绝，不以缓存许可、客户端时钟或重试键补足授权。

## 第四轮安全收敛与 v4.1 收尾（R01–R13）

### 身份与主体隔离（R01/R08）

- `Principal.role` 仍只有 `GUARDIAN`、`CHILD`、`ADMIN`；**不新增 DEVICE 角色**。设备使用独立 `DevicePrincipal`，不得构造 Web `Principal`、不得把 Bearer 转成 Cookie、不得调用 `owned_session`/`readable_story_version` 的 Web 签名冒充家长，也不得进入任何 `role != CHILD`、`guardian_only`、`allow_admin` 分支。
- 设备所有资源身份由 `device_pairings` 和会话行派生：`guardian_id`、`profile_id`、`session_id`、`version_id`、`generation`、`scopes`、`expires_at`、`auth_epoch`。客户端 `deviceId`、`readingSessionId`、`pageNumber` 只作匹配校验；不信任客户端角色、档案、版本、许可或历史。
- 共享业务谓词只提取家庭/档案/会话归属、固定版本可见性、`PARENT_CHILD + IN_PROGRESS`、`grant_id IS NULL`、当前页/合法后继、未撤回和可投影判断。Web 的 `owned_session`/`readable_story_version` 可改为薄 wrapper 调用共享底层函数，但 Web 行为不变；设备主体参数不得复用 Web 角色。
- H08 现状：组件已合并进 main（`26a450b`），但 `device_authorize_formal()` 仍固定 false，`exchange()` 不发送 `Authorization`，formal 模式拒绝 `demo_ca`/`mock_scenario`，TLS 前检查可信时钟，`device_api.h` 无 assignment DTO。H10/H11 分两阶段：未绑定 claim 只发 proof JSON、不带 Bearer/Cookie；绑定后仅在 RAM token 已装载且固定正式域/CA/时钟通过时发送 `Authorization: Bearer`。禁止明文、重定向、任意 URL 带 token、query/userinfo/Cookie 混用。H08 正式凭证 seam 未完成前，H11 实板接入维持 `BLOCKED_BY_H08`；H10-A 后端可并行，但不得宣称已联调。

### 秘密、编码与限流（R02/R03/R09）

- 配对秘密 32 字节 CSPRNG；`deviceCommitment = Base64URL(SHA-256(raw secret))`（43 字符，无填充），`deviceProof = Base64URL(raw secret)`（43 字符）。严格校验长度、字符集、无 `=`、规范解码 32 字节；Base64URL 区分大小写，不得做大小写折叠；拒绝长短变体、URL 编码、二次编码或填充。HTTP 样例保留 MOCK 占位符，校验器另用独立虚构向量实际验证 32 字节、43 字符、规范尾部位、无填充、大小写敏感及 commitment/proof 摘要匹配；不得用占位符替换失败冒充编码验证。
- 一次性码 8 位数字串，保留前导零，120 秒；服务端用独立用途 HMAC 保存查找摘要，禁止低熵码普通 SHA-256 裸哈希。设备 token 32 字节随机、只发一次、只存 RAM；服务端存独立用途摘要。秘密、码、proof、token 不入日志、URL、Git、Flash/NVS/SD、浏览器持久存储；密钥由服务端安全环境变量提供，缺配置失败关闭。
- 短纹候选固定算法：`SHA-256(UTF-8(deviceCommitment))` 前 8 个小写十六进制字符，展示为 `hhhh-hhhh`；只用于现场核对，不替代完整承诺、不作凭证。公开配对串只允许 `ZYPAIR/1:<deviceId>:<deviceCommitment>[:<shortCode>]`，版本段精确匹配 `ZYPAIR/1`、字段数 3 或 4；`shortCode` 仅为短纹字段名，若存在必须是小写 `hhhh-hhhh`，绝不是八位领取码，省略时仍须双方独立重算并核对。Web 首次扫描/粘贴只做版本、字段数、字符集、Base64URL 和长度校验，重算短纹供家长核对，允许不存在 PENDING，禁止按 `deviceId`/`deviceCommitment` 先查库；家长确认后才由签发事务创建 PENDING，claim 阶段才用一次性码定位 PENDING 并验证 proof，状态查询仅按本人 `readingSessionId` 或明确 `pairingId`。公开配对串可由家长手动粘贴（含剪贴板粘贴）；但设备原始秘密、proof、Bearer、一次性领取码绝不进入剪贴板、URL、二维码、日志或跨账号状态。版本/结构错误统一 422，不降级旧版本。
- 限流候选：每来源 10 次领取/分钟、每家长 5 次签发/分钟、每 pending 5 次失败、服务级预算；来源只取可信代理链，不信任任意 `X-Forwarded-For`。未知码/过期/已消费/错证明统一 404，限流统一 429 + `Retry-After`，不泄露命中。错误证明不能让知道码的旁观者无限锁死合法配对；计数、取消 pending、恢复策略待批，必须测试合法用户被阻断与恢复。
- 近期认证：现行 `auth_sessions` 无 `authenticated_at`；H10-A 候选增量 nullable 毫秒字段，登录/解锁写真实 `now`。签发要求 `authenticated_at` 非空且 `0 <= now - authenticated_at <= 300000` ms（含 300000；300001、未来时间和 NULL 均拒绝），旧记录 `NULL` 必须重登，禁止用 `expires_at`/Cookie/客户端时间伪造。撤销候选只要求本人 Cookie + CSRF + 所有权，不要求近期认证；严格备选保留同一近期认证条件。两项均为待批变更，安全签字前按严格方案或保持关闭。

### 不可逆终止、epoch 与授权不可复活（R05）

- 状态只允许 `PENDING→ACTIVE`、`PENDING→EXPIRED`、`PENDING→REVOKED`、`ACTIVE→EXPIRED`、`ACTIVE→REVOKED`；`EXPIRED/REVOKED` 是终态，终态不可再激活，也不存在终态→同代次重签路径。`PENDING→EXPIRED`（码未领取过期）与 `PENDING→REVOKED`（领取前家长取消/上游失效）都必须释放设备/会话槽；`ACTIVE→EXPIRED` 使 Bearer 立即失效。
- 权威触发必须持久化，不能只靠设备下一次请求：`story_versions.status` 变为 `WITHDRAWN`、原签发 `auth_sessions` 的 `revoked_at` 非空/被删除、`reading_sessions` 结束/删除、`child_profiles` 删除、`ZHIYA_DEVICE_API_ENABLED` 由开启变关闭，都要在权威业务事务内或提交后立即执行的持久 hook 中先写目标代次 `REVOKED`/全局 epoch，再提交或对外生效。跨服务 hook 必须由权威事务写入的持久 outbox/同事务更新驱动；hook 未完成时目标代次一律拒绝新请求并失败关闭，后台重试/补偿，不能留下可继续使用的旧授权窗口。版本撤回后再恢复、session 重登、功能再开启都不是重新授权；设备在这段时间零请求也必须已失效。恢复只能新建配对代次。
- 候选持久机制：`device_pairings` 保存 `generation`、`terminal_at`、`terminal_reason`、`auth_epoch`；全局 `device_auth_state.auth_epoch` 在功能关闭/密钥轮换/安全事件时递增。token/收据携带 epoch，不匹配统一 401。单代次 `REVOKED` 与全局 epoch 必须并用：前者精确终止目标代次，后者用于全量失效，不能只靠其中一种。SQL 只允许上述五条状态迁移，不存在终态→ACTIVE 的更新路径。
- 关闭设备功能、上游注销、版本撤回或内容恢复后，即使重新开启、重新登录、恢复配置或重新授权同一家庭，旧代次/旧 token/旧收据/旧媒体也不得复活；只能建立新代次和新 epoch。重启只恢复已合法提交的业务事实；若终态、epoch 或密钥版本不可判定则失败关闭（401/503），不签新凭证。密钥轮换后旧 epoch 的 token/receipt 不得回退兼容。恢复旧数据库备份前必须关闭设备功能；恢复后禁止沿用旧设备凭证摘要/签名密钥或旧授权，必须轮换设备凭证摘要、短码查找及媒体用途密钥（不动 Web Cookie/Agent 密钥），在恢复后的数据库内原子终止全部 PENDING/ACTIVE、更新全局 epoch 和密钥版本、清除旧私有临时媒体；只有业务数据校验通过且旧 token/收据/媒体均被拒绝并强制重新配对，才允许经人工批准重新开启。无法确认恢复流程已完成时维持关闭；不得宣称仅 SQLite 内的计数器能识别整个数据库回退，也不能把低水位备份当成重新授权。
- 默认关闭候选 `ZHIYA_DEVICE_API_ENABLED=false`（实际名称按仓库规范）；关闭时不注册路由（404/405）或使旧 token 因 epoch 失效，不产生业务副作用。重新启用前必须确认旧代次已吊销、epoch 已递增；不得用重启清除已提交事件。

### 幂等、来源与删除（R02/R04/R06）

- 现行 `interaction_events` 唯一键 `(session_id, request_key)`、`request_executions` 唯一键 `(scope_type, scope_id, client_request_id)` 且 scope 仅 `SESSION_EVENT/STORY_GENERATION/SESSION_CREATE`，均未隔离设备。设备不得复用这两个键作为收据。
- 设备原键按 `pairing_id` 代次独立持久化：`device_event_receipts` 唯一 `(pairing_id, client_event_id)`，保存规范摘要、最小结果、内部事件 ID、revision。**新配对代次使用相同字符串 `clientEventId` 必须按独立首次事件处理并允许 201**，不得搜索/复用旧代次收据或误判 409/200；只有读取其他代次旧收据才统一 404。服务端内部事件键用 32 字节随机值或等强值，插入前在 `(session_id, request_key)` 下检查与 Web 客户端键碰撞，碰撞有限重试后返回泛化 409。内部键**不得**作为 Web 幂等收据或 `request_executions.client_request_id`。
- 设备不插入可被 Web 查询的设备专属 `SESSION_EVENT` 收据；如采用隔离方案，Web 用相同内部键查询不得泄露、不得额外写入、不得 500。Web 恶意提交恰好相同内部键时，唯一约束只允许一方提交，另一方得到泛化 `IDEMPOTENCY_CONFLICT`/`SESSION_CONFLICT`。
- 设备翻页首次 201、同键成功重放 200；重放不新增事件。事务顺序为写锁内重核 DevicePrincipal → 查 `(pairing_id, client_event_id)` 收据与摘要 → 比较 revision → 写事件/revision/来源/收据。先查收据再比较 revision，避免旧成功被误判 409。
- 来源标记 `device_event_origins` 候选以 `interaction_event_id` 为 FK，记录 `pairing_generation` 和最小来源，随事件删除；`device_event_receipts` 可在 24 小时后清理，但来源提示仍由事件/来源表恢复。API-013 家长侧只追加可选“设备翻页”提示，CHILD 投影不变；不得把设备来源写成儿童发言或模型历史。
- H10 必须**扩展现有** `cleanup.delete_session_rows`，不能用一个不完整的设备删除顺序替换它。设备表前置：`device_event_receipts` → `device_event_origins` → `device_pairings`；随后保留原函数既有顺序与条件：`event_evidence` → `interaction_events` → `reading_reports` → `request_executions`（`session_id = ? OR source_reading_session_id = ? OR (scope_type = 'SESSION_CREATE' AND json_extract(response_body, '$.data.readingSessionId') = ?)`）→ `story_versions` 续写来源清理（`DRAFT`/`PENDING_REVIEW` 转 `CHECK_FAILED`，清空 `source_version_id`、`source_session_id`、`source_revision`、`source_page_no`、`resume_page_no`、`source_visited_pages_json`）→ `reading_sessions`。`profiles.delete_profile` 复用同一扩展，并在删除 grants/档案前完成会话清理；不得只删会话留下配对/收据/来源，也不得保留完整设备身份、密钥或儿童关联。终态元数据/重放证据最多 24 小时且无秘密；会话/档案删除优先隐私清理。

### 当前访页媒体与 JPEG（R07）

- A 图片只允许同授权代次、固定会话/版本、当前访页的已验证不可变资源。资源键候选为 HMAC 不透明句柄或数据库随机引用，绑定 `(pairing_generation, session_id, version_id, page_no, page_event_id)`，不绑定仅页码；固定域分离、规范编码、时效、常量时间验证、密钥轮换。不得把儿童/家长明文 ID 放入可解码引用。句柄泄露不等于访问权，必须 Bearer 再核验；错目标 404、撤销后 401。重复轮询同一访页不得无界建库行。
- 设备固定 RGB Baseline JPEG，候选最大 400×300、等比不裁切、压缩 ≤256 KiB。由已核验固定快照转换；限制源像素/字节/并发/缓存；缺图或不可投影用 `null` 占位；依赖故障 503。**禁止**返回 PNG/WebP/未受控原图，禁止复用 Web `delivery_image` 的 WebP/原图回退。响应 `Content-Type: image/jpeg`、`private, no-store`、`X-Content-Type-Options: nosniff`；反代/审计不记原始 key。转换在短事务外，首字节前复核，已发字节不可撤回。H12 实板确认上限、颜色、PSRAM、缓存和解码后才最终开放。
- 合同校验只验证 `Content-Type: image/jpeg` 和响应头的静态 MIME 声明，不验证 JPEG 字节、实际解码、400×300 尺寸、RGB 颜色、≤256 KiB 压缩体或实板显示。H12 必须独立实测；未实测前不得把 MIME 校验写成 JPEG 编码或实板验收通过。

### 错误响应与信息泄漏（R10）

- 设备错误统一使用稳定 `code` 与状态映射：缺失/无效/过期/epoch 不匹配 token 均为 401 `AUTH_REQUIRED`；已认证但无该代次/范围/能力为 403；跨家庭、已删除、不可见资源与不存在的资源统一 404 `RESOURCE_NOT_FOUND`，不得用 403 枚举他人家庭或配对代次。
- 所有错误响应 `Cache-Control: private, no-store`，不包含 token、proof、配对码、承诺原值、SQL/堆栈、内部表名或儿童/家长明文标识；429 `RATE_LIMITED` 与 409 `REQUEST_IN_PROGRESS` 必须带合法 `Retry-After`；GET 503 `DEPENDENCY_UNAVAILABLE` 的 `Retry-After` 可选，若出现必须为合法正整数；503 与 504 区分“依赖不可用”和“结果未知”，不得把未知结果伪装成成功或可安全重放。
- `examples.json`、`acceptance.md` 和 `validate_examples.py` 的错误码、状态、`Retry-After`、缓存头和负向变体必须一致；15 个负向控制必须全部被拒（其中 429/409 缺 `Retry-After` 必拒，503 无 `Retry-After` 必须接受为合法正例）。`examples.json` 最外层解析还必须拒绝重复键和 `NaN`/`Infinity` 等非法常量。该一致性只证明合同样例自洽，不等于真实认证、数据库事务、限流、隐私删除或实板安全验收通过。

### 双端同步与硬截止（R12/R13）

- 设备前台每 3 秒 `GET assignment`，单次总截止 3 秒（含重试），单在途；claim 成功、前台恢复、重连、写结果/冲突后立即读取。Web 配对活动期每 3 秒**被动**读 API-013，单在途、合并 revision、不覆盖未确认本地写；轮询不得自动引导、追问、STARTED、付费或重复事件，家长显式操作不变。
- 撤销发现目标 ≤7 秒（3 秒轮询 + 3 秒请求 + 1 秒 UI）；硬截止取最近有效 assignment 发起单调时刻 + 8 秒与 token 到期的较早者。坏包、DNS/TLS/时钟、超时、503、422 立即隐藏；Wi-Fi/health/媒体成功/旧 revision/迟到响应不续期。媒体占网络也不能阻止屏幕清除，需独立计时和 LVGL 刷新实测。恢复必须隐藏后新发起的有效 assignment；401/过期清全部，禁止离线补写/私有持久化。断线 RAM 最多保留一个不含阅读正文的待确认结构，字段固定为 `clientEventId`、规范原请求体、`expectedRevision`、`pairing_generation`；不得扩展为离线队列，不得离线补写，不得重启自动补发，只允许在授权有效且原键/原体/原 revision/原代次完全一致时有界同键恢复。

### B 独立关口（R11）

A 不派发任何 AI/语音供应商调用。B 未来入库设备 ASK 必须分别批准出站许可、部署资格、固定 Agent 2.0、书证、原档案 `consent_generation`、设备代次和语音独立许可；设备 ASK 行显式隔离模型历史、儿童归因、报告和 TTS 来源，`consent_generation` 单独不足。第三轮 B 的双代次、历史、账本、UNKNOWN、语音、付费替身验收全部保留，不得为通过 A 测试删除或弱化。

## 权限矩阵

“允许”均受认证、现行归属、资源状态及适用 CSRF 限制。**DEVICE 列指独立 `DevicePrincipal`，不是 `Principal.role` 的第四种值**；设备只走专用入口，不借用 GUARDIAN/CHILD 分支。设备列为 A 审批候选，待决/拒绝在启用前统一默认拒绝。CHILD 指现行 Web 儿童授权。管理员内容维护能力继续由显式 ADMIN 入口限制。

| 操作 | GUARDIAN | CHILD | DEVICE | ADMIN |
| --- | --- | --- | --- | --- |
| 签发/状态查询/撤销设备授权 | 本人允许（H10 候选） | 拒绝 | 仅可兑换码，拒绝签发/解绑 | 拒绝 |
| 芽芽 2.0 档案授权管理 | 本人档案允许，写入要 CSRF 及当前告知 | 拒绝 | 拒绝全部 GET/PUT/DELETE，仅获最小能力位 | 拒绝 |
| 书架 / 详情 | 本人可见书及版本 | 仅 grant 版本 | 拒绝 Web 入口，仅 assignment 当前页 | 仅独立管理目录/审核入口 |
| 建/恢复会话 | 本人，Web 建会话 | 拒绝新建，可读本人 grant 会话 | 拒绝创建，仅固定会话最小恢复 | 拒绝 |
| STARTED / 翻页 | 允许合法流转 | 授权会话内允许 | 拒绝 STARTED；仅允许合法后继，首版禁用在线上一页和私有历史预览 | 拒绝 |
| 提问 | 当前页已确认输入和内容安全 | 当前页受限短题 | 待决，固定 2.0＋部署准入＋本人档案许可＋书证＋受限短题和家长监督 | 拒绝 |
| 回答 / 反馈 / 引导 | 当前页和事件规则下允许 | 当页受限选项及引导 | 首版拒绝，扩展待决 | 拒绝 |
| 分支 | 已审核本页分支 | 已审核本页分支 | 首版拒绝，扩展待决 | 拒绝 |
| 结束 | 本人可结束 | 授权会话、合法原因 | 首版拒绝业务结束，本地可退出 | 拒绝 |
| ASR / TTS | 当前页或合法来源依接口允许 | 有效 grant 及会话来源 | 待决，ASR/TTS 各自独立治理，已保存可播 ASK 同查原 Agent 许可，拒绝任意 TTS 文本 | 拒绝 |
| 媒体 | 本人可读图片/音频及本人草稿预览 | grant 内可读图片/音频 | 允许当前页图，固定 RGB Baseline JPEG；受控音频待 B 批准 | 只允许授权编辑预览图片 |
| 儿童模式切换 / 家长解锁 | 家长设置；在儿童入口用所属家长密码解锁 | 拒绝切换；仅传递独立家长认证进入解锁流程 | 拒绝 | 拒绝 |
| 家庭/儿童档案、续写和账号治理 | 既有本人 Web 权限 | 拒绝 | 拒绝 | 仅既有独立内容管理，禁止冒用家庭身份 |

## 撤销、并发与数据处理

- 家长解绑、本次有效期截止、签发 Web 会话注销/失效、账号失去家长角色、档案删除、会话结束/删除/换版本、版本撤回及适用 grant 失效立即影响授权。**终态回写不是可选或懒执行**：版本撤回、原签发 session 失效、会话终止、档案删除、功能关闭在权威状态变化的同一事务/提交后持久 hook 内置 `REVOKED` 或递增全局 epoch；即使设备在这段时间零请求、撤回后内容又恢复，旧代次也不得复活。设备丢失由家长按会话撤销；另一家庭的新配对不能覆盖旧代次。撤销提交后领取、续借、原键重放和新媒体访问都要拒绝。单代次终态与全局 epoch 必须并存，重启/密钥轮换/备份恢复不得回退。
- 终态不可逆：`EXPIRED/REVOKED` 及功能关闭、密钥轮换、安全事件后的旧代次不得因重登、恢复配置、重新开启、重新授权同家庭或内容恢复而回到 `ACTIVE`。候选以 `device_pairings.generation/auth_epoch` 与全局 `device_auth_state.auth_epoch` 持久判定；旧 token、旧收据、旧媒体一律 401/404。重启只恢复合法业务事实，不恢复授权。
- SQLite 候选使用一致写锁与条件更新。撤销先提交时，在途写入应拒绝且无新增记录；写入先提交时，既有事件保留供家长核对，向设备回传或续读前复核认证。ASR/TTS/Agent 复核于供应商提交之前及结果保存/返回前。撤销时尽力取消还在执行的请求并丢弃未交付结果。已到供应商的请求可能计费，已开始传输的响应可能有字节在途；服务端在首字节前复核，后续中断能力及分块策略由 H10/H12 验收。
- 单会话一个有效设备授权，同安装标识跨会话同样只占一个槽。Web 可并行写，事务按权威 revision 竞争。设备原键按配对代次独立收据，内部事件键不得作为 Web 收据；设备不冒用 Web principal。领取与撤销、同键 payload 变化、在途过期和跨家庭争用须有定向竞态测试。详见 [合同草案](../../docs/design/hardware-api-contract-draft.md)。
- 设备阅读前台候选每 3 秒发起 assignment 查询，单次截止 3 秒。服务端撤销即拒绝新请求；健康链路目标 7 秒内发现并隐藏。最近成功且有效快照的请求发起时刻 + 8 秒（单调时钟）为独立硬截止，与 token 到期取较早者。Wi-Fi、有 IP、健康探针与媒体成功都不续期；坏包、DNS/TLS/时钟错误、超时或 503 结束后立即隐藏私有图文，停写、停录、停播、清缓存。后台和重连时必须先查 assignment 才恢复显示，旧 revision、代次与迟到响应不能重新显示私有内容。
- 暂时不可达仅在 RAM 保留未到期 token 和一个不含正文的原请求结构（`clientEventId`、规范原请求体、`expectedRevision`、`pairing_generation`）。到期、终态拒绝或授权变更清除 token、正文/图片/音频缓冲、未上传录音、缓存句柄与旧回执。服务端有撤销事实，家长界面不声明失联设备已收到。设备在线首版只显示权威当前页，公开 DEMO 独立，离线进度标为本地。
- 录音必须由触屏主动触发，界面显示录音与上传，允许取消，超时自动停止；原始儿童音频默认不长期保存。低置信、越界或字段过长不得自动发问。供应商实测使用获准的非敏感成人语音，H10 常规测试使用本地替身与虚构资料。保留已批准业务事件和阅读报告的现有处理，新增安全审计仅记最少主体引用、操作、结果、时间、`requestId` 与适用的供应商状态。日志、反代、追踪、诊断和错误包络不含儿童原文、音频、媒体 key、码、证明、token、密码或账户/儿童全资料。候选保留 30 天、仅授权维护者访问、到期删除，期限和去标识化仍待评审。

### 出站授权、历史和撤销（第三轮待批）

- `pairing` 代次约束设备访问；`consent_generation` 约束被绑定儿童档案的 2.0 数据出站，语音许可另行审批。两者均不可由设备上报或从对方推导。REVIEW_REQUIRED、缺代次/缺或未来 grant、旧告知或非法期限一律关闭相关出站。设备不读或修复授权纪录。家庭同一账号的其他档案也不能替换会话档案。
- 当前设备显示的只读 `capabilities` 和配对范围内的 `capabilityRevision` 只表示能力/缓存失效，服务端内部校验仍以实际许可及代次为准。即使许可撤回又重授、开关表面未变，能力版本更新仍触发清理。受影响的在途 ASK/录音/转写/播放停止，原结果和临时音频丢弃。在基础授权有效时保留当前图文和合法翻页。整体撤销时执行完整清理。
- 设备 ASK 单独记录来源及服务端原访页和授权代次，默认排除 Web 与设备的模型对话历史及「儿童说过」归因。助手回话从不充当儿童输入。原代次合法入库的家长阅读事实保留；重授、重配、同页重访、旧版本、旧页或授权被撤销后的迟到结果不能借新条件交付。旧回执与受控媒体首字节放行前复核所有适用代次。主线 Web 的读回语义不作为设备复核的替代。
- 仅当上游尚未发送这一事实可证时才释放未用预占。已派发撤回尽力取消，并按原账本结算；历史、缓存、设备状态和模型传输不存在跨网络原子性。设备无日志原文、Flash/NVS/SD 私有缓存或远程擦除承诺。

### 付费步骤与数据边界（待批）

付费 ASK / ASR / TTS 在调用前持久化发送权和额度扣除；只有确认还处于未取得发送权的 `RESERVED` 才可在故障结算释放预占。已 `DISPATCHED` 的过期执行转 `UNKNOWN` 并保留已扣额度，拒绝迟到工作进程提交及同键、同来源新键再发。跨授权代次和进程的会话总额、分项上限、家庭滚动总额与新键速率共同限制滥用。设备 ASK 使用已有 Agent 金额账本的唯一 call_id，额外设备额度用于防滥用，ASR/TTS 的实际计费由各自供应商审查。幂等读取按设备与适用出站许可代次及当前到页二次校验；保留无正文的去重状态，跨日、旧 worker、重启及新键不重获发送权。

收据只保存作用域、执行状态、规范请求摘要、额度和业务引用等最少字段。ASR 原始音频及转写不落盘，转写最多短时 RAM；TTS 音频也仅短时 RAM，缓存丢失时成功状态仍可查询。仅已批准的 ASK 输出作为业务事件持久化。配对及付费收据的读写错误、审计和反代日志不含秘密、请求键或儿童内容。

逐项验收见 [验收矩阵](../tests/contract/device-draft/acceptance.md)。迁移、责任和批准条件见 [H10 交接](h09-h10-handoff.md)。
