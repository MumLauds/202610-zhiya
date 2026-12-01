# H12-PRE 有界图片媒体预开发

H12-PRE 给知芽 ESP32-S3 硬件提供独立的 Mock 封面和页图加载组件。本轮在 `integration/hw-demo` 的 `ca4551ce75d313a66820b78057563e722df531fb` 上开发。该提交含 H06 构建和 H08 网络修复，并已同步当时的 `main` `267e2006f2c6aaedc0af9e5ee42275557a11c67b`。Draft PR 以集成分支为目标。

## Mock 素材及访问边界

- [公开接口](../firmware/media_player/include/media_pre.h)接收本地白名单键 `(storyVersionId, pageNumber, mockAssetId, role)`。封面用页码 0，并区分详情封面和缩略图。空引用传 `NULL`，立即得到占位。未匹配的键、无效用途或尺寸在调用传输前失败。显示目标参与缓存匹配。
- [诊断打包器](../tools/pack_media_pre.py)复用 H06 的 H05 fixture 选择和 H03 JPEG 校验。封面按书目、版本和用途核对，页图按书目及 `(storyVersionId, pageNumber)` 核对，并检查路径、SHA-256、大小和实际编码。打包按实际文件字节数限制为 64 KiB，同时检查 TJpgDec 支持的采样、分量、量化表、Huffman 表、单扫描和文件结束标记。H03/H05 原生清单中的 40 张封面和 104 页均通过独立校验。诊断包只取版本 2 的两张页图和两种封面，主机测试另取版本 3 第 1 页。
- 已实现的传输是诊断 Flash 素材和主机替身。调用者只能收到已匹配的素材记录。接口没有 URL、任意媒体键、Cookie 或令牌入参。正式 `coverRef`、`imageRef` 保持未接入，Mock 键只从本地资源记录投影。替身支持分块、错误和取消，网络适配待用户确认本地 Mock origin 后由硬件会话接入。
- [H08](h08-network-design.md)已经提供 `DEVICE_STREAM_RESPONSE`、独立 `stream_limit` 和取消回调。接入前需要协调一个响应头回调，在 body 回调前传入 HTTP 状态、归一后的 MIME 和已知 Content-Length。随后用 sink 的 `check` 传递剩余时限，`stream_limit` 设为 64 KiB。使用固定私有 origin、固定白名单路径、GET 和零自动重试。HTTPS 使用有效测试 CA、校验证书链和 SAN 主机名或 IP。保持 H08 的重定向拒绝和 32 KiB JSON 上限。

## 解码与上限

收到 HTTP 200、精确的 `image/jpeg` 和已知正长度后，才分配压缩缓冲。分块写入受声明长度和 64 KiB 上限共同约束。失败响应、中断、多收或少收字节均释放临时缓冲，返回占位状态。H03 当前的最大压缩图为 39,543 B。

仅支持 8 位、三分量、单个交错扫描的 SOF0 Baseline JPEG，采样支持 4:4:4、4:2:2 和 4:2:0。预检核对结构、结束标记与清单尺寸，尺寸最多 400×300。分配前检查乘法边界。固件复用 H06 的 ESP32-S3 ROM TJpgDec，主机测试运行 LVGL 9.2.0 随附的真解码器。只接受 `jd_prepare`、尺寸复核与 `jd_decomp` 均成功且写满输出的结果。JPEG 渐进编码、PNG、WebP 和其他超出支持范围的格式显示占位。

解码块直接采样到本机字节序 RGB565。目标等比内接且不放大。400×300 详情图在 240×168 框内输出 224×168，400×300 页图在 456×342 框内仍输出 400×300。213×160 缩略图在 176×132 框内输出 175×132。调用者居中摆放图像，正文布局独立。

| 部分 | 上限与推导 |
| --- | --- |
| 解码像素，PSRAM | 最大 400×300×2 = 240,000 B/槽。单槽模式仅目标图，共 240,000 B。两槽模式保留当前、可选下一页或待解除租约的旧图，总计 480,000 B。 |
| 压缩缓冲，PSRAM | 单个任务仅一份，最大 65,536 B。当前图加压缩峰值 305,536 B，两帧加压缩峰值 545,536 B。 |
| 解码工作区，内部堆 | 单次 8,192 B，释放工作区后才发布结果。诊断另有 4,096 B 工作任务栈，以及任务和控制块开销。 |
| 传输 | Flash 诊断每次传递最多 1,024 B 源切片，直接复制到受限缓冲。未来 H08 I/O、DNS、TLS 堆或状态机单独测量，本轮没有新增网络缓冲。 |
| 屏幕及其他模块 | H02 的 800×480 RGB565 扫描缓冲为 768,000 B，另有绘制与 DMA 缓冲。H07 录音和 H08 TLS 另计。组合并发峰值、碎片和 CPU 占用待上板复核。 |

