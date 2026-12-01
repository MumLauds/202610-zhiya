# H12-PRE2 Mock HTTPS 媒体接入（Draft）

基线 `976cba1`。PRE2-01 增加 H08 可选响应头 gate；PRE2-02 新增独立适配器、白名单生成器和 opt-in HTTPS Lab。尚未接入产品 UI，也未改变现有构建模式或默认 H05/H08 服务。所有新增测试待运行。

- 仅接受现有 `demo_mock_origin_allowed` 判定的私网 IPv4 HTTPS origin，必须提供测试 CA。禁止正式授权、任意 URL、重定向、HTTP fallback。
- 固件与 Lab 使用同一 `pack_media_https.py` 生成 featured 绘本页图及两种封面白名单，路径为 `/__h12_mock/v1/assets/{version}/{page}/{id}/{role}`。Lab 只查内存中的精确路径字典，不按请求路径读文件。
- H08 先检查头，再调用 H12 sink；仅 200、标准化后精确 image/jpeg、已知 1～65536 B；不接受 Transfer-Encoding 或非 identity Content-Encoding。原 JSON 32 KiB 上限不变。
- 期限为 H12 排队起 1500 ms，适配器用剩余预算；H08 stream 不自动重试。H12 校验 JPEG、解码、代次发布和租约仍由原组件负责。
- 适配器必须在 H08 唯一网络 owner 上执行。后续 UI 集成须设计同步 worker/owner 桥及取消生命周期，不能直接在 LVGL 或第二网络任务调用 device_request。目前不加入 CMake，避免未接线的功能改变已验收镜像。
- 先只使用一像素槽，不做预加载；网络/音频排他协调与内存复测留 PRE2-03～06。

## 本地验证（待执行）

```powershell
python hardware/tests/media/test_media_https.py
python hardware/tests/network/test_network.py --idf D:/zhiya-h01-idf-proxy
python hardware/tools/pack_media_https.py --out <独立输出目录>
```

在可信测试 CA、同一私网 IP 和有效 SAN 的前提下，Lab 启动参数追加 `--h12-media`。默认 Lab 不提供媒体路由，且禁止无 TLS 启用。测试故障头仅在 Mock 路由使用 H12_MISSING、H12_SLOW、H12_BAD_MIME、H12_OVERSIZE、H12_TRUNCATED。设备默认不发送故障头。

正式 H12 仍为 BLOCKED_BY_BACKEND；真实授权、正式 URL、在线会话及 UI 显示均未实现。
