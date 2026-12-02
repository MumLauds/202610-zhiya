# H11 隔离联调与开发板交接

本模式使用 H09-A 的配对、Assignment、纯翻页和撤销合同。候选分支从 `integration/hw-demo` 同步了已合并的 H12-PRE2 `506caccd49efa98fdfbf019602639346e32de5b1`，并包含 H11-PRE #144 的修复 `7715c91a9e04cdd976c198560152fadb80d0d608`。后端隔离工作树验证使用 #141 `3e4029d591d38d151e18d8d7ce12d6d56196c370`。#138 已进 main，#139–#141 待后端评审。空正文兼容缺陷及同 revision 媒体引用边界见 [H11-PRE 审查记录](h11-reading-sync-predevelopment.md)。

## 回环验证

在候选仓库根目录准备 MinGW GCC、ESP-IDF 5.5.5 和 OpenSSL。先在独立的 #141 工作树环境安装 `backend/requirements-dev.txt`。以下命令使用该环境里的 Python 运行隔离应用，`$scratch` 是仓库外空目录。

```powershell
python -B hardware/tests/session/test_session.py --cc $gcc --idf $env:IDF_PATH
python -B hardware/tests/session/test_session.py --cc $gcc --idf $env:IDF_PATH --wire-library "$scratch/h11_wire.dll"
& $backendPython -B hardware/tests/integration/h11_loopback.py --backend $backendRoot --wire-library "$scratch/h11_wire.dll"
python -B hardware/tests/network/test_network.py --cc $gcc --idf $env:IDF_PATH
python -B hardware/tests/integration/test_modes.py
```

回环脚本使用临时 SQLite、独立 CA 与 IP SAN 测试证书、H10-A 隔离应用工厂及合成家长和绘本夹具。退出关闭监听并删除临时库、私钥和合成媒体。脚本验证系统根证书会拒绝测试端点，使用生成的 CA 才能建立连接。签发、领取、双向页面同步、201/200、409、同访页 JPEG、旧页 404 及撤销后的 401 走真实 HTTPS。实际领取和 Assignment 报文交给编译后的固件 C 解码器。断线、旧代次、冲突快照、504、原键原体恢复、限流和隐私截止由可控时钟的宿主测试覆盖。

## 私网实板步骤

在一个可交互的私有终端启动家长测试控制台及隔离后端。把 `$ip` 设为开发电脑所在隔离网络的 RFC1918 IPv4，`$ca` 设为仓库外尚未存在的 PEM 文件。保持终端运行，在屏幕出现配对串后再开始确认。测试签发要求夹具家长的五分钟近期认证，准备固件后可重启环境并使用新生成的公有 CA 重新构建。

```powershell
& $backendPython -B hardware/tests/integration/h11_loopback.py --backend $backendRoot --serve --console --lan $ip --port 8443 --ca-out $ca
```

在 ESP-IDF 终端从 `hardware/firmware` 构建。使用独立 build 及 sdkconfig。Windows 工作路径含非 ASCII 字符时，可从候选提交归档整个 `hardware/` 到短 ASCII 路径，复用 LVGL 9.2.0 托管依赖。

```powershell
idf.py -B $build -D "SDKCONFIG=$sdkconfig" -D IDF_TARGET=esp32s3 -D ZHIYA_MODE=DEMO_COMBINED -D ZHIYA_PRODUCT_UI=ON -D ZHIYA_H11_ONLINE=ON -D "ZHIYA_H11_LAB_ORIGIN=https://${ip}:8443" -D "ZHIYA_H08_DEMO_CA=$ca" build
idf.py -B $build -p $port flash
idf.py -B $build -p $port monitor
```

1. 在关闭本地回显的串口输入 `join` 并完成 Wi-Fi 设置。待 `status` 显示时钟已同步，从本地首页进入“在线阅读”。在家长测试控制台输入公开配对串并核对短纹。
2. 家长在该专用终端观察一次性码，在设备串口输入 `claim` 加八位码。测试时关闭终端录制。设备显示当前页和正文后，用“下一页”验证写回和随后的 Assignment。家长控制台的 Enter 操作撤销授权，再等待确认设备隐藏。
3. 测试撤销、断网、TLS 失败和网络 owner 阻塞。记录最后一次通过校验的 Assignment 发起时间，以实际物理屏幕为准测量 8 秒内正文清除。核对旧响应不能重绘、媒体保持占位、停录停播，并用 `h11stack` 记录最大正文和错误响应下协调任务栈低水位。
4. “返回首页”会清除设备内存授权并恢复本地阅读。家长控制台完成撤销后按 Enter 停止环境，或按 Ctrl+C 清理。若需恢复默认离线固件，使用独立的正常产品模式构建目录和 sdkconfig，省略 `ZHIYA_H11_ONLINE`，由负责人重新烧录。

线上正文只来自当前有效 Assignment。在线页面使用独立可见性计时，并预留 100 ms 给 UI 刷新。物理屏幕时间和 H07 释放时长仍需实板测量。固件的 H11 媒体 transport 已有允许列表和 64 KiB 安全上限。在线页面显示占位，H12 私有媒体下载、解码租约和发布尚待接入及内存预算验证。本地及 H12 Mock 模式继续使用各自原有期限。
