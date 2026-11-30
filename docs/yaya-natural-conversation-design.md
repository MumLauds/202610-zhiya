# 芽芽共读自然交流设计

基线为 PR #97 合入主分支的 `88f2ace`。本次比较使用同一个北京百炼 `qwen3.8-flash`，每个案例都从同一段合成对话和同一条已读路径继续。

## 交流与书证

芽芽先接孩子正在分享的事。孩子在想象时，用一句想象语气接出一个新动作或小细节。沿用孩子设定的参与者和分工，保留动作发起者、受益者和接收者。新细节留在想象中，省略对原话的复述。孩子在观察时，回应跟着画面里的对象和动作。孩子说出感受时，先承认感受。只有明确问到书中事实时才直接用书证回答，解释和追问按对话需要决定。

对话式共读强调让孩子成为讲述者。PEER 与 CROWD 提供扩展表达和开启对话的方式，本项目选用了追随注意、顺势扩展和按需提问的做法。温暖、短句、表达变化用于提高听感，示例只用于说明回应方式。 [EEF《Preparing for Literacy》第 11 页](https://d2tic4wvo1iusb.cloudfront.net/production/eef-guidance-reports/literacy-early-years/Preparing_Literacy_Guidance_2018.pdf#page=11) · [WWC Dialogic Reading](https://ies.ed.gov/ncee/wwc/Intervention/271) · [AAP 共读技术报告](https://doi.org/10.1542/peds.2024-069091) · [Google 对话用语](https://developers.google.com/assistant/conversation-design/language) · [OpenAI 示例与表达变化](https://developers.openai.com/api/docs/guides/voice-prompting)

## Prompt 变更

| 基线 | 本次 |
| --- | --- |
| 按多个具体情况分别要求结论、引用、动作、想象接话和简短表达 | 将指导合并为交流意图、事实来源、近期交流和输出协议四部分，独立放置风格示例 |
| 回答书证的措辞占用了大量指导 | 事实约束统一保留。按已读路线、当页范围、角色和动作归属、想象来源、未确定动机处理 |
| 模型容易使用相似句尾、机械夸奖或追加问题 | 允许陈述、感叹和短承接，也允许孩子愿意且确实有益的一次追问 |
| 问答入口在禁止生成追问时仍可能给模型非零预算 | 执行入口将可见预算同步为零，投影层继续强制限制 |

完整差异见 `git diff 88f2ace -- backend/app/services/yaya_agent.py`。增加示例后仍按现有保守字节上界计算输入 Token 预算，并核对真实回包的 Prompt Hash。

## 输出投影

维持正文 100 字、追问 60 字、模型输出 256 Token 的已有上限。100 字是展示与朗读前的保护上限，语言指导允许按内容调整长度。JSON 字段、供应商结束标记、正文完整性、隐私和安全检查继续执行。

芽芽的北京百炼请求使用严格 JSON Schema。每条草稿包含 `reply` 和 `next_action`。只有 `ASK_FOLLOWUP` 需要完整的单句 `followup_question`，其他动作省略该字段。协议外键（含 `questionBudget`）、非追问草稿中的空值、未知动作和截断 JSON 由 `project()` 拒绝。若追问缺失、不完整、重复或超预算，已有投影规则仅保留完整安全正文。隐私、高风险内容和本地控制检查继续生效。 [百炼结构化输出文档](https://help.aliyun.com/zh/model-studio/qwen-structured-output)

「想想都好玩！」一类完整感叹允许留在正文。实际问句仍须放入 `followup_question`，带多个句子的追问单独丢弃。正文末尾误放追问时，只有已成句的安全正文可保留。显式陪看、暂停和结束仍由本地处理。持续陪看时可以只轻声应答。

模型原始草稿和最终展示文字仅在合成评测中同时采集。生产日志沿用请求 ID、模型、耗时和原因等元数据。

## 短期记忆

从当前 Session、绘本版本和当前访页最近四个已持久化的成功互动中还原。最多携带两条已展示、通过隐私检查且去掉追问和原话回显的芽芽回复。它们可提供话题或孩子创意的承接线索，书中事实仍来自原文。

使用已确认回执还原最近动作和听、停、结束状态。技术回退不覆盖孩子正在陪看的状态。来源问题仍只验证孩子本轮已说出的词是否在本次访页提过。刷新后可由事件还原，翻页或开启新 Session 会产生新的交流范围。历史儿童原话和永久偏好标签不进入模型上下文。本次无需新增数据库表或迁移。

## 评测

运行 [15 段合成案例](../backend/tests/fixtures/yaya_natural_conversation.json) 时给基线和候选相同的已读原文和对话前缀。明确的本地控制记录回执，模型案例记录实际模型、原始草稿、最终展示、Prompt Hash、HTTP 状态、供应商请求 ID、Token 用量、供应商和后端耗时。以三个独立合成会话复测 NC02 的输出协议与角色承接。逐条检查星星的购票者或乘客身份，以及回复是否推进了想象。事实和接话质量按 [专项示例与评分](yaya-natural-conversation-examples.md) 复核。

工程检查包括后端与数据库全量测试、芽芽和预算定向测试、Windows 冻结样本换行核对、临时 SQLite 外键检查、前端全量测试与生产构建。仓库的 PR CI 另外执行隔离 Docker 冒烟及 Chrome 合成验收。 [PR #102 检查](https://github.com/MumLauds/202610-zhiya/pull/102/checks)
