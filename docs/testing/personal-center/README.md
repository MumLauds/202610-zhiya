# 个人中心验收

使用 Chrome、Vite 公开模式构建及本地 FastAPI/SQLite。家长账号、儿童档案和会话属于合成测试数据，封面从仓库种子内容经媒体接口读取。修改前的截图运行于 `f025a69`。

| 视口 | 修改前 | 修改后 |
| --- | --- | --- |
| 桌面 1440 × 1050 | [首页](before-desktop.webp) | [家长阅读空间](after-desktop.webp) |
| 移动端 390 × 844 | [首页](before-mobile.webp) | [家长阅读空间](after-mobile.webp) |

## 验收结果

- Chrome 验收覆盖 1440 × 1050、1920 × 1080、390 × 844 和 375 × 812。检查页面横向溢出、横滑书架、切换儿童、六个子页、新增档案对话框和 Escape、打开小结、取消及提交阅读记录删除。移动端使用 Chrome 触摸仿真。
- 个人中心、表单及成长记录定向回归通过。全量 `npm run check` 在本机有 3 项阅读器超时，涉及的 2 个文件单独以 20 秒阈值复跑，131 项通过。独立的 `npm run test:mobile` 17 项通过，`npm run build:public` 通过。
- 后端 `backend/tests/test_auth_profiles.py` 与 `backend/tests/test_reading_history_groups.py` 合计 14 项通过。
