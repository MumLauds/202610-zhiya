# 芽芽 Agent 2.0 生产准备度审查

- **审查日期** 2026-11-27
- **产品源码基线** `main@48844b2ee267bc539ed0580a358470beca13e449`
- **实验基线** v7.5 第二次候选 `89eb603`，后续配对取证 `1eb9fb4`
- **接入目标** 北京百炼 `qwen3.8-flash`。本轮完成审查和设计，交产品、QA、运维及数据负责人审批。

| 门禁 | 当前判断 | 审批需要的证据 |
|---|---|---|
| Gate 0 实验版本稳定 | **工程证据已达到，待签字** | 可复跑的 v7.5 冻结物、合成用例自动化与北京 API 记录。模型语义缺口单独追踪 |
| Gate 1 Staging Ready | **PASS（本轮工程验收）** | 正式域名隔离候选已验证浏览器、故障及恢复。手机实录按用户决定接受。 [E27–E28](evidence-manifest.json) |
| Gate 2 Controlled Pilot Ready | **BLOCKED** | 网站源站直连和宿主脚本差异已修复。质量结论、管理面、数据治理及运行条件仍待关闭。 [Gate 2 实测](gate2-pilot-readiness.md) |
| Gate 3 Production Ready | **BLOCKED** | 仍需 Gate 2 关闭并核实运行与恢复证据。本轮真实家庭试运行为 SKIP。 [Gate 3 准备](gate3-release-readiness.md) |

PR #97 当前结论为 `READY_FOR_REVIEW`。Gate 1 工程验收已完成，正式入口仍运行旧版。隔离验收仅使用合成数据。真实儿童数据的开放继续按 Gate 2 审批。 [候选决策和测试矩阵](release-candidate-report.md) · [8 项待人工完成事项](final-human-actions.md)

优先沿现有 FastAPI 阅读服务做模块化集成，第三方调用仍经 G08 网关。先以家长确认的共读入口为试点，保留合成夹具和旧版规则回应作为验证与降级基准。香港 ECS 与公网回执均核对到 `48844b2`，现有服务实际模型配置为 `qwen3.6-plus`。北京 Flash 属于 2.0 的接入目标。独立 Staging、源站防护、真实儿童数据与发布门禁见下文。

## 审批材料

| 问题 | 入口 |
|---|---|
| 已有哪些代码、运行和质量证据 | [现状盘点](current-state-inventory.md) · [v7.x 审查](seven-series-assessment.md) · [证据指纹](evidence-manifest.json) |
| 正式系统怎样接入 | [架构审查](architecture-assessment.md) · [数据流与 API](data-flow-and-api-contract.md) |
| 阻断项与后续版本优先级 | [差距和风险](gap-analysis.md) · [内部评分](production-readiness-scorecard.json) |
| 如何做 Staging 与验收 | [Staging 计划](staging-plan.md) · [生产验收计划](production-test-plan.md) |
| 真实数据与服务如何运行 | [隐私和儿童安全](privacy-and-data-governance.md) · [观测和成本](observability-and-cost.md) |
| 如何发布、停用和批准 | [发布和回滚](deployment-and-rollback.md) · [上线清单](go-live-checklist.md) · [决策记录](decision-log.md) |

审查使用本地代码、合成实测归档、正式主分支与公开发布资料。HTTP 200、合法结构、正确语义、端到端体验分别计证。实验包含一次 AI 辅助配对评分，评分规模和来源见 v7.x 审查。当前资料无需生产修改、真实儿童样本或新的供应商调用。

## 统一集成 PR 的审查口径

会话绑定的迁移桥接、独立 Flash 客户端、桌面与移动回执已完成隔离 Staging 工程验收。原评估 42.5/100 保留为历史对照。按现有量表，当前工程复评为 60/100。真实儿童试运行前须交付和验收家长逐档案授权及撤回入口。 [评分卡](production-readiness-scorecard.json) · [发布与退役](deployment-and-rollback.md)
