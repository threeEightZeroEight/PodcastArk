from pathlib import Path
import html, json, re, shutil

ROOT=Path(__file__).resolve().parent
REPO=ROOT.parent
OUT=ROOT/'final'
SL=OUT/'slides'
AS=OUT/'assets'
for p in (OUT,SL,AS):p.mkdir(parents=True,exist_ok=True)
BG='#f3f0e5'; BLACK='#202123'; RED='#b93c2e'; BLUE='#246ca7'; GRAY='#51545a'
slides=[]

def t(text,x,y,w=1600,size=34,color=BLACK,bold=False,font='Microsoft YaHei',line=1.5):
    return dict(type='text',text=text,x=x,y=y,w=w,size=size,color=color,bold=bold,font=font,line=line)
def rule(y=232,x=100,w=1720,color=BLACK,height=2):return dict(type='rect',x=x,y=y,w=w,h=height,color=color)
def image(src,x,y,w,h):return dict(type='image',src=src,x=x,y=y,w=w,h=h)
def add(title,section,els,notes,source='',role='机制讲解'):
    idx=len(slides)+1
    header=[] if section=='封面' else [t(section,100,52,size=22,color=GRAY),t(title,100,108,1720,size=69,bold=True,line=1.4),rule()]
    footer=[] if section=='封面' else [t('PodcastArk / 播客方舟',100,1015,size=20,color=GRAY)]
    slides.append(dict(n=idx,title=title,section=section,els=header+els+footer,notes=notes,source=source,role=role))
def two(left,right,heads=None,y=300):
    els=[]
    for i,txt in enumerate((left,right)):
        x=100+i*910
        if heads:els+=[t(heads[i],x,y,800,40,bold=True,color=BLUE if i==0 else RED)];yy=y+88
        else:yy=y
        els+=[t(txt,x,yy,800,34,line=1.65)]
    return els
def rows(items,y=300):
    els=[]
    for i,(a,b) in enumerate(items):
        yy=y+i*132
        els += [t(a,100,yy,370,34,bold=True),t(b,520,yy,1300,31,line=1.5),rule(yy+108,color='#b9b5ab',height=1)]
    return els
def code(txt,x=100,y=335,w=1720,size=32):return t(txt,x,y,w,size,BLUE,font='Consolas',line=1.7)

# Native draw.io source plus browser-rendered SVG fallback from one shared model.
def diagram(name,nodes,edges,width=1720,height=610):
    from xml.sax.saxutils import escape
    svg=[f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}"><defs><marker id="arr" markerWidth="9" markerHeight="9" refX="8" refY="4.5" orient="auto"><path d="M0,0 L9,4.5 L0,9" fill="{BLACK}"/></marker></defs><rect width="100%" height="100%" fill="{BG}"/>']
    cells=['<mxCell id="0"/>','<mxCell id="1" parent="0"/>']
    nd={n[0]:n for n in nodes}
    for eid,(a,b,label) in enumerate(edges):
        na,nb=nd[a],nd[b];_,ax,ay,aw,ah,at=na;_,bx,by,bw,bh,bt=nb
        if by>=ay+ah:
            x1,y1=ax+aw/2,ay+ah;x2,y2=bx+bw/2,by
        elif bx<ax:x1,y1=ax,ay+ah/2;x2,y2=bx+bw,by+bh/2
        else:x1,y1=ax+aw,ay+ah/2;x2,y2=bx,by+bh/2
        svg.append(f'<path d="M{x1},{y1} L{x2},{y2}" stroke="{BLACK}" stroke-width="2" fill="none" marker-end="url(#arr)"/>')
        if label:svg.append(f'<text x="{(x1+x2)/2}" y="{(y1+y2)/2-12}" text-anchor="middle" font-family="Microsoft YaHei" font-size="23" fill="{GRAY}">{escape(label)}</text>')
        cells.append(f'<mxCell id="edge{eid}" edge="1" parent="1" source="{a}" target="{b}" value="{escape(label)}" style="edgeStyle=orthogonalEdgeStyle;endArrow=block;strokeColor={BLACK};fontSize=22;"><mxGeometry relative="1" as="geometry"/></mxCell>')
    for ident,x,y,w,h,text in nodes:
        svg.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{BG}" stroke="{BLACK}" stroke-width="2"/>')
        lines=text.split('\n');start=y+h/2-(len(lines)-1)*21+10
        for j,l in enumerate(lines):svg.append(f'<text x="{x+w/2}" y="{start+j*42}" font-family="Microsoft YaHei" font-size="29" text-anchor="middle" fill="{BLACK}">{escape(l)}</text>')
        cells.append(f'<mxCell id="{ident}" vertex="1" parent="1" value="{escape(text).replace(chr(10),"&amp;#xa;")}" style="rounded=0;whiteSpace=wrap;html=0;fillColor={BG};strokeColor={BLACK};fontColor={BLACK};fontFamily=Microsoft YaHei;fontSize=28;"><mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')
    svg.append('</svg>');(AS/f'{name}.svg').write_text(''.join(svg),encoding='utf-8')
    (AS/f'{name}.drawio').write_text('<mxfile><diagram name="'+name+'"><mxGraphModel><root>'+''.join(cells)+'</root></mxGraphModel></diagram></mxfile>',encoding='utf-8')
    return f'assets/{name}.png'

