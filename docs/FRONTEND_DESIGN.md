# 前端视觉系统与验收

正式入口：http://localhost:5173/home

## 字体与界面

- 英文标题、单集名称、引用和转写使用自托管 Lora，400–700 可变字重，附 SIL OFL 许可证。
- 中文标题使用宋体回退；导航、表单、时间和管理数据使用系统无衬线字体。
- 背景使用用户重新确认的深灰绿（`#1b1d19`），侧栏为 `#161913`，卡片采用更浅的灰绿色，正文为暖白色，按钮和选中态采用浅橄榄色。表单、转写、播放器和图表文字通过共享主题变量读取颜色。确认预览见 `design-demos/current-dark/home-dark.png`。
- 小屏使用可展开导航；播放器跨页面保留同一个原生 audio 元素。
- 表格使用白色外层面板承载黑字，单元格透明、无底纹。图谱点选后呈现完整文本和来源入口。

字体来源和许可证见 `apps/web/public/fonts/README.md`。官方播客素材来源见 `apps/web/public/images/README.md`。原始三方向与用户选择保留在 `design-demos/`。

## 完整页面

首页、搜索、全部单集、单集详情、发现播客、知识探索和数据中心共七页。首页精选和推荐来自实际 API。发现播客使用 `/discover`，知识探索使用 `/explore`；加载默认主题时停留在当前页面，手动选中主题仍更新链接。旧播放清单链接回到首页。

七页均在 1440×900 和 375×812 的浏览器视口验证。已检查延迟返回的主题目录、Lora 字体加载、真实音频暂停与跳转、管理表格的黑字和透明底。

## 首版深色界面验收记录

初版使用石墨绿底色和用户选定的衬线字体。包含当时八个页面的桌面及移动端检查、播放与定位、日期筛选、图谱点选等记录，见 [verification.json](generated/frontend-redesign/verification.json)；截图保存在 `docs/generated/frontend-redesign/`。

## 本机运行

现有下游栈可以只重建 API 和 Web 服务来更新界面与路由。nginx 为页面入口启用缓存重验证，让浏览器重新打开页面时能检查更新：

```powershell
docker compose -p podcastark-downstream --env-file infra/downstream.env -f infra/docker-compose.downstream.yml build api web
docker compose -p podcastark-downstream --env-file infra/downstream.env -f infra/docker-compose.downstream.yml up -d --no-deps --wait api
docker compose -p podcastark-downstream --env-file infra/downstream.env -f infra/docker-compose.downstream.yml up -d --no-deps web
```

开发界面可运行 `npm run dev`。本轮在 Windows 文件被短暂占用时，使用进程级 `CHOKIDAR_USEPOLLING=1` 完成开发检查，没有修改仓库的监听配置。
