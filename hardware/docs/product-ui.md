# 知芽 4.3C 产品 UI · 界面规格

800×480 横屏，主触区 60–62 px。坐标以左上角为原点。首版从 H06 单本资源包加载《小狐狸的雨伞》，三本使用原有每组两本的分页约定。产品分支基于 ca4551ce75d313a66820b78057563e722df531fb，包含 2e4bb9f 的 sys_evt 修复。

2026-12-01 使用提交 `86c2d27` 构建的 `DEMO_PRODUCT_UI` 镜像完成一轮实板验收，结果与证据限制见文末“实板验收结果”。

## 页面草图

```text
  通用         [知芽]  [页面标题]                         [DEMO]
  启动         [知芽绘本共读 / 网络 / 本地资源]           [芽芽]
               [设备状态]                              [进入本地演示]
  首页         [当前绘本封面]          [继续阅读 / 本地绘本说明]
               [我的绘本]             [设备状态]       [开始／继续阅读]
  单本书架     [真实封面]              [书名 / 年龄 / 页数 / 详情]
               [返回首页]               [上一组] [组数] [下一组]
  详情         [真实封面]              [书名 / 年龄 / 简介 / 页数]
               [回书架]                                [开始阅读]
  阅读         [真实插画 / 缺图提示]   [故事文字 / 分段切换]
               [回书架] [上一页] [下一页] [页码] [录音] [结束]
  语音         阅读页覆盖一张操作卡，内容随录音／回放状态原地更新
  结束         [读完了 / 本次已完成页数]
               [回书架]                                [再读一遍]
  设备状态     [网络状态 / 串口配网提示] [音量与步进 / 家长绑定说明入口]
  家长绑定     [设备绑定尚未开放 / 请家长帮助]
               [返回]
```

## 横屏与资源

- 统一顶部 58 px。内容留边 24 px，底栏位于 y=410。阅读正文为 24 px、36 px 行距，长文沿用六行分段。左侧真实内页居中等比显示，右侧文字独立显示，图片不可用时保留正文和全部可用导航。
- 视觉来源为 H04 和项目 Figma 生成插件。主色 forest `#214739`、sage `#DDE8D6`、cream `#F8F3E8`、paper `#FFFDF7`、gold `#E4B94E`、ink `#2B342C`，次要文本按 H04 使用 `#61685C`。在线 Figma 预览地址无法通过工具访问。使用仓库 `frontend/public/assets/mascot/yaya-reader.webp` 的透明芽芽，按本机 `D:/学习/软工其他/logo/知芽-人设图.png` 与 `芽芽-人设图.png` 核对角色外观。绘本封面和内页使用 H06 原资源。
- 底部“回书架”保留这一轮开机的阅读位置，回到首页后可继续。真正换页、离开阅读或取消会变更音频代次；同页打开录音面板不触发录音。最后一页提供完成动作；提前结束需触摸确认。
- 设备页采用现有安全音量范围，应用由音频拥有者完成。现有 BSP 仅提供背光开关，所以本版不显示亮度控制。网络状态切换不影响本地绘本操作；Wi‑Fi 配置沿用串口。页面内不收集凭证，绑定页只显示功能状态。
- 主机预览使用真实 LVGL、H06 资源和阅读状态机，设备接口使用模拟状态。固件通过原组合音频拥有者使用 H07 真实录音和本地回放。窗口标题和每张截图都会标注“主机预览”。录音提示明确指出主机语音模拟，并显示语音识别与 AI 问答未接入。