arch=diagram('architecture',[
 ('rss',10,20,350,100,'RSS 与音频来源'),('col',470,20,350,100,'采集与规范化\nCollector'),('work',930,20,350,100,'转写与内容分析\nWorker'),('mysql',10,240,350,110,'MySQL\n元数据 / 任务 / 片段'),('kafka',930,240,350,110,'Kafka\n轻量事件'),('spark',470,240,350,110,'Spark MLlib\n离线主题聚类'),('es',930,455,350,110,'Elasticsearch\n文本与向量索引'),('api',470,455,350,110,'FastAPI\n检索 / 推荐 / 观点'),('web',10,455,350,110,'Vue 3\n检索与音频回放')
 ],[('rss','col',''),('col','work','任务链'),('col','mysql',''),('work','kafka',''),('mysql','spark','JDBC'),('kafka','es','Indexer'),('mysql','api',''),('es','api','召回'),('api','web','')])
pipe=diagram('pipeline',[
 ('r',10,30,300,100,'RSS 发现与解析'),('c',460,30,330,100,'字段规范化与去重'),('d',940,30,300,100,'下载音频'),('a',1400,30,300,100,'语音转写'),('s',1400,330,300,100,'片段与时间戳入库'),('v',940,330,300,100,'批量生成向量'),('i',460,330,330,100,'增量更新索引'),('p',10,330,300,100,'检索 / 推荐 / 回放')
 ],[('r','c',''),('c','d',''),('d','a',''),('a','s',''),('s','v',''),('v','i',''),('i','p','')])

add('播客方舟','封面',[
 t('大数据课程项目答辩',100,74,size=25),
 t('播客\n方舟',92,188,1040,222,BLUE,True,line=1.06),t('播客\n方舟',108,188,1040,222,RED,True,line=1.06),t('播客\n方舟',100,188,1040,222,BLACK,True,line=1.06),
 t('声音中的\n知识索引',1190,305,610,66,bold=True,line=1.35),rule(800,height=7),t('PodcastArk / 基于大数据与智能分析的播客内容发现平台',100,850,size=37),t('增量采集　语音转写　语义检索　观点溯源',100,929,size=27,color=GRAY)
 ],'开场用一句话介绍：我们希望用户找到的不只是一档播客，而是播客中与问题相关的一段知识。项目完成了从 RSS 到音频、文本、向量及检索交互的完整链路。','README.md',role='定位')

add('用户需要的是相关片段','项目定位',[
 t('一集音频很长，\n真正相关的内容可能只有几分钟。',100,310,1650,74,bold=True,line=1.35),
 t('节目级搜索',100,615,720,36,BLUE,True),t('围绕标题、简介和主播寻找单集',100,690,760,34),
 t('片段级知识发现',1010,615,790,36,RED,True),t('围绕问题寻找原文，并直接定位收听',1010,690,790,34),
 t('项目关注：内容发现难、信息定位慢、跨节目知识关联弱',100,900,size=31,color=GRAY)
 ],'强调使用场景，不宣称用户节省了未经测量的固定百分比时间。搜索结果需要保留时间区间和音频入口，这决定了后续所有数据建模必须以片段为核心。','README.md; docs/PRODUCT.md',role='问题定义')

add('三个入口，共享一条数据底座','产品能力',rows([
 ('智能推荐','用户不知道听什么时，结合兴趣与近期行为发现内容。'),
 ('语义搜索','用户带着问题检索，返回带时间戳的相关片段。'),
 ('知识探索','围绕主题关联内容，并比较有原文依据的观点。'),
 ('共同底座','采集、转写、向量、主题和索引复用，避免功能各自维护数据。')
 ]),'截图中的功能规划可归纳成三个面向用户的入口。ASR、摘要和聚类作为底层能力支撑这些入口，避免把工具组件堆成十几个互不关联的一级功能。','services/api/app/main.py; services/api/app/recommendation.py; apps/web/src/views/',role='能力组织')

