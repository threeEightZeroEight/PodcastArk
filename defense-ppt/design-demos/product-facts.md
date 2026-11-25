# 答辩素材核实（2026-11-24）

## 主题与范围
- 根据当前仓库确定为 PodcastArk 大数据课程项目。尚未指定汇报人、学校、答辩时长，风格稿不虚构身份。
- 仓库有大量已有工作区改动，本任务只写 defense-ppt/，没有修改产品代码。
- 本轮仅交三方向预览，每方向封面与混合检索代表页，完整稿待用户选定。

## 已核实事实
- README.md：模块化单体与独立 Worker；MySQL、Kafka、Elasticsearch；前端 Vue3。
- services/worker/search_query.py：正文 text^3；BM25 / semantic / hybrid 三模式；应用侧 RRF，常数 60，按 segment_id 合并；排名从 1 起。预览数值 0.03227 是公式示例，不是实验效果。
- services/worker/bge_embedder.py：BGE-M3，1024 维，L2 归一化；文档与查询同模型；CPU 回退；默认 max_length=1024。不能把模型支持的最大长度写成项目实际配置。
- jobs/spark/topic_clustering.py：JDBC 输入、向量校验、Normalizer、MLlib KMeans、版本发布和索引重建代码。文件头保留旧的 Fake 说明，与当前 embedding provider 状态不完全一致，完整稿需区分实现代码与实际执行证据。
- services/api/app/opinion_compare.py：证据须能在转写中找到，置信度过滤，每播客最多两条，返回来源和时间戳。
- docs/generated/experiments.md：14 条查询；标注只覆盖一个单集；keyword / hybrid recall@10 都为 0.083；semantic 为 0；不能宣称混合检索全面优于单路或有大规模验证。

## 官方技术资料
- RRF 原理：https://www.elastic.co/docs/reference/elasticsearch/rest-apis/reciprocal-rank-fusion
- BGE-M3 模型：https://huggingface.co/BAAI/bge-m3
- Spark KMeans：https://spark.apache.org/docs/latest/ml-clustering.html
- 现实演示参考已搜索核实：https://revealjs.com/demo/ 。本地渲染浏览器网络代理失败，未完成参考图归档，不声称已按该页面精确借鉴。

## 创新表述边界
课程项目的场景与工程组合创新：片段级时间感知检索、跨播客命题相对立场对比与证据回放、增量处理与离线主题发布的协作。BM25、BGE-M3、RRF、KMeans 均为既有技术，不宣称原创算法。