[项目 Figma 设计](https://www.figma.com/design/cjSoo0RkFSTaBbJiwNXs8D/)


## 固件构建

产品入口为 `DEMO_COMBINED` 加 `ZHIYA_PRODUCT_UI=ON`，构建脚本将产物放入独立的 `DEMO_PRODUCT_UI` 目录。产品和原组合模式均为单本。H02、H06 单本／三本、H07、H08 和原组合模式沿用各自入口。每个模式使用新的 build 和 sdkconfig。板载驱动、默认音量 20、ADC／DAC 增益、4 MiB factory 分区和 H08 认证沿用集成基线。

在仓库根目录、激活 ESP-IDF v5.5.5 的 PowerShell 中执行。测试 CA 使用私网 H08 Mock 的公开 PEM。

```powershell
$publicCa = (Resolve-Path -LiteralPath 'D:/path/to/local-mock/ca.pem').Path
$out = Join-Path $env:TEMP ('zhiya-product-' + [Guid]::NewGuid().ToString('N').Substring(0, 8))
& ./hardware/tools/build-integration.ps1 -Mode DEMO_PRODUCT_UI,DEMO_COMBINED,H02 -Out $out -DemoCa $publicCa
```

构建脚本从 Git 提交提取源码并记录镜像、ELF、烧录参数、配置、版本、校验结果和 SHA-256。先检查 `DEMO_PRODUCT_UI/artifacts.txt`。如有已通过实板的 H02 回退镜像，保留同一轮构建的引导程序、分区表、应用、ELF 和烧录参数。

## 主机复验

以下用例在 Windows 上运行。使用 MinGW GCC、托管的 LVGL 9.2.0 和带 Pillow 的 Python。预览为 800×480，可用鼠标点击或拖动。F2 循环切换模拟网络状态，F3 切换后续媒体请求是否成功，F4 让下一次模拟录音失败。

```powershell
$cc = (Get-Command gcc).Source
$lvgl = (Resolve-Path -LiteralPath './hardware/firmware/managed_components/lvgl__lvgl').Path
$hostOut = Join-Path $env:TEMP ('zhiya-product-preview-' + [Guid]::NewGuid().ToString('N').Substring(0, 8))
foreach ($books in 1,3) {
    $assets = Join-Path $hostOut "art-$books"
    $preview = Join-Path $hostOut "host-$books"
    python hardware/tools/prepare_product_ui.py --books $books --out $assets
    if ($LASTEXITCODE -ne 0) { throw 'Host asset preparation failed' }
    python hardware/tests/product_ui/build_preview.py --cc $cc --lvgl $lvgl --assets $assets --out $preview --capture "$preview/screens"
    if ($LASTEXITCODE -ne 0) { throw 'Host preview test failed' }
}
python hardware/tests/product_ui/test_audio_adapter.py --cc $cc
& "$hostOut/host-1/zhiya-preview.exe" "$hostOut/art-1"
```

字库使用 Noto Sans SC Medium 的 24 px、36 px 两个 2 bpp 子集。准备脚本检查三本 H06 和产品 UI 字形。可用 `--converter` 指定 `lv_font_conv@1.5.3` 的 JavaScript 入口，用 `--ttf` 指定完整覆盖所需字形的本地字体。正常固件构建直接使用提交中的字库。许可见 `firmware/main/OFL-NotoSansSC.txt`。欢迎页芽芽为 212×248 的 RGB565，105,152 B，随只读镜像保存。正文继续使用 H06 原字库。

## 最小实板验收

准备确认的 COM 端口，使用同一次构建的 `flash_args` 和 ELF。主动录放请用经同意的成人声音。

```powershell
$case = Join-Path $out 'DEMO_PRODUCT_UI'
$port = 'COM待确认'
Push-Location -LiteralPath "$case/build"
try {
    python -m esptool --chip esp32s3 --port $port write_flash '@flash_args'
    if ($LASTEXITCODE -ne 0) { throw 'Flash failed' }
} finally {
    Pop-Location
}
Push-Location -LiteralPath "$case/src/hardware/firmware"
try {
    idf.py -B "$case/build" -D "SDKCONFIG=$case/sdkconfig" -p $port monitor
} finally {
    Pop-Location
}
```

| 顺序 | 操作 | 通过条件 | 状态 |
| --- | --- | --- | --- |
| 1 | 冷启动 | 欢迎页、触摸、DEMO 标签和离线入口可用 | PASS |
| 2 | 断开 Wi‑Fi 冷启动并全程离线阅读 | 断网下进入并读完六页 | NOT_TESTED |
| 3 | 首页→我的绘本→详情→阅读 | 真实封面、等比内页、中文和首尾边界正确 | PASS |
| 4 | 六页读完并再读 | 再读从第 1 页开始 | PASS |
| 5 | 主动录制超过半秒并回放 | 能录放，近距离人声可闻 | PASS（负责人反馈） |
| 6 | 回放中取消并翻页 | 旧音频停止，页面录音状态清空 | PASS（负责人反馈） |
| 7 | 中途回书架后从首页继续 | 继续阅读回到离开前的页 | NOT_TESTED |
| 8 | 串口 `status` 资源采样 | PSRAM、internal、DMA 最低余量、最大空闲块及任务栈 | PASS |
| 9 | 可信 HTTPS 书架请求 | 200 OK、20 本 DTO | PASS |
| 10 | 网络变化期间本地阅读协同 | 断网/恢复时阅读不受影响 | NOT_TESTED |
| 11 | 错证书与异常断网 | 证书拒绝、断线恢复 | NOT_TESTED |
| 12 | 阅读小结专项 | 完成页数、再读入口 | NOT_TESTED |
| 13 | 长时运行 | 本轮省略 | SKIP |
| 14 | 真实设备绑定 | 绑定流程与权限 | BLOCKED_BY_BACKEND |

串口任务发布网络状态，LVGL 只读快照。触摸音频命令进入原组合固件的有界队列，由同一个音频任务调用 H07。翻页、离开、取消会递增上下文，音频任务丢弃旧命令，停止并释放旧录放。网络认证与证书沿用 H08 私网 Mock 的约束。正式绑定和正式在线会话待 H09/H10 关口。

## 实板验收结果

2026-12-01，板卡 ESP32-S3-Touch-LCD-4.3C N16R8，ESP-IDF v5.5.5。源码 `86c2d27bcf5a1a15a6065774b0ab17dc70900a20`，构建目录 `D:\zhiya-hardware-workspace\temp\product-86c2d27\DEMO_PRODUCT_UI\build`，应用 1,758,496 B，BIN SHA-256 `0d31383233dbe4ff88980d5e6f95f297bc8d34e6fe15947c372768211a0d2fbc`，ELF SHA-256 `e0e3f12cbe1c1627a5ef75a30650b66ed6a7980997546214bd0de24bd8277357`，启动 ELF 前缀 `e0e3f12cb` 与核对值一致。上述 BIN/ELF 哈希为构建报告值与本机事后重算一致；烧录前完整哈希核对输出未提供。配置含 `sys_evt` 4096 B、栈溢出 canary、mbedTLS 外部内存分配与时间校验、产品 UI 开关、H08 测试 CA 和 4 MiB factory 分区。

| 项目 | 结果 | 数据 |
| --- | --- | --- |
| 启动、首页、中文字体、封面与图文 | PASS | 现场显示正常 |
| 六页完整阅读及重复阅读 | PASS | 完成两轮 |
| 触摸录放、翻页停止播放、设备状态与绑定入口 | PASS | 负责人现场反馈；绑定页为占位 |
| 阅读小结、联网状态实时显示、请求期间翻页 | NOT_TESTED | 未单独确认 |
| 真实绑定 | BLOCKED_BY_BACKEND | 依赖 H09/H10 |

- 阅读性能：JPEG 解码约 162–187 ms，页面图片就绪 241 ms，JPEG 工作任务剩余栈 1,064 B。
- 两轮阅读结束：PSRAM 7,616,636 B，内部堆 151,723 B，DMA 堆 143,935 B。
- HTTPS：Wi‑Fi `ESP_OK`、SNTP `SYNCED`、书架 200 OK、16,398 B、1,415 ms、attempts=1、tls=0、`cert_flags=0x0`，DTO 20 本；`sys_evt` 最小剩余栈 1,608 B，网络任务剩余栈 2,288 B。请求结束后 PSRAM 7,616,520 B、内部堆 82,947 B、DMA 堆 75,195 B；历史最低 PSRAM 7,374,968 B、内部堆 29,388 B、DMA 堆 21,600 B。未观察到异常重启或内存分配失败。以上仅证明可信 HTTPS 请求与 DTO 解析成功，未证明网络变化期间阅读协同。

证据限制：触摸录放及部分界面依据负责人现场反馈，未保留完整串口日志；联网状态实时显示、请求期间翻页和网络变化期间阅读协同未单独确认；阅读小结未单独确认；未提供烧录前完整 BIN/ELF 哈希核对输出；长期压力未做。P1/P2 问题登记见[阶段性实板验收报告](hardware-board-acceptance.md)。