add('26.9 万个片段，成为可检索的知识单元','数据规模',[
 t('268,880',90,275,1740,226,BLACK,True,font='Arial',line=1.15),t('带向量的音频片段',110,560,size=48,color=BLUE,bold=True),
 rule(680),t('318',100,725,450,88,bold=True,font='Arial'),t('集已入库单集',100,850,450,31),t('311.24',680,725,550,88,bold=True,font='Arial'),t('小时音频内容',680,850,550,31),t('268,880',1310,725,500,78,bold=True,font='Arial'),t('片段向量与索引覆盖',1310,850,500,31)
 ],'这里展示仓库已保存的下游验收快照，不是本次重新运行得到的数据。快照的 indexed_segments 与 with_vectors 均为268880。数据来自一个播客源，因此不能将318集描述成318档播客。','docs/generated/downstream-acceptance.json',role='规模证据')

add('大数据体现在数据展开与计算分工','大数据设计',rows([
 ('多种数据形态','RSS 元数据、长音频、转写文本、时间戳、1024 维向量与主题关系。'),
 ('粒度持续展开','单集拆为片段后，在线查询面对的是 26.9 万级片段集合。'),
 ('向量计算规模','268,880 × 1024 = 275,333,120 个向量分量。'),
 ('处理方式分工','Worker 消化增量任务；Spark 批量聚类；搜索引擎承担在线召回。')
 ]),'用真实规模解释为何需要分工，不把大数据等同于安装组件。按float32计算，现有向量的原始数值载荷约1.03 GiB，不含文本、数据库与索引开销；这可以作为追问中的说明，不能当作磁盘实测值。','docs/generated/downstream-acceptance.json; services/worker/bge_embedder.py; jobs/spark/topic_clustering.py',role='技术动机')

add('在线检索与离线计算各司其职','系统架构',[image(arch,100,290,1720,610),t('模块化单体配合独立 Worker，围绕共享数据与事件协作',100,940,size=30,color=GRAY)],'在线API不执行转写或全量聚类。图中的线表示关键依赖和数据流，Kafka消费由独立Indexer承担。当前音频使用本地AudioStore，未将规划中的HDFS、MinIO、Redis写成已经运行的数据底座。','services/worker/runner.py; services/indexer/consumer.py; services/worker/storage.py; jobs/spark/topic_clustering.py',role='架构')

add('音频成为知识索引的完整链路','数据处理总览',[image(pipe,100,320,1720,610)],'顺着链路讲清每一步的产物：RSS生成单集记录，下载生成音频文件，ASR生成片段，分析生成向量，索引生成可检索文档。跨行连线只是流程顺序，不意味着ASR直接写库；真正持久化由Runner事务收尾。','services/collector/scheduler.py; services/worker/runner.py; services/worker/analyze_processor.py',role='流程')

add('RSS 采集：稳定发现新增单集','数据采集',rows([
 ('获取 Feed','httpx 请求 RSS / Atom，连接超时 5 秒、读取超时 10 秒。'),
 ('解析条目','feedparser 提取标题、GUID、发布时间、时长和 enclosure 音频地址。'),
 ('增量入库','稳定 episode_id 与已知 GUID 去重，只为新单集创建处理链。'),
 ('隔离失败','逐 Feed 独立事务，单个源失败回滚后继续处理其余源。')
 ]),'抓取不是对网页做不稳定的DOM爬取，而是利用播客RSS的结构化字段。初次backfill和后续polling复用collect_feeds。记录new、existing、skipped以及新建任务数量，可用于判断重复抓取是否造成重复工作。','services/collector/fetcher.py; rss.py; scheduler.py; normalize.py',role='实现细节')

add('清洗从字段规范与主键稳定性开始','数据清洗',rows([
 ('缺失字段处理','无音频 URL 的条目跳过；GUID 缺失时按 id、link 或稳定哈希补齐。'),
 ('时间与时长统一','发布日期转 UTC；时长兼容纯秒、MM:SS 和 HH:MM:SS。'),
 ('去重与归一','同 GUID 保留首次出现；(podcast_id, guid) 确定性派生 episode_id。'),
 ('保留可追踪结果','区分新增、既有和跳过条目，跳过原因随处理结果返回。')
 ]),'这里讲的是代码已实现的清洗规则。GUID只在源内解释，episode_id使用podcast_id和guid共同派生。不能说已使用Spark对转写进行了复杂去噪：clean_transcripts.py目前仍是骨架，已完成的清洗重点在入口和输出质量边界。','services/collector/normalize.py; dedupe.py; models.py',role='实现细节')

add('音频下载：流式落盘，避免半成品','音频预处理',rows([
 ('资源校验','确认可处理状态，检查音频 URL 与重定向目标，过滤明显非音频响应。'),
 ('流式读取','每块 64 KiB，默认单文件上限 200 MiB，避免整段音频驻留内存。'),
 ('完整性检查','核对 Content-Length，下载前检查磁盘余量，异常清理临时文件。'),
 ('统一存储键','audio/{podcast_id}/{episode_id}/original.<ext>，临时文件原子替换。')
 ]),'这页体现对大文件处理的工程考虑。下载与转写通过统一AudioStore键交接，因此转写处理器无需猜测路径。实际音频解码由faster-whisper依赖的PyAV完成，没有伪造一条独立FFmpeg转码流水线。','services/worker/download_processor.py; storage.py',role='工程机制')

