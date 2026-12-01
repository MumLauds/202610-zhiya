# H12-PRE2 Mock HTTPS 媒体接入（Draft）

基线 `976cba1`。PRE2-01 增加 H08 可选响应头 gate；PRE2-02 新增独立适配器、白名单生成器和 opt-in HTTPS Lab。PRE2-03 增加独立构建开关、H08 单 owner 调度和阅读页接入。默认产品 UI、H05/H08 服务不变。所有新增测试待运行。

- 仅接受现有 `demo_mock_origin_allowed` 判定的私网 IPv4 HTTPS origin，必须提供测试 CA。禁止正式授权、任意 URL、重定向、HTTP fallback。
- 固件与 Lab 使用同一 `pack_media_https.py` 生成 featured 绘本页图及两种封面白名单，路径为 `/__h12_mock/v1/assets/{version}/{page}/{id}/{role}`。Lab 只查内存中的精确路径字典，不按请求路径读文件。
- H08 先检查头，再调用 H12 sink；仅 200、标准化后精确 image/jpeg、已知 1～65536 B；不接受 Transfer-Encoding 或非 identity Content-Encoding。原 JSON 32 KiB 上限不变。
- 期限为 H12 排队起 1500 ms，适配器用剩余预算；H08 stream 不自动重试。H12 校验 JPEG、解码、代次发布和租约仍由原组件负责。
- 适配器和 media_pre_worker_step 在 H08 唯一网络 owner 上运行，原 JSON 队列优先。LVGL 只提交当前页、轮询状态、持有像素租约，切换场景先取消，再清理对象、drop cache、释放租约。H06/H12 共用非阻塞解码 gate，H06 工作任务等待（不阻塞 LVGL），H12 owner 仅在 gate 空闲时推进；尚待验证组合资源与时序。
- 先只使用一像素槽，不做预加载；网络/音频排他协调与内存复测留 PRE2-03～06。

## 本地验证（待执行）

```powershell
python hardware/tests/media/test_media_https.py
python hardware/tests/network/test_network.py --idf D:/zhiya-h01-idf-proxy
python hardware/tools/pack_media_https.py --out <独立输出目录>
```

在可信测试 CA、同一私网 IP 和有效 SAN 的前提下，Lab 启动参数追加 `--h12-media`。默认 Lab 不提供媒体路由，且禁止无 TLS 启用。测试故障头仅在 Mock 路由使用 H12_MISSING、H12_SLOW、H12_BAD_MIME、H12_OVERSIZE、H12_TRUNCATED。设备默认不发送故障头。

正式 H12 仍为 BLOCKED_BY_BACKEND；真实授权、正式 URL、在线会话均未实现；Mock UI 代码已接线，屏幕显示未验收。

## PRE2-03 可选产品 UI 构建

在原 DEMO_COMBINED + ZHIYA_PRODUCT_UI=ON 的独立 build / sdkconfig 上增加 `-D ZHIYA_H12_MOCK_MEDIA=ON`，要求显式提供 H08 测试 CA。默认 OFF，主机产品预览不启用此宏。Lab 启动后串口 join，等 clock=SYNCED，再执行 `media https://私网IP:8766`，进入阅读页或翻页。仅内页走 HTTPS；书架和封面仍为 Flash，正文仍为本地 Mock 绘本，不表示在线会话。首次启用的 origin 固定至重启。media off 停止接受新媒体请求，下一次页面导航恢复本地图片；已经显示的公开 Mock 图片不会被当作私有数据。失败保留正文和占位，下一次导航可重新请求。单槽、不预加载。

H08 owner 每约20ms空闲轮询 H12，旧 JSON 任务可能占满 1500ms 排队预算，超时则占位，不重试。H06 和 H12 不并行使用 ROM 解码器。尚未完成网络/音频互斥、内存余量检查、实际构建和实板冒烟。保持 Draft。