PSRAM 分配不足会失败。配置可只启用一槽，或用两槽并选择不预载。下一页失败时，当前已显示的图仍有效。两槽都被屏幕租约持有时，新请求返回内存不足，释放旧画面后可显式重试。本轮缓存只在 RAM，生命周期结束后释放。

## 产品 UI 对接

- UI 任务提交当前图和可选后继页，用 `media_pre_status` 在 LVGL timer 上轮询。加载、空引用和失败均可显示固定占位，同时照常绘制页文字和操作控件。
- 工作任务由调用方拥有。用任务通知唤醒，串行调用 `media_pre_worker_step` 直到暂无任务。当前请求先于预载。同一请求从排队开始的期限为 1,500 ms，流回调和解码块都检查取消和超时。新页或 `media_pre_clear` 推进代次。发布前在同一短锁内复核代次和单调时钟，达到 1,500 ms 的结果不会进入画面或缓存。锁内只读取时钟和更新状态。
- `media_pre_acquire` 给当前图一个像素租约。保留 LVGL 描述符和租约，先换下图片对象的源或删除对象，并清除 LVGL 图片缓存，然后释放租约和复用描述符。退出阅读时调用 `media_pre_clear`，回收无租约的像素。销毁组件前先结束工作任务，解除所有租约。

下例在同一个 LVGL 任务执行，`placeholder` 是页面的本地占位描述符。调用者用显式后继页码决定是否调用 `media_pre_prefetch_next`。返回 `true` 表示新排队一次，已有缓存、同请求正在排队或执行、条件不满足时均返回 `false`。失败后可显式重发同一请求。工作任务不会自动重试，UI 应在切页或明确请求重试时调用。

```c
static media_pre_image_t shown;
static lv_image_dsc_t picture;

/* On a page change, after setting the page text independently. */
lv_image_set_src(image, &placeholder);
if (shown.lease) {
    lv_image_cache_drop(&picture);
    media_pre_release(media, &shown);
}
media_pre_show(media, mock_page_key_or_null, 456, 342);

/* On a later LVGL timer tick. */
if (media_pre_status(media).state == MEDIA_PRE_READY &&
    media_pre_acquire(media, &shown)) {
    picture = (lv_image_dsc_t){
        .header = {.magic = LV_IMAGE_HEADER_MAGIC, .cf = LV_COLOR_FORMAT_RGB565,
                   .w = shown.width, .h = shown.height, .stride = shown.width * 2},
        .data = (const uint8_t *)shown.pixels,
        .data_size = (uint32_t)shown.width * shown.height * 2,
    };
    lv_image_set_src(image, &picture);
    lv_obj_center(image);
}
```

待共享集成评审后，由硬件会话在适用模式显式引入 `hardware/firmware/media_player`，并把图片描述符和工作任务接到产品 UI 所有者。当前只有独立诊断项目发现该组件。H02、H06 单本、H06 三本、H07、H08_DIAG 和 DEMO_COMBINED 的共享入口无需改动。

## 验证与构建

从仓库根目录运行以下命令，`$cmake` 指向 SDK 工具链里的 CMake。本次定向修复以 `8911c427308d7d5dbd294e23524f826ecd6d072a` 为基线，重新执行 H12-PRE 主机、H06 打包和独立诊断构建。其余回归结果来自基线验证。工具使用 ESP-IDF v5.5.5、H06 固定的 LVGL 9.2.0、MinGW GCC 和现有 Pillow。固件构建时在 SDK Python 环境安装 `hardware/tools/requirements.txt`。主机测试应能找到 H06 的 LVGL，或通过 `--lvgl` 传入同版目录。

```powershell
python hardware/tests/media/test_media.py
python -m unittest discover -s hardware/tests/reader -p test_reader.py -v
python -m unittest discover -s hardware/tests/assets -v
python hardware/tools/validate_assets.py
python hardware/tools/validate_page_assets.py
python hardware/tests/mock/test_mock.py
python hardware/tests/reader/test_reader.py --jobs 8
python hardware/tests/reader/test_reader.py --combined --jobs 8
python hardware/tests/network/test_network.py --idf D:/zhiya-h01-idf-proxy
python hardware/tests/integration/test_modes.py --cmake $cmake
python hardware/tests/integration/test_boot.py
python hardware/tests/integration/test_demo.py
python hardware/tests/board/test_touch.py --jobs 8
$buildRoot = Join-Path $env:TEMP "zhiya-h12-media-pre"
idf.py -C hardware/firmware/diagnostics/h12 -B "$buildRoot/build" -D "SDKCONFIG=$buildRoot/sdkconfig" -D PROJECT_VER=h12-pre build
```