add('音频转文字：faster-whisper 本地推理','语音识别',two(
 '加载 WhisperModel 后复用引擎\n默认 small 模型\nCPU + INT8 降低本地运行门槛\n模型与设备通过参数配置',
 'PyAV 解码音频\n识别语言与分段文本\n返回每段 start / end\n物化生成器，记录完整转写耗时',
 ['本地推理配置','引擎输出与测量'])+[t('长音频处理放在 Worker 内，前端请求无需等待整集转写',100,915,size=33,color=RED,bold=True)],'解释为什么采用本地ASR：数据处理可复用、模型缓存可管理、输出时间戳可以贯穿检索与回放。默认CPU INT8来自项目代码，接口支持设备配置，不应把默认配置写成已完成GPU加速实验。transcribe_ms计入生成器全部迭代时间。','services/worker/whisper_transcriber.py; https://github.com/SYSTRAN/faster-whisper',role='关键技术')

add('时间戳让文本重新连接音频','转写结果建模',[
 code('start_ms = round(segment.start × 1000)\nend_ms   = round(segment.end × 1000)\ntext     = segment.text.strip()',100,315,1720,43),
 rule(620),t('输出校验',100,675,400,40,bold=True),t('拒绝空结果与空分段\n确保 end_ms > start_ms\n在事务收尾时保存片段并创建下一阶段任务',590,675,1180,34,line=1.75),
 t('同一份时间信息贯穿：原文浏览、搜索命中、播放器定位',100,920,size=33,color=RED,bold=True)
 ],'时间戳不是装饰字段，而是产品闭环中的主线。秒转换为毫秒是存储单位的转换，不代表ASR具有毫秒级识别准确率。转写阶段只计算，Runner在成功事务中落库与推进状态，避免长时间持有数据库事务。','services/worker/whisper_transcriber.py; transcribe_processor.py; runner.py',role='关键数据结构')

add('任务状态机让长流程可恢复','任务调度',[
 code('DISCOVERED    QUEUED    DOWNLOADING\nTRANSCRIBING  TRANSCRIBED\nANALYZING     INDEXED',100,305,1720,49),
 rule(610),t('领取任务',100,665,480,36,BLUE,True),t('短事务标记 RUNNING\n提交后释放事务',100,745,500,31),t('执行处理',710,665,480,36,BLUE,True),t('下载 / ASR / 分析\n耗时阶段不持有事务',710,745,500,31),t('统一收尾',1320,665,480,36,RED,True),t('完成任务与创建后继任务\n重试、失败与僵尸任务回收',1320,745,500,31)
 ],'先领取提交，再执行耗时任务，最后事务收尾。常规可重试异常按重试预算处理，确定性错误直接失败；过期RUNNING任务可回收。采用至少一次执行语义，因此处理器与持久化必须考虑幂等。不能宣称分布式exactly-once。','services/worker/runner.py; services/api/app/db/state_machine.py; jobs.py',role='可靠性')

add('Kafka 传事件，索引器读取最新快照','增量处理',two(
 'EpisodeDiscovered\n单集发现后更新元数据索引\n\nIndexUpdated\n完整处理后读取 MySQL 片段与向量\n更新 episode / segment 文档',
 '消息只携带事件类型、版本与标识\n大文本和向量留在数据库\n\nES 写入成功后同步提交 offset\n确定性文档 ID 支持重复投递覆盖',
 ['分阶段可见','轻量消息与幂等消费'])+[t('验收记录：重放 4 个事件后，片段总数保持 268,880',100,920,size=33,color=RED,bold=True)],'增量索引器不会重新算向量，也不把Kafka中的数据当作完整事实。重放实验中segments_before和after相同，支持幂等性说明。该记录只覆盖所重放事件，不应扩大为所有并发故障场景均已验证。','services/indexer/consumer.py; docs/generated/incremental-acceptance.json',role='增量机制')

add('三级模型与双索引保留不同粒度','存储与索引',rows([
 ('Podcast / Episode','保存来源、单集元数据、处理状态及摘要信息。'),
 ('Segment','保存原文、start_ms / end_ms，作为检索和证据的最小定位单位。'),
 ('Vector / Topic','保存向量模型来源、维度、主题版本与片段归属。'),
 ('双索引分工','episode_index 支撑单集发现；segment_index 支撑文本与向量召回。')
 ]),'按业务实体、检索文档和计算特征区分职责。MySQL负责关系和任务一致性，ES负责召回。向量表中的model与dim字段尤其重要：同为1024维的规则向量与BGE向量并不属于同一个语义空间。','services/api/app/models/; services/worker/search_index.py',role='建模')

