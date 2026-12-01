# 知芽双端组件规范

桌面与移动入口都载入 frontend/src/styles/foundations.css。界面字体使用中文无衬线字体栈，故事标题保留衬线字体。纸面、基础圆角、标准按钮高度、键盘焦点颜色与间距共用一组 CSS 变量。各端通过已有的 ink、leaf、cream、line 语义变量保留原配色。页面继续复用现有顶部导航和芽芽形象。

| 组件 | 项目中的实现 | 交互与验收 |
| --- | --- | --- |
| Button | 桌面 primary、secondary、danger；移动 button-primary、button-soft | 默认主操作最小高度取 control-height。使用原生 button，提交中复用业务层禁用状态。图标按钮提供可读名称。 |
| Input、Textarea | 标签、错误说明、readerComposer.css 共读输入框 | 输入控件继承正文排版，保留键盘输入法组合输入和表单提交时机。错误提示经 role=alert 播报。 |
| Modal | 现有 v-modal-focus、原生 dialog | 标注标题，设置初始焦点及关闭后的焦点，键盘可访问主要与取消操作。 |
| Drawer | 管理中心窄屏原生模态导航 | 在抽屉内遍历管理栏目，Esc、遮罩和选项均可关闭，放宽窗口后当前栏目获得焦点。 |
| Card | 馆藏封面、个人中心卡片、管理概览卡片 | 文本与操作各有语义，图片带名称或装饰标识，保留小屏边距。 |
| DataTable | admin-console.css 的 management-table 及其带标签、可聚焦的滚动区域 | 保留表头和列关联，窄屏能水平浏览整行。 |
| Badge | 阅读状态 pill、管理状态 management-badge | 状态由已有字典提供文字，颜色用于辅助辨识。 |
| Toast | App.vue 的状态通知 | 成功和错误文字由动作返回。重试和关闭按钮在可用时出现，身份切换由现有 store 清理。 |
| Loading | 绘本馆骨架屏、移动入口连接书架提示 | 通过 status 给出正在加载的对象。保留请求完成、失败与重试的独立状态。 |
| EmptyState | src/components/EmptyState.vue | 标题和说明标明当前为空的对象，调用方通过插槽提供已有操作。装饰符号对辅助技术隐藏。桌面馆藏和移动书架共用此组件。 |

键盘检查以 Tab、Shift+Tab、Enter 和 Escape 验证；为 a、button、input、textarea、select、summary 和自定义可聚焦区域保留可见焦点环。强制颜色模式沿用系统 Highlight。页面验收覆盖 320px、390px 和 1366px 视口，分别检查内容回流、输入可读性以及原有操作。
