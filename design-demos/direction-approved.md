# 设计方向记录

状态：用户已选择 A 的视觉风格与 B 的字体，英文排版向 Claude 的衬线阅读气质调整；正式 Vue 前端已落地并在本机验收。

用户本次原话：“现在项目的前端简直没眼看，给我重新设计三个合适的预览风格”。

展示版本：

- A 沉浸听播：`dir-1.html`，截图 `screenshots/dir-1-desktop.png`、`screenshots/dir-1-mobile.png`。
- B 声音刊物：`dir-2.html`，截图 `screenshots/dir-2-desktop.png`、`screenshots/dir-2-mobile.png`。
- C 知识工作台：`dir-3.html`，截图 `screenshots/dir-3-desktop.png`、`screenshots/dir-3-mobile.png`。
- 六个候选：`thumbs.html`，截图 `screenshots/six-directions.png`。

用户选择的原话（2026-11-07）：

> 我喜欢A的风格，B的字体，偏向于Claude的那种英文字体

执行范围：在 `apps/web` 落实已选方向，保留实际 API、完整转写、搜索筛选、播放与管理功能。使用开源、自托管的 Lora 表达英文衬线气质，中文标题延续 B 的宋体层级；导航和表单使用清晰的无衬线字体。此为同一已选方向的落地，无需重走三方向预览。

完成证据：`docs/FRONTEND_DESIGN.md`、`docs/generated/frontend-redesign/verification.json`。正式入口：http://localhost:5173/home 。