add('BGE-M3 把片段编码为语义向量','向量分析',[
 t('1024',90,300,750,190,BLACK,True,font='Arial',line=1.1),t('维 / 文本语义表示',100,545,850,44,BLUE,True),
 t('文档与查询使用同一个模型\n分批编码，默认 batch_size = 16\nL2 归一化，供 cosine 召回使用\n保存 model 与 dim，保证索引可重建',1010,335,790,37,line=1.8),
 rule(770),t('一套向量同时支撑语义检索、内容推荐与离线主题聚类',100,835,size=42,bold=True)
 ],'BGE-M3官方模型支持多语言。项目默认最大输入长度1024，不能把模型支持8192直接当成实际运行参数。编码器自动优先CUDA，否则CPU；这只是设备选择机制，不是性能实验结论。切换模型要重新嵌入和重建索引。','services/worker/bge_embedder.py; https://huggingface.co/BAAI/bge-m3',role='表示学习')

add('Spark 主题聚类：从向量到全局主题','分布式批处理',rows([
 ('JDBC 读取','联结 segments、episodes 与 SEGMENT 向量，形成 DataFrame。'),
 ('特征准备','解码 float32 BLOB，剔除缺失、长度错误、非有限或全零向量。'),
 ('MLlib KMeans','Normalizer(p=2) 生成特征，以 k、seed 和 maxIter 控制聚类。'),
 ('发布结果','保存主题、质心与片段归属，聚类摘要输出 Parquet。')
 ]),'这是项目真正体现Spark用途的地方，代码调用pyspark.ml.clustering.KMeans.fit而不是用Python循环冒充分布式算法。默认seed42、maxIter20，k通过命令行给定。说明算法的输入、输出与产品用途，不编造轮廓系数。','jobs/spark/topic_clustering.py; https://spark.apache.org/docs/latest/ml-clustering.html',role='核心大数据技术')

add('控制 Driver 数据量，分区写出结果','Spark 执行细节',two(
 '聚类在 DataFrame / MLlib 上执行\n主题命名只抽取有限样本\nWindow 按 cluster 分组取样\n每簇默认最多 200 条文本回到 Driver',
 '片段归属结果不全量 collect\nassignments.write.jdbc 分区写回\n保存 release_id 形成版本隔离\nParquet 输出仅包含主题级摘要',
 ['有界采样','分区输出'])+[t('把计算结果交给在线系统读取，而不是每次查询重新聚类',100,925,size=34,color=RED,bold=True)],'解释Spark设计的关键不是写了spark-submit，而是大表计算留在执行层，只把受限的命名样本拿回Driver。不能宣称JDBC输入已配置并行分片读取，代码当前没有partitionColumn等读取参数。分区写出是明确存在的实现。','jobs/spark/topic_clustering.py: collect_cluster_texts / write_segment_topics / write_summary',role='扩展性机制')

add('主题版本发布，关联索引可重建','离线与在线协作',rows([
 ('暂存版本','新聚类结果带 run_id / release_id，先写 STAGING，校验后发布。'),
 ('切换主题指针','MySQL 单事务发布新主题版本，在线读取明确的活动版本。'),
 ('重建搜索文档','新建物理索引，文档数量校验后，双别名单请求原子切换。'),
 ('恢复与回滚能力','保留旧索引；重建失败记录可恢复状态，通过幂等重试补齐。')
 ]),'这里存在两个层次：MySQL主题版本指针和ES别名切换。不能说两种存储共享同一分布式事务。当前实现先切MySQL，再重建ES；索引失败保持新指针并记录失败状态，重试直到一致。全量重建核心与发布编排已有代码，未给出集群吞吐实测。','jobs/spark/topic_publication.py; index_builder.py; services/api/app/db/topic_releases.py',role='版本管理')

add('三种检索模式应对不同表达','混合检索',rows([
 ('关键词检索','Elasticsearch BM25；正文 text^3，标题辅助，适合明确术语。'),
 ('语义检索','BGE-M3 查询向量与 cosine kNN，寻找表达不同但语义相关的片段。'),
 ('混合检索','分别取两路候选，应用侧按 segment_id 执行 RRF 排名融合。'),
 ('统一返回','原文、高亮、单集来源、时间区间、匹配理由与 jump_url。')
 ]),'三种模式的分工可以结合截图中的用户需求讲，但示例问题不应伪装成已经成功命中的真实记录。主讲用仓库界面中的memory关键词检索案例，语义与混合模式的功能通路由验收记录支持。','services/worker/search_query.py; docs/generated/downstream-acceptance.json',role='检索机制')

