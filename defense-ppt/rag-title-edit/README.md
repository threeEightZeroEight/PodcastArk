# 标题与创新增强版

交付文件：`final/PodcastArk-大数据课程答辩-标题与创新增强版.pptx`。

以用户再次上传并在本地修改后的 `../prose-edit/final/PodcastArk-大数据课程答辩-连贯表述版.pptx` 为底稿另存，未覆盖原文件。

## 修改内容

- 将正文页面顶部的主题标签提升为主标题，原长标题完整保留为副标题；团队分工页补齐主题标题。封面、结束页保持原样。
- 第 3 页技术选型新增 RAG / LLM，表格采用黑色文字、无填充。
- 新增第 22 页 RAG 检索增强生成，说明问题编码、语义片段召回、参考上下文组织、LLM 生成、引用字段与音频时间回溯。总页数由 30 页变为 31 页。
- 第 27 页创新点改为多模态、知识关联、可信生成三个方向，并保留统一向量、增量事件与 Spark 离线分析的工程创新。相关知识发现、产品能力、优势总结和分工文字同步调整。
- 多模态指 ASR、文本语义与音频时间的协同处理。没有宣称研发联合多模态模型或未经实现的图推理算法。

## 实现依据

- `services/api/app/main.py`：`qa_ask`、`topic_graph`、`topic_compare`。
- `services/api/app/opinion_compare.py`：`select_evidence`、`classify_relative_stance`、`is_verbatim_evidence`。
- RAG 问答实际采用 BGE-M3 查询编码与片段 kNN 召回，默认 top_k=8、最高召回 50 个片段，生成调用 max_tokens=512。LLM Provider 由 LLM_* 配置接入。
- 引用原文的自动复核属于观点比较路径；没有将该校验泛化成问答接口对每个生成引用的自动验证。
- RAG 概念参考：[Lewis 等，Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks](https://arxiv.org/abs/2005.11401)。

## 验证与清理

31 页均通过 Artifact Tool 导入和 PNG 渲染，检查整体与关键页；105 个本次编辑的文本框经过字体与行距测量，无布局溢出。所有包内引用均能解析，原有长标题全部保留。详细校验摘要见 `verification.json`。

## 兼容性修复（2026-11-26）

最终建议使用 `final/PodcastArk-大数据课程答辩-WPS兼容版.pptx`。此前的标题与创新增强版路径也已替换为同一份验证通过的文件，使此前下载链接继续可用。

上一版存在 OOXML 元素顺序问题，单独调整后仍不能在 WPS 中打开，因此已通过 Artifact Tool 完整规范导出。当前文件已在 WPS 中实际打开，显示 31 页，并完成封面、第 22 页 RAG、第 27 页创新点的全屏放映检查。全部文本运行保留，31 页重新导出前后 PNG 渲染逐像素一致。包部件经过重新序列化，不再以原始字节不变作为当前文件的验证结论。

本次没有修改程序代码或其他已有用户改动。修复脚本、失败的中间版本、预览与临时数据已清理。