| 检查 | 结果 |
| --- | --- |
| H12-PRE 主机 | PASS，5 项打包测试及 5 组 C 回归。新增覆盖 64 KiB 字节边界、解码器输入兼容性、预加载去重和显式重试、1499/1500/1501 ms 发布边界及预加载超时丢弃。 |
| H06 打包 | PASS，重跑 7 项，覆盖共享校验器的默认调用。 |
| H03 及清单 | PASS，52 项测试。40 张封面及 104 张内页逐一核验，零错误及警告。 |
| H05、H06、H08 | PASS，H05 43 项，H06 普通与组合运行分别通过 7 项打包检查、reader core 和 LVGL 测试，H08 7 项含 HTTP/TLS 及 Wi-Fi。 |
| 模式、启动、组合 Mock 及触摸 | PASS，9 项模式参数检查，另通过启动、组合 Mock 和 H02 触摸主机回归。 |
| H12-PRE ESP32-S3 串口诊断 | BUILD PASS。镜像 275,712 B，校验和与镜像内部哈希有效，沿用 4 MiB factory 分区。 |

本机构建目录为 `D:/zhiya-hardware-workspace/temp/h12-media-pre-fix-20261201/build`。`zhiya_h12_media_pre.bin` 的 SHA-256 为 `bb258d3c1b1a36b00a026943d31b92ef13a955f0a1ab5b88ee38e2a03aa068e6`。

诊断仅驱动 Flash 替身和串口输出。2026-12-01 已用提交 `6569649` 的镜像完成一次串口诊断实板验收，核心解码、等比缩放、缺图占位、加载期间取消、资源释放和 PSRAM 通过；屏幕图片显示、真实 HTTPS 图片、产品 UI 接入和组合负载仍为 `NOT_TESTED`。证据与限制见[阶段性实板验收报告](hardware-board-acceptance.md)。

## 实板验收（2026-12-01，Flash Mock 串口诊断）

板卡 ESP32-S3-Touch-LCD-4.3C N16R8，ESP-IDF v5.5.5，4 MiB factory 分区。源码为提交 `6569649715c39e5ad78cc0390bd74106dd550ce6`，构建目录 `D:\zhiya-hardware-workspace\temp\h12-media-pre-fix-20261201\build`。应用 `zhiya_h12_media_pre.bin` 为 275,712 B，SHA-256 `bb258d3c1b1a36b00a026943d31b92ef13a955f0a1ab5b88ee38e2a03aa068e6`；ELF SHA-256 为 `0aa2b95925671f3f71113b59208b5d8fd293f78c3f7110e0a3601f7134974dcd`，启动 ELF 前缀 `0aa2b9592` 与核对值一致。`esptool image_info` 显示 `Checksum: 42 (valid)`、`Validation Hash: ... (valid)`，Flash 写入校验全部通过。

```text
page=1 RGB565=400x300 checksum=5ec2b259
page=2 RGB565=176x132 checksum=996fb3f0
JPEG worker stack_free=2832
H12-PRE PASS first=1 missing=1 cancel_in_flight=1 second=1 released=1 psram=1 largest=8257536
```

| 项目 | 结果 | 说明 |
| --- | --- | --- |
| 第一页 JPEG 解码 | PASS | 400×300，校验和 `5ec2b259` |
| 第二页 JPEG 解码及等比缩放 | PASS | 176×132，校验和 `996fb3f0` |
| 缺图占位 | PASS | `missing=1` |
| 加载期间取消 | PASS | `cancel_in_flight=1` |
| 图片资源释放 | PASS | `released=1`，PSRAM 恢复 |
| PSRAM 初始化 | PASS | 最大可分配块 8,257,536 B |
| JPEG 任务栈 | 正常 | 剩余 2,832 B |
| 实际屏幕图片显示 | NOT_TESTED | 本轮只有串口诊断 |
| 真实 HTTPS 图片下载 | NOT_TESTED | 网络适配未接入 |
| 产品 UI 接入 | 未完成 | 仅独立诊断工程引用该组件 |
| 组合负载 | NOT_TESTED | 未与音频、网络并发验证 |
| 正式设备媒体权限 | BLOCKED_BY_BACKEND | 依赖 H09/H10 与 API-024 评审 |

证据限制：本轮为独立 Flash Mock 串口诊断，未提供烧录前完整 BIN/ELF 哈希核对输出；屏幕显示和真实传输不能据此判定通过。

## 正式 H12 仍待后端

`main` 的 [API-024](../../docs/design/api-contract.md) 已实现 Web 受控图片。它从身份上下文和版本判定访问权，使用 `private, no-store`，可返回 JPEG、PNG、WebP 或 WebP 派生图。[H09/H10 草案](https://github.com/MumLauds/202610-zhiya/blob/86de3770f0f9dc27f4e2989bcdef94c7f7cb077b/hardware/docs/h09-h10-handoff.md) 的设备专用鉴权、当前页媒体权限、跨会话拒绝和撤销验收仍为 `BLOCKED_BY_BACKEND`。正式 H12 需要审定设备凭证、媒体格式协商、私有图生命周期和权限撤销后的隐藏时限。届时按审定契约单独实现。