add('RRF 用排名统一两路信号','排序算法',[
 t('RRF(d) = Σ 1 / (60 + rankᵢ(d))',100,315,1720,69,font='Georgia',line=1.4),
 t('rank 从 1 开始，只累计该片段出现的榜单',100,450,size=31,color=GRAY),rule(540),
 t('同一片段在两路分别排名 1、3',100,600,size=40,bold=True),code('1/61 + 1/63 ≈ 0.03227',100,690,1720,58),
 t('无需直接相加 BM25 分数与 cosine 分数，避免量纲不一致',100,880,size=35,color=RED,bold=True)
 ],'这是算法计算示例，不是正确率，也不代表某一条真实检索的分数。代码使用k60和从1开始的排名。融合保留两路原始分数供解释；排序改变候选顺序，不会自动解决转写、标注或跨语言匹配的一切问题。','services/worker/search_query.py; https://www.elastic.co/docs/reference/elasticsearch/rest-apis/reciprocal-rank-fusion',role='公式解释')

for name in ['search-desktop.png','episode-desktop.png','home-desktop.png']:
    shutil.copy2(REPO/'docs/generated/frontend-redesign'/name,AS/name)

add('检索结果直接给出原文与收听位置','产品展示',[
 image('assets/search-desktop.png',100,285,1152,720),t('真实界面记录',1340,315,480,38,BLUE,True),t('查询：memory\n\n返回带时间范围的片段\n展示原文关键词高亮\n提供“播放片段”入口\n保留节目与单集上下文',1340,420,480,31,line=1.6)
 ],'这是仓库保存的真实前端截图。截图中的单次耗时只表示当时该请求，不拿来宣称系统稳定P95。演示时重点让老师看到结果是一段内容而非整集标题。','docs/generated/frontend-redesign/search-desktop.png',role='真实界面')

add('片段检索与播放器形成体验闭环','时间感知检索',[
 image('assets/episode-desktop.png',100,285,1152,720),t('同一条时间线',1340,315,480,38,RED,True),t('start_ms / end_ms\n绑定原文片段\n\njump_url 携带起点\n播放器 seek 到目标位置\n\n播放时间同步文本状态',1340,420,480,31,line=1.6)
 ],'PlayerBar使用timeupdate把currentTime写回状态，EpisodeView读取当前时间。jump_url按floor(start_ms/1000)生成t参数。页面超过500片段时仍要能定位后面的原文，既有验收覆盖了762段单集的后段分页。','apps/web/src/components/PlayerBar.vue; apps/web/src/views/EpisodeView.vue; docs/generated/downstream-acceptance.json',role='交互机制')

add('推荐以兴趣与近期收听内容为依据','可解释推荐',rows([
 ('兴趣启动','1–8 个兴趣标签生成查询向量，召回内容相关片段。'),
 ('行为上下文','读取近期去重后的搜索与收听行为，每类最多保留 3 条。'),
 ('收听位置向量','取播放位置前 10 秒内重叠片段，按实际覆盖时长加权聚合。'),
 ('结果组织','每集优先保留强相关片段，跨播客多样化，并返回推荐原因。')
 ]),'这比泛泛讲个性化更具体：系统并非只看最近听了哪一集，而是看听到哪个位置，以及最近被听过片段的语义。来源函数listening_vector按重叠毫秒加权。当前没有把ALS协同过滤作为已完成能力。','services/api/app/recommendation.py; services/api/app/main.py',role='推荐实现')

add('知识探索把主题与证据组织起来','知识发现',two(
 'Spark 聚类提供全局主题\n片段归属把不同内容放在同一语义空间\n主题节点连接播客、单集与原文片段\n图谱用于内容导航与关联发现',
 '选择主题后提出明确命题\n检索候选原文证据\n基于命题判断相对立场\n将比较结论与片段来源一同返回',
 ['主题关联','观点比较'])+[t('视觉探索提供入口，原文与时间戳提供依据',100,925,size=38,color=RED,bold=True)],'不能将主题关系图包装为经过实体识别、关系抽取和本体推理的完整知识图谱。项目价值是把主题、内容和证据联结起来。跨播客比较是能力设计；现有单源快照不会被说成已产生大量跨源对立观点。','services/api/app/main.py: topic_graph / compare; services/api/app/opinion_compare.py',role='创新功能')

add('观点比较约束在可核验的原文内','证据处理',rows([
 ('证据筛选','原文规范化后做子串核验；规则评分门槛 0.5；每个播客最多 2 条。'),
 ('命题相对立场','LLM 只对给定命题判断 SUPPORT / OPPOSE / NEUTRAL / MIXED。'),
 ('引用再次核验','模型返回 claim_id 与精确引用；引用必须存在于给定证据中。'),
 ('完整来源返回','segment_id、单集标题、时间区间和 jump_url 随比较结果返回。')
 ]),'区别于简单情感分析，立场必须相对于用户命题。单词disagree不能单独说明反对什么。代码要求至少两个来源且同时存在支持与反对，才能形成可比较结果。证据不足时保护证据边界可作为优点解释，无需主讲失败样例。','services/api/app/opinion_compare.py',role='创新机制')

