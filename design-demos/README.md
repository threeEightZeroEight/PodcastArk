# PodcastArk 三套前端预览

2026-11-07：已按用户选择的“A 风格 + B 字体、英文偏 Claude 衬线气质”完成正式 Vue 前端，访问 http://localhost:5173/home 。本目录保留最初三套原型；正式落地记录见 `docs/FRONTEND_DESIGN.md`。

双击 `index.html`，或启动仅服务此目录的预览：

```powershell
python -m http.server 8011 --bind 127.0.0.1 --directory design-demos
```

- `dir-1.html`：A 沉浸听播
- `dir-2.html`：B 声音刊物
- `dir-3.html`：C 知识工作台
- `thumbs.html`：六个候选的缩略图
- `screenshots/`：1440px 桌面、375px 手机、整页与交互截图

这是一组可独立打开的设计原型。页面内搜索和兴趣词操作只用于本页样本；保存仅写当前浏览器；播放使用真实节目源，需要网络。它们未替换 `apps/web`、未更改数据库或部署。

图像、CSS、JS 均内嵌于三个完整 HTML。`source/` 为维护源文件，运行 `python design-demos/build.py` 重新生成。界面事实及第三方素材来源见 `product-facts.md` 和 `brand-spec.md`。用户选定方向后，再迁移到现有 Vue 组件和真实 API。
