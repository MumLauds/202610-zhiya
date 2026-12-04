# 知芽 H11/H12 自动化联调工具 v0.1

依据 PR #150 的 019d8f63c2a6dc246509e1d237242d66ef28e653 开发。只增加宿主验收入口，通过替换原有控制台回调复用原隔离服务、临时数据库、测试 CA、供应商 tripwire 和撤销机制。不改后端和固件。若原脚本的回调或夹具变化，先检查兼容性。

## 安装与启动

本分支已经包含两个 Python 文件，位于 hardware/tests/integration/。启动脚本位于 hardware/tools/Start-H11Guided.ps1。停止之前启动的隔离后端，保留私有串口监视终端。沿用已经验证的 CA、固件 origin、后端 Python 环境；OpenSSL 仍须位于 PATH。不要启用终端录制。

从本分支工作树根目录运行：

```powershell
.\hardware\tools\Start-H11Guided.ps1 -FirmwareRepo (Get-Location).Path
```

默认工作区路径取自 #150 文档，不保证与你本机一致。如不同，用 -Workspace、-FirmwareRepo、-BackendRepo、-BackendPython、-LabCaDir 覆盖。-Lan 可传与固件 origin 一致的本机私网 IPv4；未传则提示选择。-Port 默认 8443。已有固件、CA 与 IP 匹配时无需重新烧录。不能通过关闭 TLS 验证解决证书或 IP 错误。

## 测试顺序

默认 faults：进入在线阅读、人工确认公开配对短纹、在私有串口输入一次性 claim；第1页预先注入 404，确认正文和占位；设备点击下一页，第2页预先注入慢图，工具轮询核对 Web page/revision=2/2；Web 自动推进第3页，人工确认板上同步；工具撤销授权，人工确认屏幕清除。每轮使用新的隔离数据库。第三页原本无图，绝不作为故障注入证据。若故障未被消费，标记 BLOCKED 并停止后续翻页，避免下一页误消费旧故障。

正常图片独立测试：

```powershell
.\hardware\tools\Start-H11Guided.ps1 -FirmwareRepo (Get-Location).Path -Scenario normal
```

## 结果和限制

- JSON 报告保存在工作区 logs/h11-guided/，每次使用新文件；不保存公开串、一次性码、token、配对 ID 或原始日志。一次性码仅显示在私有终端，不得录制或上传。
- PASS 表示该条目指定的证据满足，不是完整 H11/H12 安全验收。initial_state 仅核对 Web 会话与人工屏幕确认，不是截获 Assignment HTTP 200。故障消费表示原 middleware 已命中获授权的图片请求，不证明实际 HTTP 响应送达。慢图用例只核对占位与正文；独立触摸响应、8 秒硬截止、音频停止、栈与内存、重新绑定仍需专项验证。
- 默认不控制串口、不自动输入 Wi-Fi/claim、不自动烧录，不自动读取实际物理屏幕。现有授权退出重置策略不变。每轮仍需人工绑定一次。故障模式没有正常图片检查，正常模式没有故障检查。不会调用真实模型供应商。
- 现有隔离服务在控制台回调结束后仍要求按一次 Enter 停止服务；这是原程序的清理流程。
- 仅执行本包模拟单元测试和 Python 语法检查，未在 Windows/真实后端/ESP32 上运行；PowerShell 入口未执行。不要将报告中人工观察视为机器测量。

## 自测

```powershell
python -B -m unittest discover -s hardware/tests/integration -p test_h11_guided.py -v
```

覆盖正常及故障顺序、未消费故障阻断、设备翻页未提交、配对串非法、报告不泄露凭证和拒绝覆盖。