add('功能链路已经有可重复验收记录','工程验证',rows([
 ('索引覆盖','318 集、268,880 个片段；片段向量与索引覆盖数量一致。'),
 ('三模式检索','关键词、语义、混合模式均返回结果，接口与来源信息通过验收。'),
 ('后段原文定位','762 段单集中验证 late_page_offset=760，覆盖长文本分页。'),
 ('重复事件重放','4 个事件重放并提交 offset，片段总数与主题 ID 保持。')
 ]),'明确这是仓库已有验收记录。功能通过不等于相关性评测达到某准确率；这里不展示小样本准确率，也不制造新的数字。可以现场运行verify_e2e展示同一验收入口，前提是依赖服务启动。','docs/generated/downstream-acceptance.json; incremental-acceptance.json; scripts/verify_e2e.py',role='验证证据')

add('项目创新体现在粒度、关联与工程协作','创新点分析',rows([
 ('时间感知知识检索','片段级检索与音频回放共享时间戳，缩短“找到内容”到“听到内容”的路径。'),
 ('证据约束的观点比较','围绕明确命题组织不同来源观点，保留原文引用和音频位置。'),
 ('语义特征复用','同一向量支撑检索、推荐与聚类，减少多套特征重复维护。'),
 ('增量与离线协作','新内容事件驱动更新，主题批处理按版本发布，兼顾持续更新与全局分析。')
 ]),'将创新定位为课程项目的场景与系统组合创新。BM25、RRF、BGE和KMeans都是成熟技术，不说原创算法。每个创新点都对应上一部分讲过的代码与交互，避免空喊智能化、数字化。','README.md; search_query.py; recommendation.py; opinion_compare.py; topic_publication.py',role='创新归纳')

add('完整数据链路是主要工程优势','优势总结',two(
 '稳定 ID 贯穿采集、片段与索引\n重试与重放围绕幂等设计\n长耗时处理释放数据库事务\n聚类发布与搜索索引版本化',
 '检索、推荐和知识探索共用数据\n结果带原文、来源与音频时间\n语义分析融入实际产品交互\n验收记录覆盖从数据到页面的链路',
 ['可维护的数据工程','可演示的用户价值'])+[t('技术组件都有明确输入、输出与服务对象',100,925,size=39,color=RED,bold=True)],'可维护性优势来自具体机制，而不是组件数量。强调从RSS一路到网页实际可操作，课程答辩既有大数据技术深度，也有可被老师直观看懂的产品结果。','services/collector/; services/worker/; services/indexer/; apps/web/',role='优势归纳')

add('演示围绕一个问题完成闭环','现场演示',rows([
 ('发现内容','打开首页，展示兴趣入口与推荐理由。'),
 ('定位知识','输入已验收查询，切换三种检索模式，查看片段与来源。'),
 ('回到声音','点击播放片段，观察播放位置与原文状态联动。'),
 ('解释处理','展示数据中心和任务状态，再追溯采集、转写与索引链路。')
 ]),'建议演示先用memory或Python等当前数据能支持的查询，现场重点保留三种模式、时间跳转和数据规模，不把未预演的跨源观点碰撞当作保证成功的环节。演示建议，不是声称本轮已在线运行。','docs/generated/downstream-acceptance.json; apps/web/src/views/',role='演示安排')

add('声音中的知识，应当被找到','封面',[
 t('让知识\n回到声音。',92,188,1730,176,BLUE,True,line=1.16),t('让知识\n回到声音。',108,188,1730,176,RED,True,line=1.16),t('让知识\n回到声音。',100,188,1730,176,BLACK,True,line=1.16),
 rule(750,height=7),t('PodcastArk / 播客方舟',100,805,size=54,bold=True),t('大数据处理支撑知识发现，时间戳保留声音的来源',100,900,size=35)
 ],'收尾重新强调核心结果：将长音频组织为可检索、可关联、可回听的知识单元。下面进入技术追问，附录提供命令、组件职责及成员分工说明。','README.md',role='结束')

add('上游与下游按数据契约分工','附录 / 项目分工',two(
 'RSS 抓取与元数据清洗\n音频下载与本地语音识别\n向量生成与内容分析\nSpark 聚类及主题版本\nMySQL 数据与处理任务',
 '事件消费与 ES 索引维护\nBM25 / 语义 / RRF 检索\n兴趣与行为推荐\n观点比较和原文证据\nFastAPI 与 Vue 交互',
 ['数据与计算','检索与应用']), '按用户给出的分工截图抽象为上游和下游，没有虚构成员姓名。截图中的模块目录是早期规划，最终以当前services/collector、worker、indexer、api和apps/web为准。','用户参考截图12; 当前仓库目录',role='分工')

