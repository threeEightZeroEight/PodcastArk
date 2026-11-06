# 前端视觉系统与验收

2026-11-07 已完成用户选定的组合：A 的深色听播风格、B 的衬线字体关系，英文阅读接近 Claude 的温和气质。

正式入口：http://localhost:5173/home

## 字体与界面

- 英文标题、单集名称、引用和转写使用自托管 Lora，400–700 可变字重，附 SIL OFL 许可证。
- 中文标题使用宋体回退；导航、表单、时间和管理数据使用系统无衬线字体。
- 石墨绿背景、低亮度侧栏、柚黄绿主操作。小屏使用可展开导航，播放器跨页面保留同一个原生 audio 元素。
- 表格保持黑字、透明单元格与无底纹，放置于浅色阅读容器中。
- 图谱默认显示关系与图例，点选后呈现完整文本和来源入口；窗口尺寸变化时重新适配。

字体来源和许可证见 `apps/web/public/fonts/README.md`。官方播客素材来源见 `apps/web/public/images/README.md`。原始三方向与用户选择保留在 `design-demos/`。

## 完整页面

首页、搜索、全部单集、单集详情、知识探索、播客发现、播放清单、数据中心均已采用统一主题。首页精选和推荐来自实际 API，未将原型样本写入正式页面。

## 验证证据

- `npm run build` 与 Docker 前端镜像构建成功。
- 7 个前端测试文件、38 项测试通过，覆盖音频同步、暂停定位、音量/倍速、转写分页、搜索筛选、推荐兴趣与目录请求顺序。
- 已部署的 nginx/API 版本验证 8 个页面的 1440×900、375×812 布局，无横向溢出。
- 真实音频开始播放后暂停，定位到 65 秒；切换为 1.25×、音量 0.4，并在进入单集页后保持单一音频与暂停位置。
- 全局搜索快捷键、手机导航、日期筛选与翻页保留筛选条件均验证。
- 图谱点选完整信息和主题入口已验证；所有管理表格单元格的黑色文字与透明背景已核对。
- 浏览器无脚本异常和控制台错误；Lora 的 FontFace 状态为 loaded。

机器记录：[verification.json](generated/frontend-redesign/verification.json)。实际截图保存在 `docs/generated/frontend-redesign/`。

本次真实浏览器验收覆盖读取、搜索和音频操作；未提交 RSS 抓取或播放清单生成。构建仍提示现有图表资源包体积较大，不影响构建通过。

## 本机运行

当前只重建并替换了 `podcastark-downstream-web-1`。API、MySQL、Elasticsearch、Kafka、indexer 的容器 ID 均保持不变。

```powershell
docker compose -p podcastark-downstream --env-file infra/downstream.env -f infra/docker-compose.downstream.yml build web
docker compose -p podcastark-downstream --env-file infra/downstream.env -f infra/docker-compose.downstream.yml up -d --no-deps web
```

开发界面可运行 `npm run dev`。本轮在 Windows 文件被短暂占用时，使用进程级 `CHOKIDAR_USEPOLLING=1` 完成开发检查，没有修改仓库的监听配置。
