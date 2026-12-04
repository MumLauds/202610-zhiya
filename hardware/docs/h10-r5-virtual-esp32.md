# R5 虚拟 ESP32 主机联调

backend/tests/virtual_esp32.py 为仅 TestClient 的虚拟设备驱动，不接收真实 URL、环境密钥或外部 transport。复用 B6 隔离 HTTP、真实 A 配对 fixture、虚构许可；严格数据范围、独立 ASR 与显式 ASK、当前页 TTS、原键未知结果恢复、8s 显示截止、能力代次变化与撤销清理。测试注入成功写入后响应丢失、门禁撤回重授及身份撤销。只测试选定 wire/state 语义，不代表固件、TLS、I2S 或实际内存时延；没有自动重派发付费请求。运行 hardware-ci 的 Python 测试，或在已安装依赖的临时测试环境执行 python -m pytest -q -c backend/pytest.ini backend/tests/test_virtual_esp32.py。不得指向生产。R4 金额账本独立单元测试尚未接入 B6 模拟 HTTP，最终 R6 审核必须保留该限制。

R6 补丁：B6 模拟 HTTP 已接入可选合成账本；虚拟设备清屏不清最高授权快照，旧快照回滚拒绝，音频返回再核8s截止。仍不代表实际固件验收。