add('关键组件在项目中各有明确职责','附录 / 技术选型',rows([
 ('Python / feedparser','RSS 接入与字段解析；faster-whisper / PyAV 负责语音识别与音频解码。'),
 ('MySQL / Kafka','保存业务事实与任务状态；传递轻量事件，衔接增量索引。'),
 ('BGE-M3 / Spark','统一语义表示；MLlib KMeans 执行离线主题聚类。'),
 ('ES / FastAPI / Vue','文本向量召回；统一 API；原文、音频与知识探索交互。')
 ]),'参考截图中的HDFS、Spark Structured Streaming、Spark NLP、HBase和ALS属于规划或可选方案，本稿没有把它们当作已完成实现。说明具体技术选型的理由与用途，比扩充栈名更能体现理解。','pyproject.toml; apps/web/package.json; jobs/spark/topic_clustering.py',role='选型说明')

add('复现入口与答辩追问','附录 / 技术备查',[
 code('python -m services.cli check\npython scripts/verify_e2e.py\nspark-submit jobs/spark/topic_clustering.py \\\n  --input <DATABASE_URL> --output <PARQUET_PATH> \\\n  --run-id <RUN_ID> --k <K>',100,300,1720,31),
 rule(660),t('为什么不用每次查询都跑 Spark？',100,705,size=36,bold=True),t('Spark 负责更新全局主题与特征；在线召回读取已经建好的索引。',100,780,size=33),t('为什么用 RRF？',100,860,size=36,bold=True),t('通过排名融合两路结果，避免直接比较不同量纲的原始分数。',100,932,size=31)
 ],'命令中的数据库地址等使用占位符，不将任何真实密码写入PPT。复现需要已有依赖服务和正确配置，不会在生成PPT时重新下载模型或大规模运行音频任务。Spark入口参数按build_cluster_parser核对。','services/cli.py; scripts/verify_e2e.py; jobs/spark/topic_clustering.py',role='技术备查')

css=f'''*{{box-sizing:border-box}}html,body{{margin:0;width:1920px;height:1080px;overflow:hidden;background:{BG}}}body{{font-family:"Microsoft YaHei",sans-serif}}section{{position:relative;width:1920px;height:1080px;overflow:hidden}}p{{margin:0;white-space:pre-wrap}}.el{{position:absolute}}img{{object-fit:contain}}'''
for s in slides:
    parts=[]
    for e in s['els']:
        common=f'left:{e["x"]}px;top:{e["y"]}px;width:{e["w"]}px;'
        if e['type']=='text':
            parts.append(f'<p class="el txt" style="{common}font-size:{e["size"]}px;color:{e["color"]};font-weight:{700 if e["bold"] else 400};font-family:{e["font"]};line-height:{e["line"]}">{html.escape(e["text"])}</p>')
        elif e['type']=='rect':parts.append(f'<div class="el rect" style="{common}height:{e["h"]}px;background:{e["color"]}"></div>')
        else:parts.append(f'<img class="el" src="../{e["src"]}" style="{common}height:{e["h"]}px" alt="项目界面或技术示意图">')
    (SL/f'{s["n"]:02}.html').write_text(f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>{s["title"]}</title><style>{css}</style></head><body><section>{"".join(parts)}</section></body></html>',encoding='utf-8')

(ROOT/'deck-data.json').write_text(json.dumps(slides,ensure_ascii=False,indent=2),encoding='utf-8')
shell=Path('C:/Users/zks/.codex/skills/huashu-design/assets/deck_index.html').read_text(encoding='utf-8')
manifest=[dict(file=f'slides/{s["n"]:02}.html',label=s['title'],thumb=f'thumbs/{s["n"]:02}.jpg') for s in slides]
shell=re.sub(r'window.DECK_MANIFEST = \[.*?\];','window.DECK_MANIFEST = '+json.dumps(manifest,ensure_ascii=False)+';\nwindow.DECK_OVERVIEW="grid";',shell,flags=re.S)
shell=shell.replace('Deck · Multi-file Slide Index','PodcastArk · 播客方舟课程答辩')
(OUT/'index.html').write_text(shell,encoding='utf-8')
notes=['# PodcastArk 答辩讲稿与技术依据','主讲 31 页，附录 3 页。数据规模来自仓库已有验收快照。']
for s in slides:notes += [f'\n## {s["n"]:02} {s["title"]}',s['notes'],f'\n依据：{s["source"]}']
(OUT/'答辩讲稿与技术依据.md').write_text('\n\n'.join(notes),encoding='utf-8')
(ROOT/'form-notes.md').write_text('\n'.join(f'{s["n"]:02} {s["title"]}：角色={s["role"]}；观看=教室投影；温度=米白纸面与黑色正文；容量=单页主张与最多四组解释；母题=声音/文本的错位与对齐。' for s in slides),encoding='utf-8')
print(f'Built {len(slides)} HTML slides in {OUT}')
