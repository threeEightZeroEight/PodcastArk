# PodcastArk 大数据课程答辩

## 交付
- `final/PodcastArk-大数据课程答辩.pptx`：34页，31页主讲、3页技术附录。文字与公式可编辑，演讲者备注含讲解及技术依据。
- `final/PodcastArk-大数据课程答辩.pdf`：同内容的固定版式文件。
- `final/index.html`：浏览器演示版，须与 slides、assets、thumbs 保持相对位置。双击打开，点击页面开始，左右键翻页，Esc返回概览，浏览器F11全屏。
- `final/答辩讲稿与技术依据.md`：逐页口头讲解与代码索引。
- `final/全稿预览.png`、`final/封面预览.png`：从PPTX重新导入后的渲染预览。

## 事实范围
按用户选定的F「错位声场」制作。以现有代码、仓库验收记录和用户参考截图组织内容。规模数据来自已有验收快照，并非本次重新跑大规模任务。
正文突出完成能力与系统优势，不加入虚构正确率、性能数据或不存在的组件。
31页之后为附录，可在现场按答辩时长隐藏部分技术细节页。

## 验证
34页HTML逐页渲染，未检测到越界或文字重叠。PPTX重新导入Artifact Tool逐页渲染检查；非PowerPoint原生应用检查。
PPTX结构校验：34页、34页备注、可编辑文字逐页与源文本完全一致。PDF34页。
相关离线测试：71 passed / 1 skipped。观点API测试在Windows异步事件循环的socketpair初始化处阻塞，已终止，没有计为通过。
draw.io在线站点DNS不可用；技术图采用SVG矢量渲染为PNG，保留同模型生成的原生draw.io源，不将PNG声称为draw.io导出。
Python design_lint因缺Python Playwright跳过，使用现有Node Playwright执行真实浏览器渲染与DOM检查，没有安装软件。

## 维护源
`build_deck.py` 生成HTML和讲稿，`export_deck.cjs` 导出PDF与可编辑PPTX，`deck-data.json` 保存页面内容。
`check_pptx.mjs` 检查实际PPTX渲染，`verify_files.py` 校验文本、页数和备注。脚本使用本机现有bundled依赖，路径在脚本中，不需要本次安装。
风格选择已记录在本项目 `design-demos/direction-approved.md`；全局偏好档案受写权限限制未更新。
