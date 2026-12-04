# 知芽 Android 答辩封装版

独立 WebView 壳，入口 https://m.zhiyahuiben.xyz/；应用名知芽，包名 com.zhiya.reader。仅为联网答辩演示，不是正式商店发行。图标为用户选定的芽芽读书插画缩小后的 JPEG（128×128）；后续正式版补高清自适应图标。前端、后端、硬件和生产部署均不修改。

## 构建
JDK 17、Gradle 8.9、Android SDK 35、AGP 8.7.3；最低 Android 7.0。targetSdk 34 是临时侧载选择，正式发行需另行更新并测试系统栏。没有提交 Gradle wrapper 二进制；使用已安装的 Gradle 或 GitHub Actions。仓库根目录：

    gradle -p android --no-daemon :app:assembleDebug

产物 android/app/build/outputs/apk/debug/app-debug.apk。独立 Android demo APK 工作流在 feat/android-app 的相关 push 构建；Actions 的 Zhiya-Demo-APK artifact 内含 APK 及 SHA256SUMS.txt。debug 签名仅供答辩；不同机器/CI 的 debug 签名可能不一致，更新前确认签名，勿随意卸载含重要本地数据的应用。

## 设计边界
只允许 m.zhiyahuiben.xyz 与 zhiyahuiben.xyz 的 HTTPS 标准端口站内导航；外部 HTTPS 用户点击需确认并交系统浏览器。不忽略 TLS 错误、不允许明文或混合内容、不注入 JS bridge、不保存明文账号凭证、不放宽服务端 Cookie/CSRF。麦克风仅为同源可信页面申请，拒绝摄像头及其他 WebView 权限。系统选择器只选图像且返回 content URI，不直接暴露文件路径。录音、文件上传、WebView 登录与音频播放必须真机验证；网络异常回首页而不是自动重放写入。无离线业务、自动更新、正式签名、通知或原生摄像头；后台媒体行为及跨域登录需专项验证。

## 验收（未执行项不能视为通过）
1. 安装 APK，确认芽芽图标、启动、系统栏/键盘和返回键。
2. 使用测试家长账号登录，选儿童档案、选书、翻页、回看，发送文字问题，结束阅读并查看小结。
3. 首次录音允许权限、拒绝权限、取消及切页；实际录音确认转写、朗读/TTS 播放，检查退后台后录音是否停止，验证权限撤销。
4. 头像等图像选择/上传（可取消）；断网重开、登录失效、外链确认、证书异常不绕过。
5. 正式服务器不修改配置，不为演示绕过权限。未测试或失败的能力如实记录。答辩备选为直接打开移动网站。

当前网页端初稿未在 Android SDK 或手机上实际运行；以独立 Actions 构建和真机记录为准。
