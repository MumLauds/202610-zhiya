# 知芽交互音效试听

仓库根目录运行 `npm --prefix frontend ci`，再用 `npm --prefix frontend run dev -- --host localhost --port 5191 --strictPort` 启动，打开 `http://localhost:5191/dev/ui-sound-audition/index.html`。本页在 Vite 开发服务器上运行，无需登录或启动后端。

先用相同音量听每组 A/B，再用两套声音各跑一遍连点、翻页、导航切换、档案保存与切换、朗读和芽芽回复场景。朗读和芽芽回复场景使用仓库「小狐狸的雨伞」示例语音，音效在语音期间按当前正式设置乘以 0.3。两个场景的语音仅用于试听混音。

体验者可分别记录自然度、绘本主题契合度、点击与选择的辨识度、连续听的舒适度和对语音的影响，各自标记拟选素材并导出记录。已确认的五段正式音效见 [正式素材许可](../../public/audio/ui/LICENSE.md)。

各候选录音的来源、CC0 许可、裁剪和处理记录见 [试听素材许可](LICENSE.md)。

## 设计参考

- Pok Pok 强调手工录制的轻柔声音和低刺激体验。这轮用纸张、木头和风铃打底，并安排低音量连用测试。[Pok Pok FAQ](https://playpokpok.com/faqs/)
- Toca TV 的声音设计展示了为特定玩法建立声音个性的做法。这轮单独比较普通点击、保存和芽芽提示是否好辨认。[Toca TV 声音设计](https://valencamacho.com/tocatv)
- Sago Mini Town 将自制声音与场景和交互绑定。这轮用同一类自然材质维持绘本氛围，并用不同片段对应不同反馈。[Sago Mini Town](https://sagomini.com/apps/town/)
