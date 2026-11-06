# 事实与来源

核对日期：2026-11-06。

- 项目名称、导航与播放器来自 `apps/web/src/App.vue`、`components/PlayerBar.vue` 及现有视图。
- 本机 `GET http://127.0.0.1:8000/episodes?limit=3` 返回总数 318；`GET /podcasts?limit=3` 返回一个播客 The Real Python Podcast。预览不用这些数量充当大数字装饰。
- 节目原始标题、日期、时长、音频地址来自用户交接文件 `podcastark-handover/episode_index.json` 和本机 `/episodes/{id}`。
- 本期精选 `ep_cdbe01b23077a9eb5032bbb15e340`：Demystifying Python Memory Management & Choosing a Project Layout，2026-10-30，2743 秒。
- 英文引文与起点来自 `/episodes/{id}/transcript` 的实际转写。转写保留来源原貌，不声称是人工校对稿。
- 中文标题和简介是预览导读；不新增不存在的原文结论。
- 本机主题发布结果存在 `python/you/like` 等机器标签。预览使用可手动输入的兴趣词组织样本，不将手工导航冒充已经完善的主题模型结果。
- Real Python 官方节目页：https://realpython.com/podcasts/rpp/
- 实际观察的同媒介参考：Apple Podcasts Web Player https://podcasts.apple.com/us/browse （重定向 /us/new）；Readwise 官方 Reader 界面图 https://readwise.io/read 。
- Pocket Casts 官网可以核实产品存在，但截图为 403 错误页，弃作视觉依据；未假装观察到其产品界面。
