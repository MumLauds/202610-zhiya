# H10-B 零付费隔离开发收尾与 H13 交接

## 基线及集成范围
main b428c5f82f5515bb80c1b13488f0084498fcf1a3，前序 #169–#177 的最终祖先 dd9052099846f721e10e8fa5a0b0ee80ec06af0c，基线比 main 超前11个提交、落后0。最终集中草稿 PR 直接面向 main，不逐个合并，不改部署工作流，不启用生产 B。#177 分支专项 CI 实测195 tests/106 subtests 成功；最终提交 CI 以实际 Actions 为准，不预填结论。

## 已具备的隔离功能
B1 严格 DTO/WAV 与原键、跨代次设备额度；B2 真实 A Bearer/Agent pin/许可及最小馆藏书证；B3 ASK 模拟共享账本、原子事件和来源隔离；B4 独立 ASR 许可、RAM 固定低可信转写；B5 当前页 TTS 许可、16044 字节本地测试 WAV；B6 HTTP TestClient、持久能力版本、原键回执及媒体首字节检查。本轮补显式 receipt migration、FK 隐私清理、崩溃 UNKNOWN 与共享账本保留、隔离 HTTP 接入维护及无真实供应商回归。所有 paid 表仍为 draft 命名，不安装至正式启动；不读取真实 API Key。模拟账本不是供应商账单。

## H13 联调候选
使用 H09 contract 的路径和字段，不重新定义正式协议。
- assignment：比较设备代次、阅读 revision 与 capabilityRevision；能力改变时停录停播并清除旧可选产物。
- ASR：16kHz PCM16 单声道，0.5–10s，严格 CRLF multipart file/readingSessionId/pageNumber/revision，Idempotency-Key；低可信固定转写仅供用户显式选择，不自动 ASK。
- ASK：pageNumber/expectedRevision/clientEventId/inputText；只允许两句短题。模拟 FALLBACK 非真实生成，禁止以它发起 TTS。
- TTS：当前页三件套；测试 WAV 为0.5s 440Hz，不是自然语音；测试媒体必须 Bearer，无缓存/重定向。旧页/旧能力/撤销拒绝。
- 断网/504 UNKNOWN：先读取 assignment，再原键 GET paid-operations/{ask|asr|tts}，禁止换键补发；成功而结果 null 表示缓存不可取，不自动重新付费。设备侧 8s 硬截止停录停播并隐藏；实际固件任务 H08/H11/H12/H13 单独验收。
- 只在临时库、合成账号及本地 TestClient 使用本分支。正式 app.main 不挂载 B，不能拿生产域名做此联调。

## 发布阻塞（必须保留，不得标为正式完成）
1. H09-11/12/13 出站范围、付费政策、独立 ASR/TTS 告知和家长授权尚未单独签批。
2. 正式 B scope、受控部署 gate、正式数据库 schema/startup 接入、外部策略的持久 epoch、正式用户授权 UI 和生产安全评审尚未完成。
3. 真实 provider adapter、适龄输出筛查与合法 GENERATED ASK 的原许可 TTS、ASR/TTS 金额账本和人工 UNKNOWN 对账、跨进程回执/缓存治理、正式终态24h以上保留与清理、请求限流和错误映射尚未验收。候选收据只随隐私删除清理，不定时删除，避免错误释放预算；不能直接用作生产。缓存清理限于测试进程的请求维护与显式清理，不代表远程擦除或实时撤销物理内存。
4. 正式语音质量、ESP32 内存/音频/I2S/网络截止、真实手机和服务器负载没有实测。不得用测试音冒充自然语音。组长禁止未经批准的任何真实 Qwen/ASR/TTS 付费测试。
5. 最终专项与 main 目标完整 CI、代码审查通过前不合并。即使通过也只可认定隔离开发验收，不是生产上线审批。

## 验收命令（临时数据库，不启用供应商）
见 .github/workflows/hardware-ci.yml 的 Python 测试及原有 CI；完整回归 python -B -m pytest -q -c backend/pytest.ini backend/tests database/tests。前端执行仓库原有 npm test/构建及硬件浏览器验收脚本。只使用虚构凭证和 provider tripwire，不设置真实密钥；不运行生产发布、云端供应商 smoke test 或真实语音。最终 CI 记录和本 PR 的最新 HEAD 为验收依据。

## #179 审查修复（隔离候选）
普通会话删除保留家长级预算标签与短期最小计数（无会话/请求/内容 ID），最迟按一分钟新键或一小时调用窗口清理；账户删除沿用现有账号擦除流程，计数表 FK 级联。ASK 原键先复核当前授权/能力/访页再比较摘要，成功返回原 201 data，不再因自身 revision 增长错误拒绝；异体 409。硬预算不可重试，pending GET 可按 3 秒 Retry-After 查询，pending POST 不自动重派。测试应用 lifespan 独立维护，周期1秒回收过期/撤销变化时保守清空所有可选 RAM，关闭时清空；新缓存发布前刷新维护基线。3秒查询间隔与1秒维护周期仅测试候选，不是生产签字值。正式账号擦除/跨进程策略、生产限流和供应商仍是发布阻塞。最终 CI 以修复后 HEAD 为准。
