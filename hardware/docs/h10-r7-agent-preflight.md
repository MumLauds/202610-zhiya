# H10-R7A 设备 Agent 请求预检（密封候选）

基线 main a0171949343f9b8c9e103043243bd859a2588ad4，继承 #186。独立于 #150/H14。H10-R7A 不是出站审批，不改变 H09 正式授权或 HTTP 契约。

## 本轮实现
- device_agent_preflight.py 仅消费 B2 的服务端书证候选。两句固定短题，重新检查本地部署资格、当前页、结构、UTF-8、内容安全和 token 上界；只发送候选当页原句，不发送历史、结构标注、档案、原键或身份数据。
- 首版保守采用模型选择原句的 extractive ASK：只接受逐字匹配候选句的 RESPOND，复用芽芽现有 project/unsafe 检查，不接受自由改写、追问、贴纸或 HANDOFF 文本。无法给出合适原句时无可发布结果。此设计不是完整自由对话，后续须通过适龄及事实一致性评价再放宽。
- 纯函数仅返回候选请求或候选文本；没有网络发送、密钥输出、收据、状态写回、TTS 或生产路由。现有 SealedDeviceProvider 不变。
- pytest 用已有 B2 合成数据夹具，检查最小投影、越权字段、重复 JSON、隐私内容、非法输出、密钥夹带与 schema 隔离。接入 hardware-ci。网页端未运行测试，最终以 CI 为准。

## R7 后续硬关口
1. 正式独立家长许可、出站供应商告知、部署 epoch 与能力代次在事务中复核。A bearer 与 Web consent 均不能代替 B 许可。
2. 在唯一设备执行记录及共享 Agent 账本原子预留后，提交持久派发权；不得把 YayaAgent.turn（内部再次预留/结算）接入设备链路。现有 simulate_dispatch marker 不是正式派发权。
3. 后续仅复用 ModelGateway.generate_detailed；固定真实模型、零自动重试，调用前/后实时鉴权和撤销。未知结果保留保守费用，不重复发；无 usage 不伪造零费用。
4. 合法 GENERATED 事件、来源及收据原子写回；只读原键恢复；同访页、同许可代次的结果才能作为 TTS 来源。
5. H13 单网络 owner 的 3s 请求与 8s 可见硬截止不能延长以迁就供应商。异步接单/查询须走独立合同审批，真实调用仅限获批隔离环境和成人/合成数据。

定向测试：python -m pytest -q -c backend/pytest.ini backend/tests/test_device_agent_preflight.py
