# 预览验证

- 使用已有 Chrome 与 bundled Playwright 实际渲染六页，1920×1080。
- 六页标题、正文、公式与脚注边界检测：无超出画布、无横向文本溢出。
- 亲眼检查 three-styles.png、six-concepts.png 及 A/C 技术页，确认文字、公式、背景色与对齐。
- Python design_lint 检查因缺 Python Playwright 跳过；改用 Node Playwright 实际截图与 DOM 检查，没有为此安装依赖。
- 本轮没有运行产品测试，因为没有修改产品代码。未宣称在线服务健康或实验已重新运行。
