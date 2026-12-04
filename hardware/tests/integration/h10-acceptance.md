# H10-A 浏览器与媒体验收

从仓库根目录运行。使用 Python 3.12、后端开发依赖、Playwright、Chrome、OpenSSL、Node.js 和 npm。设备配对只在脚本创建的临时 SQLite 与回环 HTTPS 应用中启用。浏览器拒绝访问回环应用以外的地址，只为该应用临时生成的证书配置例外。脚本复用后端的合成身份和设备夹具，输出只包含状态、计数和测量值。

```powershell
python -m pip install -r backend/requirements-dev.txt playwright
npm --prefix frontend ci
Remove-Item Env:VITE_ZHIYA_DEVICE_PAIRING_UI -ErrorAction SilentlyContinue
npm --prefix frontend run build:public
python -B hardware/tests/integration/h10_browser_acceptance.py frontend/dist desktop --default-off
python -B hardware/tests/integration/h10_browser_acceptance.py frontend/dist mobile --default-off
$isolatedDist = Join-Path ([IO.Path]::GetTempPath()) ('zhiya-h10-' + [Guid]::NewGuid().ToString('N'))
$env:VITE_ZHIYA_DEVICE_PAIRING_UI = 'true'
try {
    npm --prefix frontend run build:public -- --outDir $isolatedDist
    python -B hardware/tests/integration/h10_browser_acceptance.py $isolatedDist desktop
    python -B hardware/tests/integration/h10_browser_acceptance.py $isolatedDist mobile
} finally {
    Remove-Item Env:VITE_ZHIYA_DEVICE_PAIRING_UI -ErrorAction SilentlyContinue
}
python -B hardware/tests/integration/h10_measure_media.py
```

Windows 上如果 OpenSSL 找不到默认配置，将本机有效的配置文件路径设为 `OPENSSL_CONF`。浏览器脚本可加 `--headed` 在独立 Chrome 窗口观察断言。

Linux CI 使用 `python -m playwright install --with-deps chromium` 安装 Playwright 管理的 Chromium，并在四个浏览器命令后加 `--browser-channel chromium`。组合迁移可在完整历史检出中运行 `python -B hardware/tests/integration/h10_check_database.py`。

- 默认构建检查两端的私有阅读页不显示配对入口。隔离构建检查公开串、短纹、签发丢响应及迟到响应、过期、领取、翻页、被动同步、撤销、页面与家庭账号切换。被动同步窗口验证浏览器只有读请求且模型和语音网关调用增量均为零。
- 移动端使用 Chrome 的 iPhone 13 参数。后台通过切换标签页检查 `document.hidden`，会话未收到系统可见性事件时，由浏览器脚本注入事件并在结果中标明。
- 媒体脚本在本机进程内沿 ASGI 请求路径测量 Assignment 和 JPEG 投影，每项采 12 次，输出中位数、最大耗时及响应体字节数。数据为固定随机种子生成的 3000×2000 JPEG。结果用于本机比较和排查，生产链路和实板时限需单独验收。
