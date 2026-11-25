from pathlib import Path
import json,html,re,shutil
from xml.sax.saxutils import escape

ROOT=Path(__file__).resolve().parent
REPO=ROOT.parent.parent
OUT=ROOT/'final'; AS=OUT/'assets'; SL=OUT/'slides'
for p in (OUT,AS,SL):p.mkdir(parents=True,exist_ok=True)
for p in (ROOT/'seed-assets').iterdir():
    if p.is_file():shutil.copy2(p,AS/p.name)
BASE=json.loads((ROOT/'base-data.json').read_text(encoding='utf-8'))
PAPER='#F3F0E5'; INK='#202123'; BLUE='#174F91'; RED='#BA3E2E'; WHITE='#FFFFFF'; GRAY='#54565B'; PALE='#E1E7EC'
slides=[]
def tx(s,x,y,w=1660,size=30,color=INK,bold=False,font='Microsoft YaHei',line=1.38):return dict(type='text',text=s,x=x,y=y,w=w,size=size,color=color,bold=bold,font=font,line=line)
def box(x,y,w,h,c):return dict(type='rect',x=x,y=y,w=w,h=h,color=c)
def ln(x,y,w,c=INK,h=2):return box(x,y,w,h,c)
def img(src,x,y,w,h):return dict(type='image',src=src,x=x,y=y,w=w,h=h)
def mono(s,x,y,w=1660,size=29,color=BLUE,line=1.6):return tx(s,x,y,w,size,color,font='Consolas',line=line)
def heading(s,x,y,w=770,c=BLUE,size=39):return tx(s,x,y,w,size,c,True)
def body(s,x,y,w=770,size=30,c=INK):return tx(s,x,y,w,size,c,line=1.55)
def takeaway(s,c=BLUE,y=930):return [box(85,y,1750,57,c),tx(s,110,y+8,1700,28,WHITE,True)]
def group(title,text,x,y,w=760,color=BLUE):return [heading(title,x,y,w,color),body(text,x,y+68,w)]
def add(n,title,els,layout,bg=PAPER,light=False,extra=''):
    src=BASE[n-1];fg=WHITE if light else INK; mut='#D8E2EE' if light else GRAY
    head=[tx(src['section'],85,40,1500,22,mut),tx(title,85,96,1750,63,fg,True,line=1.3),ln(85,205,1750,fg)] if n not in(1,31) else []
    footer=[tx('PodcastArk / 播客方舟',85,1032,1650,18,mut)]
    slides.append(dict(n=n,title=title,section=src['section'],els=head+els+footer,notes=src['notes']+'\n\n'+extra,source=src['source'],role=src['role'],layout=layout,bg=bg))

def dg(name,nodes,edges,w=1700,h=590):
    # draw.io online is unavailable in this environment; render the same graph as SVG.
    svg=[f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}"><defs><marker id="a" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8" fill="{INK}"/></marker></defs><rect width="100%" height="100%" fill="{PAPER}"/>']
    cells=['<mxCell id="0"/>','<mxCell id="1" parent="0"/>']; by={n[0]:n for n in nodes}
    for i,(a,b,label) in enumerate(edges):
        _,ax,ay,aw,ah,_,_=by[a];_,bx,byy,bw,bh,_,_=by[b]
        if byy>=ay+ah:x1,y1=ax+aw/2,ay+ah;x2,y2=bx+bw/2,byy
        elif bx<ax:x1,y1=ax,ay+ah/2;x2,y2=bx+bw,byy+bh/2
        else:x1,y1=ax+aw,ay+ah/2;x2,y2=bx,byy+bh/2
        svg.append(f'<path d="M{x1} {y1} L{x2} {y2}" stroke="{INK}" stroke-width="2" fill="none" marker-end="url(#a)"/>')
        if label:svg.append(f'<text x="{(x1+x2)/2}" y="{(y1+y2)/2-13}" text-anchor="middle" font-size="23" font-family="Microsoft YaHei" fill="{INK}">{escape(label)}</text>')
        cells.append(f'<mxCell id="e{i}" value="{escape(label)}" edge="1" parent="1" source="{a}" target="{b}" style="endArrow=block;strokeWidth=2;"><mxGeometry relative="1" as="geometry"/></mxCell>')
    for ident,x,y,nw,nh,text,c in nodes:
        svg.append(f'<rect x="{x}" y="{y}" width="{nw}" height="{nh}" fill="{PAPER}" stroke="{c}" stroke-width="3"/>')
        lines=text.split('\n'); yy=y+nh/2-(len(lines)-1)*20+10
        for j,s in enumerate(lines):svg.append(f'<text x="{x+nw/2}" y="{yy+j*40}" text-anchor="middle" font-size="28" font-family="Microsoft YaHei" fill="{c}">{escape(s)}</text>')
        cells.append(f'<mxCell id="{ident}" value="{escape(text).replace(chr(10),"&#xa;")}" vertex="1" parent="1" style="whiteSpace=wrap;html=0;rounded=0;fillColor={PAPER};strokeColor={c};fontColor={c};fontFamily=Microsoft YaHei;fontSize=28;"><mxGeometry x="{x}" y="{y}" width="{nw}" height="{nh}" as="geometry"/></mxCell>')
    svg.append('</svg>');(AS/f'{name}.svg').write_text(''.join(svg),encoding='utf-8');(AS/f'{name}.drawio').write_text('<mxfile><diagram name="'+name+'"><mxGraphModel><root>'+''.join(cells)+'</root></mxGraphModel></diagram></mxfile>',encoding='utf-8')
    return 'assets/'+name+'.png'

arch=dg('arch-v2',[
 ('rss',5,15,330,100,'RSS 来源\n结构化元数据',BLUE),('col',675,15,330,100,'Collector\n发现 / 规范化 / 去重',BLUE),('worker',1345,15,330,100,'Worker\n下载 / 转写 / 分析',RED),
 ('db',5,240,330,110,'MySQL\n任务与业务事实',BLUE),('spark',675,240,330,110,'Spark MLlib\n全局主题聚类',RED),('event',1345,240,330,110,'Kafka\n轻量事件',RED),
 ('ui',5,470,330,100,'Vue 3\n原文与音频联动',BLUE),('api',675,470,330,100,'FastAPI\n检索 / 推荐 / 观点',BLUE),('es',1345,470,330,100,'Elasticsearch\n全文与向量召回',RED)],
 [('rss','col','RSS / Atom'),('col','worker','任务链'),('col','db','入库'),('db','spark','JDBC'),('worker','event','事件'),('event','es','Indexer'),('db','api','查询'),('es','api','召回'),('api','ui','API')])
chain=dg('chain-v2',[
 ('a',5,30,350,120,'RSS 采集\n原始条目',BLUE),('b',450,30,350,120,'规范化与去重\nNormalizedEpisode',BLUE),('c',895,30,350,120,'流式下载\noriginal.audio',RED),('d',1340,30,350,120,'ASR 转写\n文本 + start / end',RED),
 ('e',1340,330,350,120,'片段落库\nSegment + 毫秒时间',RED),('f',895,330,350,120,'语义编码\n1024 维特征',RED),('g',450,330,350,120,'增量索引\nES 双索引',BLUE),('h',5,330,350,120,'应用读取\n搜索 / 推荐 / 回放',BLUE)],
 [('a','b','解析'),('b','c','创建任务'),('c','d','统一存储键'),('d','e','校验'),('e','f','批量'),('f','g','事件'),('g','h','查询')],h=500)

# 1: typography is a content-bearing motif, used only on the cover and section accents.
add(1,'播客方舟',[
 tx('大数据课程项目答辩',85,63,size=25),tx('播客\n方舟',76,157,1000,224,BLUE,True,line=1.08),tx('播客\n方舟',94,157,1000,224,RED,True,line=1.08),tx('播客\n方舟',85,157,1000,224,INK,True,line=1.08),
 box(1110,0,810,1080,BLUE),tx('声音中的\n知识索引',1190,234,650,77,WHITE,True,line=1.32),tx('PodcastArk',1190,487,650,54,WHITE,True,font='Georgia'),body('让长音频可检索、可关联、可回听。\n把问题、原文与声音放在同一条时间线上。',1190,620,640,32,WHITE),tx('增量采集 / 本地转写\n语义检索 / 观点溯源',1190,825,640,30,WHITE,line=1.6),ln(85,820,920,h=7),tx('基于大数据与智能分析的\n播客内容发现平台',85,864,940,39,bold=True,line=1.45)
 ],'双色分割 / 错位大字')

add(2,'搜索对象，应当深入到一段知识',[
 tx('“我想知道这个问题，\n但不知道哪一期、哪一分钟讲过。”',85,277,1650,54,bold=True,line=1.5),
 box(85,495,590,395,BLUE),tx('传统内容发现',120,525,510,37,WHITE,True),body('输入节目名或关键词\n得到一张单集列表\n打开长音频继续寻找\n用户自己判断相关位置',120,610,500,31,WHITE),
 heading('项目需要补上的环节',765,520,1000,RED),body('内容发现：问题表达与标题词汇可能不同。\n信息定位：单集相关不等于每一分钟都相关。\n知识关联：相近主题散落在不同单集与来源。\n持续更新：新增节目应进入相同处理链路。',765,603,1040,31),
 tx('设计目标：检索结果同时给出片段原文、来源和可收听的时间位置。',85,940,size=30,color=RED,bold=True)
 ],'问题引语 / 对照叙事')

els=[]
for x,title,sub,txt,c in [(85,'智能推荐','不知道听什么','兴趣标签启动；结合近期搜索与收听位置，推荐可以解释的内容片段。',BLUE),(680,'语义搜索','知道要找什么','关键词与语义两路召回；按片段返回高亮、时间区间及直接播放入口。',RED),(1275,'知识探索','想继续追问什么','围绕全局主题关联内容；以明确命题组织可核验的原文观点。',BLUE)]:
    els += [heading(title,x,285,510,c,49),tx(sub,x,376,510,29,GRAY,True),ln(x,438,510,c,5),body(txt,x,485,510,34),body('输入：'+('兴趣与行为' if title=='智能推荐' else '查询语句' if title=='语义搜索' else '主题与命题')+'\n输出：'+('片段与理由' if title=='智能推荐' else '命中与时间戳' if title=='语义搜索' else '关系与证据'),x,695,510,28)]
els += [box(85,876,1750,111,BLUE),tx('共享底座',115,894,270,35,WHITE,True),tx('RSS 采集　音频转写　片段模型　语义向量　主题版本　增量索引',420,903,1360,30,WHITE)]
add(3,'三种用户入口，复用同一套数据能力',els,'三栏能力展开 / 蓝色底座')

add(4,'从 318 集音频，展开到 26.9 万个片段',[
 tx('268,880',76,262,1230,199,BLUE,True,font='Arial',line=1.15),tx('片段级检索单元',85,503,1100,48,bold=True),
 box(1280,250,555,637,BLUE),tx('已有验收快照',1315,280,480,29,WHITE,True),tx('318',1315,352,480,103,WHITE,True,font='Arial'),tx('集单集内容',1315,495,480,28,WHITE),tx('311.24',1315,575,480,96,WHITE,True,font='Arial'),tx('小时音频',1315,714,480,28,WHITE),tx('来源：仓库下游验收记录',1315,812,480,23,WHITE),
 heading('展开后的数据资产',85,643,1080,RED),body('每个片段绑定原文、来源与时间戳。\n每个片段拥有可检索的 1024 维向量。\n元数据索引与片段索引服务不同粒度的查询。',85,718,1090,34),
 tx('向量覆盖与索引覆盖：268,880 / 268,880',85,938,1730,34,RED,True)
 ],'规模主图 / 证据侧栏')

add(5,'数据规模与计算分工共同体现大数据',[
 heading('数据在三个层面展开',85,268,850),
 body('形态：RSS、音频、文本、时间戳、向量、主题关系。\n粒度：播客来源组织单集，单集继续拆为可定位片段。\n更新：历史存量批处理与新增内容任务并存。',85,346,850,32),
 tx('275,333,120',1010,282,820,82,RED,True,font='Arial'),tx('268,880 个片段 × 1024 个向量分量',1010,405,800,29),body('float32 原始数值载荷约 1.03 GiB。\n这只是向量分量计算，尚未包含文本、\n数据库组织与搜索索引的额外开销。',1010,490,800,30),
 ln(85,680,1750),heading('为什么需要不同计算路径',85,731,620,RED),body('Worker：增量到来即处理，避免请求等待整集转写。\nSpark：全局聚类和特征组织，统一分析存量片段。\nElasticsearch：读取预构建索引，承担在线候选召回。',780,725,1030,31)
 ],'数据推导 / 计算分工',extra='向量载荷是按数据规模推算的原始float32数值大小，属于计算值，不是磁盘或内存实测。')

add(6,'架构围绕在线服务、异步任务与离线计算分工',[
 img(arch,85,260,1750,607),tx('MySQL 保存业务事实与任务状态',85,900,860,29,BLUE,True),tx('Kafka 传轻量事件，Indexer 负责衔接',1010,900,820,29,RED,True),tx('Spark 产出全局主题，在线查询读取预构建结果；音频文件通过统一存储键交接。',85,957,1730,28)
 ],'全幅架构 / 依赖说明')

add(7,'主链路每一步，都留下明确的数据产物',[
 img(chain,85,267,1750,515),
 heading('持续更新的关键',85,832,620,RED),body('新增单集进入任务链；失败按任务类型恢复。\n数据库保留可重建内容，索引器从当前快照刷新文档。',710,821,1100,31),
 tx('统一追踪标识：podcast_id / episode_id / segment_id',85,958,1730,29,BLUE,True)
 ],'带产物流转图 / 追踪标识')

add(8,'RSS 抓取：从公开 Feed 到新增单集任务',[
 box(85,263,810,626,BLUE),tx('输入：RSS 条目（字段示意）',120,292,735,29,WHITE,True),mono('title: "Episode title"\nguid:  "stable-entry-id"\nenclosure.url: "https://…/audio.mp3"\npublished: …\nitunes_duration: "01:02:30"',120,375,735,29,WHITE,1.8),tx('enclosure 定位音频；GUID 识别源内单集。',120,788,735,26,WHITE),
 heading('抓取与调度',985,280,850,RED),body('httpx 获取 RSS / Atom，feedparser 解析字段。\n连接超时 5 秒，读取超时 10 秒。\n首轮回填与后续轮询复用同一编排。',985,355,840,31),heading('入库与交接',985,565,850,BLUE),body('规范化后区分 new / existing / skipped。\n只为新增单集创建下载与事件发布任务。\n逐 Feed 独立事务：一源失败，其余源继续。',985,645,840,31)
 ]+takeaway('稳定识别新增条目，完成从 RSS 字段到后继任务的自动交接。'),'字段样本 / 处理解释',extra='RSS字段示意采用占位值，格式转换与超时参数来自当前代码。')

add(9,'清洗示例：把异构字段变成稳定的数据契约',[
 heading('原始条目',85,270,800,RED),mono('guid:     <missing>\nid:       "feed-entry-17"\nduration: "01:02:30"\nlink:     "https://…/episode"',85,350,800,30),
 heading('规范化结果',1000,270,830,BLUE),mono('guid:         "feed-entry-17"\nduration_sec: 3750\npublished_at: UTC datetime\nepisode_id:   hash(podcast_id, guid)',1000,350,830,30),
 ln(85,665,1750),heading('标识补齐',85,710,510,BLUE),body('guid / id / link 逐级回退。\n仍缺失时，从来源、标题与\n音频地址生成稳定替代值。',85,780,510,29),heading('重复识别',680,710,510,RED),body('同一 GUID 保留首次出现。\n跨轮次识别已存在单集，\n避免重复创建处理任务。',680,780,510,29),heading('无效数据隔离',1275,710,550,BLUE),body('缺少 audio_url 直接跳过。\n不可解析的时间或时长保留空值，\n不把异常字段猜成有效结果。',1275,780,550,29)
 ],'输入输出对照 / 规则解释',extra='原始条目为规则演示，3750为01:02:30转秒的计算值；并非宣称某个真实单集具有这些ID。')

add(10,'音频下载：围绕大文件、重试和完整性设计',[
 tx('64 KiB',85,285,720,94,BLUE,True,font='Arial'),tx('按块读取，而非一次加载整段音频',85,415,760,32,bold=True),body('默认上限 200 MiB / 文件。\n下载前检查可用磁盘空间。\n核对 Content-Length 与实际字节数。\n任何异常都清理临时文件。',85,510,780,32),
 heading('落盘路径与原子替换',985,285,850,RED),mono('audio/{podcast_id}/\n  {episode_id}/original.<ext>',985,375,830,31),body('初始地址和每次重定向都校验目标。\n明显非音频的响应不会交给识别引擎。\n临时文件写完后原子替换正式文件。\n转写器按相同 AudioStore 键定位资源。',985,540,830,31),
 ln(85,850,1750),tx('避免半成品',85,890,500,37,RED,True),tx('失败可重试；确定性路径与幂等覆盖保证后续任务能稳定找到音频。',610,897,1200,29)
 ],'参数主视觉 / 存储机制')

add(11,'本地语音识别：模型配置、解码与时间输出',[
 tx('faster-whisper',85,263,1690,93,WHITE,True),tx('把长音频变成带时间位置的片段文本',85,397,1700,39,WHITE),
 heading('推理配置',85,520,510,WHITE),body('默认模型：small\n设备：CPU\n计算类型：INT8\n启动时加载，处理时复用引擎',85,598,510,31,WHITE),
 heading('音频与输出',680,520,510,WHITE),body('PyAV 完成音频解码\n自动识别或指定语言\nsegment.start / end\nsegment.text',680,598,510,31,WHITE),
 heading('执行与测量',1275,520,550,WHITE),body('运行在独立 Worker\n物化惰性分段生成器\ntranscribe_ms 计入全部识别\n结果交给 Runner 统一落库',1275,598,550,31,WHITE),
 ln(85,884,1750,WHITE),tx('这一步的核心产物：文本 + 来源单集 + 片段起止时间。',85,929,1730,31,WHITE,True)
 ],'整版钴蓝 / 三段技术展开',bg=BLUE,light=True)

# A real segment provides concrete timing and field names, without inventing ASR accuracy.
sample=None
with (REPO/'podcastark-handover/segment_index.json').open(encoding='utf-8') as f:
    for i,line in enumerate(f):
        r=json.loads(line)['_source']
        if 55<len(r.get('text',''))<150 and 'memory' in r['text'].lower():sample=r;break
        if i>40000:break
if sample is None:raise RuntimeError('No suitable real transcript sample')
(AS/'real-segment.json').write_text(json.dumps(sample,ensure_ascii=False,indent=2),encoding='utf-8')
add(12,'时间戳是文本、检索与播放器的共同坐标',[
 heading('一条真实导出的片段',85,269,1690,BLUE),tx(sample['text'],85,351,1730,39,bold=True,line=1.45),
 box(85,526,820,207,BLUE),tx('索引中保存',120,552,740,28,WHITE,True),mono(f'start_ms: {sample["start_ms"]}\nend_ms:   {sample["end_ms"]}',120,606,740,34,WHITE),
 heading('从引擎输出到定位入口',1000,532,830,RED),mono('start_ms = round(start × 1000)\nend_ms   = round(end × 1000)\nt = floor(start_ms / 1000)',1000,608,830,31),
 body('输出校验：空结果、空分段和 end_ms ≤ start_ms 被拒绝。\n片段写入成功后，创建 ANALYZE 任务，继续编码与分析。',85,790,1730,31),
 tx('毫秒是存储单位；时间位置让同一段文本可以被检索、被引用，也可以被回听。',85,939,1730,29,RED,True)
 ],'真实片段样本 / 时间换算',extra='片段原文与毫秒值来自当前导出NDJSON，完整来源保存在assets/real-segment.json。')

state=dg('state-v2',[
 ('a',5,15,220,90,'DISCOVERED',BLUE),('b',285,15,220,90,'QUEUED',BLUE),('c',565,15,260,90,'DOWNLOADING',BLUE),('d',885,15,260,90,'TRANSCRIBING',RED),('e',1205,15,250,90,'TRANSCRIBED',RED),
 ('f',1205,230,250,90,'ANALYZING',RED),('g',885,230,260,90,'INDEXED',BLUE),('h',285,230,220,90,'FAILED',RED)],
 [('a','b',''),('b','c',''),('c','d',''),('d','e',''),('e','f',''),('f','g',''),('c','h','失败分支')],w=1500,h=350)
add(13,'长流程依靠状态机和短事务恢复执行',[
 img(state,85,260,1750,408),
 heading('领取',85,720,510,BLUE),body('短事务将任务标为 RUNNING，\n提交后释放事务。\n任务类型决定具体 Processor。',85,790,510,29),
 heading('执行',680,720,510,RED),body('下载、转写与分析在事务外执行。\n避免慢任务长期占用数据库锁。\n处理器返回结果，不直接 commit。',680,790,510,29),
 heading('收尾',1275,720,550,BLUE),body('事务内保存结果并创建后继任务。\n瞬时故障进入重试；过期 RUNNING\n可回收，确定性错误直接失败。',1275,790,550,29)
 ],'状态图 / 事务边界')

add(14,'Kafka 事件与数据库快照共同驱动增量索引',[
 box(85,264,810,596,BLUE),tx('事件信封（字段示意）',120,294,730,29,WHITE,True),mono('{\n  "event_type": "IndexUpdated",\n  "version": 1,\n  "event_id": "…",\n  "payload": {\n    "episode_id": "…"\n  }\n}',120,370,730,28,WHITE,1.55),
 heading('元数据先可见',985,278,850,RED),body('EpisodeDiscovered 触发 episode_index 更新，\n无需等全部片段分析完成。',985,351,840,30),heading('完整片段随后到达',985,480,850,BLUE),body('IndexUpdated 触发读取当前 MySQL 快照，\n检查片段与向量完整性，再更新双索引。',985,553,840,30),heading('写成功，再提交消费位置',985,681,850,RED),body('确定性文档 ID 使重复投递安全覆盖。\n重放读取最新事实，不依赖消息保存历史大对象。',985,754,840,30)
 ]+takeaway('原文和向量不进入 Kafka，消息保持轻量，数据事实留在可追踪存储中。'),'事件信封 / 消费语义')

add(15,'存储模型围绕“来源、片段、特征与证据”展开',[
 heading('业务事实层',85,269,720,BLUE),mono('Podcast\n  podcast_id / rss_url\nEpisode\n  episode_id / guid / status\nSegment\n  segment_id / start_ms / end_ms / text',85,352,800,29),
 heading('特征与分析层',1000,269,830,RED),mono('VectorEmbedding\n  ref_id / kind / model / dim\nSegmentTopic\n  segment_id / topic_id / release_id\nClaim\n  evidence_text / confidence / segment_id',1000,352,830,29),
 ln(85,755,1750),heading('双索引的不同服务对象',85,800,720,BLUE),body('episode_index：单集发现与元数据搜索。\nsegment_index：片段全文、向量召回与时间定位。\nMySQL 保留来源与关系，ES 文档可以从快照重建。',850,795,980,30)
 ],'数据字典 / 索引分工')

add(16,'同一语义表示，复用于检索、推荐和聚类',[
 tx('1024',75,260,900,175,BLUE,True,font='Arial',line=1.1),tx('维语义表示',85,468,800,48,bold=True),mono('v = [v₁, v₂, …, v₁₀₂₄]',85,573,830,38),body('查询和文档采用同一 BGE-M3 编码器。\nL2 归一化后送入 cosine 召回。\n向量携带 model、dim 与来源片段 ID。',85,687,830,31),
 box(1000,262,835,590,BLUE),tx('项目编码配置',1035,295,760,34,WHITE,True),mono('batch_size = 16\nmax_length = 1024\nnormalize_embeddings = True\nconvert_to_numpy = True',1035,390,760,30,WHITE,1.9),tx('模型延迟加载并缓存；自动优先 CUDA，\n不可用时采用 CPU，文档与查询共享配置。',1035,719,760,28,WHITE,line=1.6)
 ]+takeaway('统一特征空间减少重复编码，也让主题与用户兴趣可以映射到同一内容集合。'),'向量主视觉 / 配置拆解')

add(17,'Spark 将片段向量组织成全局主题',[
 heading('JDBC 输入与特征准备',85,270,830,BLUE),mono('segments JOIN episodes\nJOIN vector_embeddings\nWHERE kind = "SEGMENT"',85,350,830,31),body('BLOB 解码为 MLlib VectorUDT。\n过滤缺失、长度错、NaN 和全零向量。\nNormalizer(p=2) 生成 features 列。',85,555,830,30),
 heading('训练与结果写出',1000,270,830,RED),mono('KMeans(\n  featuresCol="features",\n  predictionCol="cluster",\n  k=k, seed=42, maxIter=20\n).fit(features)',1000,350,830,29),body('每个片段获得 cluster；每个簇拥有质心。\n主题命名使用有界文本采样。\n片段归属写回 JDBC，主题摘要输出 Parquet。',1000,655,830,30)
 ]+takeaway('模型的输入、聚类标签与输出表都进入同一发布流程，离线计算服务在线知识探索。'),'代码与数据解释 / 训练流程')

execmap=dg('executors-v2',[
 ('d',5,30,350,125,'Driver\n任务编排 / 主题命名',BLUE),('e1',670,30,350,125,'DataFrame / MLlib\n向量过滤与聚类',RED),('e2',1335,30,350,125,'分区写出\nsegment_topics',BLUE),
 ('s',670,325,350,125,'受控返回 Driver\n每簇至多 200 条文本',RED),('p',1335,325,350,125,'Parquet 摘要\n主题级结果',BLUE)],
 [('d','e1','计算计划'),('e1','e2','片段归属'),('e1','s','有限采样'),('e2','p','摘要')],h=490)
add(18,'扩展性设计：全量留在计算层，Driver 只接收必要样本',[
 img(execmap,85,260,1750,505),body('Window.partitionBy("cluster") 限制命名样本。\n不会把所有片段文本一次 collect 到 Driver。',85,807,850,30),body('assignments.write.jdbc 按分区输出片段归属。\n在线查询读取已经发布的主题，不重新执行聚类。',1000,807,830,30)
 ]+takeaway('规模扩大时，重点控制数据回传与写出方式，而不是仅增加组件名称。',y=947),'执行层关系图 / 有界数据回传')

add(19,'主题发布与搜索索引各自版本化，再协调更新',[
 heading('主题结果发布',85,278,830,BLUE),body('新结果写入 STAGING，带 run_id / release_id。\n校验主题、质心和片段归属的一致性。\nMySQL 事务切换活动主题指针。',85,358,830,31),mono('STAGING    PUBLISHED\nrelease_id 固定一组主题归属',85,585,830,30),
 heading('搜索版本切换',1000,278,830,RED),body('创建新版本 episode / segment 物理索引。\n复用在线映射和文档构建逻辑批量写入。\n校验文档数量后，双别名单请求原子切换。',1000,358,830,31),mono('episode_index_vN\nsegment_index_vN\n共享版本号，旧物理索引保留',1000,585,830,30),
 ln(85,790,1750),heading('恢复策略',85,841,510,RED),body('ES 重建失败记录 index_status 与错误信息，允许幂等重试补齐。\n版本切换让离线更新具有明确边界，旧索引保留回滚入口。',610,835,1200,30)
 ],'双轨更新 / 发布策略')

els=[]
for x,title,meaning,tech,output,c in [(85,'关键词','原文中出现了明确术语','IK 分词 + BM25\n正文 text^3，标题辅助','擅长术语精确命中',BLUE),(680,'语义','表达不同，但问题相近','BGE-M3 编码查询\ncosine kNN 召回片段','擅长相关语义表达',RED),(1275,'混合','两种信号共同决定候选顺序','segment_id 合并候选\n应用侧 RRF 排序融合','兼顾词汇与语义信号',BLUE)]:
    els += [tx(title,x,275,510,64,c,True),body(meaning,x,381,510,31),ln(x,475,510,c,5),mono(tech,x,525,510,28,c),body(output,x,685,510,30),body('统一输出\n原文 / 来源 / 起止时间\n高亮 / 分数 / jump_url',x,781,510,27)]
add(20,'三种召回方式，对应不同的信息表达',els,'三种检索并列 / 输出合同')

els=[tx('RRF(d) = Σ 1 / (60 + rankᵢ(d))',85,268,1730,62,BLUE,font='Georgia'),body('按排名融合，无需把 BM25 与 cosine 原始分数直接相加。\nrank 从 1 开始；某一路未出现的片段，不累计该路得分。',85,377,1730,31),ln(85,500,1750)]
for x,txt,w in [(85,'片段',200),(400,'关键词排名',330),(850,'语义排名',330),(1300,'融合得分',500)]:els+=[tx(txt,x,535,w,29,INK,True)]
for yy,vals in [(607,('A','1','3','0.03227')),(683,('B','2','1','0.03252')),(759,('C','3','未召回','0.01587'))]:
    for x,v,w in zip([85,400,850,1300],vals,[200,330,330,500]):els+=[tx(v,x,yy,w,32,INK,bold=v=='B',font='Microsoft YaHei')]
    els+=[ln(85,yy+58,1750,'#AAA69E',1)]
els += [tx('示例排序：B 优于 A，C 只有单路贡献。',85,884,1730,34,RED,True),tx('计算示例，用于解释算法；不是相关性实验结果。',85,954,1730,24,GRAY)]
add(21,'RRF 推演：两路排名怎样改变最终顺序',els,'公式推演 / 排名算例')

add(22,'真实检索结果，把答案与声音入口放在一起',[
 img('assets/search-desktop.png',85,260,1200,750),
 heading('查询与模式',1360,277,475,BLUE,34),body('memory 查询得到片段级结果。\n相同搜索入口可以切换\n关键词、语义和混合模式。',1360,344,475,28),
 heading('原文与上下文',1360,520,475,RED,34),body('高亮文本解释命中位置，\n节目和单集标题保留背景。\n时间区间说明内容在哪。',1360,587,475,28),
 heading('立即定位收听',1360,765,475,BLUE,34),body('“播放片段”把用户带到\n相关音频位置，而非从头听。',1360,832,475,28)
 ],'大幅界面 / 三处功能解剖')

add(23,'从搜索命中，到音频与原文同步定位',[
 box(85,260,650,677,BLUE),heading('一个时间坐标贯穿前后端',120,290,580,WHITE,34),mono('start_ms = 1,973,000\nt = floor(start_ms / 1000)\n?t=1973',120,390,580,29,WHITE),body('结果携带 jump_url。\n详情页读取 t 参数并 seek。\nPlayerBar 以 timeupdate 回写位置。\n原文视图读取当前播放时间。',120,607,580,29,WHITE),tx('32:53 对应 1973 秒（换算示例）',120,854,580,23,WHITE),
 img('assets/episode-desktop.png',800,260,1035,647),tx('长单集同样需要分页定位：既有验收覆盖 762 段单集的后段原文。',800,943,1035,25,RED,True)
 ],'时间解剖 / 交互界面')

add(24,'推荐结合用户兴趣与实际收听位置',[
 heading('近期行为进入内容表示',85,273,830,BLUE),body('兴趣标签提供冷启动方向。\n搜索与收听各最多取 3 条去重后的近期行为。\n收听位置前 10 秒内，读取重叠片段向量。',85,353,830,31),
 tx('v_listen = Σ(wᵢ × vᵢ) / Σwᵢ',85,581,830,43,BLUE,font='Georgia'),body('wᵢ 是片段与已播放窗口的重叠毫秒数。\n片段贡献由实际覆盖时长决定。',85,679,830,30),
 box(1000,263,835,628,RED),tx('从候选到最终推荐',1035,294,760,37,WHITE,True),body('语义召回内容相近的候选片段。\n行为推荐过滤已听过单集，并设置分数门槛。\n同一单集优先只保留强相关片段。\n跨播客设置多样性限额，必要时补足结果。\n每项返回 reason、来源和音频时间。',1035,391,760,30,WHITE),tx('优势：基于可解释的内容证据做推荐，\n适合早期行为数据有限的项目阶段。',1035,738,760,29,WHITE,line=1.6)
 ]+takeaway('同一语义特征同时服务检索和兴趣匹配，减少多套表示重复维护。'),'推荐公式 / 候选整合')

graph=dg('knowledge-v2',[
 ('t',5,215,330,130,'主题节点\n全局聚类结果',BLUE),('e1',675,15,330,110,'单集 A\n主题相关内容',BLUE),('e2',675,425,330,110,'单集 B\n主题相关内容',BLUE),('s1',1340,15,350,110,'片段 A\n原文 + 时间戳',RED),('s2',1340,425,350,110,'片段 B\n原文 + 时间戳',RED),('p',675,215,330,130,'明确命题\n比较立场与论据',RED)],
 [('t','e1','关联'),('t','e2','关联'),('e1','s1','定位'),('e2','s2','定位'),('t','p','追问')])
add(25,'知识探索把主题、单集与原文证据串起来',[
 img(graph,85,260,1750,607),body('主题结构提供导航入口；点击内容时始终可以回到原始片段。',85,906,1730,31),tx('关系示意：A、B 为结构说明，不代表已观测到的真实观点冲突。',85,971,1730,23,GRAY)
 ],'知识关系主图 / 导航说明')

add(26,'观点比较围绕命题建立可核验的立场',[
 heading('输入与证据筛选',85,265,830,BLUE),body('用户先提出明确命题，系统检索候选观点。\n引用在转写原文中经过规范化子串核验。\n最短引用与规则评分门槛过滤弱证据。\n每个播客最多取 2 条，避免单一来源占满候选。',85,347,830,30),
 heading('LLM 分类与结果复核',1000,265,830,RED),body('只使用给定命题和已检索原文判断立场。\n返回 claim_id、stance 与精确 quote。\nquote 必须再次匹配证据文本。\n输出同时保留单集、segment_id 和 jump_url。',1000,347,830,30),
 box(85,686,1750,202,INK),tx('“disagree”本身不能说明反对什么。',120,710,1660,40,WHITE,True),tx('只有相对于同一个命题，来自不同来源的支持与反对才构成可比较的观点。',120,791,1660,29,WHITE),
 tx('核心价值：观点结论有原文约束，比较过程保留声音的来源与位置。',85,947,1730,32,RED,True)
 ],'双列机制 / 强调命题')

add(27,'验收证据覆盖规模、检索、定位与重放',[
 box(85,265,815,618,RED),tx('增量重放记录',120,294,740,35,WHITE,True),mono('ok: true\nreplayed_events: 4\nsegments_before: 268880\nsegments_after:  268880\npreserved_topic_ids: [ … ]\ncommitted_offsets: [ … ]',120,391,740,30,WHITE,1.8),
 heading('覆盖不变量',1000,278,830,RED),body('片段、向量和索引数量一致。\n重复事件不会增加重复片段。\n重放保留既有主题 ID。',1000,355,830,31),heading('功能验收',1000,565,830,BLUE),body('BM25、语义和混合查询均能返回结果。\n兴趣推荐返回片段与解释。\n762 段单集的后段分页仍可定位。\n元数据索引覆盖已入库单集。',1000,645,830,30)
 ]+takeaway('数据快照和重复执行记录共同说明：功能可以落地，处理结果可以被追踪。'),'验收记录 / 不变量解释')

add(28,'创新来自场景粒度、证据约束与数据工程协作',[
 tx('可定位',85,263,530,76,BLUE,True),tx('可解释',680,263,530,76,RED,True),tx('可持续更新',1275,263,560,66,BLUE,True),
 heading('片段级时间感知检索',85,402,530,BLUE,34),body('把查询结果连接到音频位置。\n共享 start_ms / end_ms，\n使搜索、原文和播放器一致。',85,490,530,31),
 heading('证据约束的命题比较',680,402,530,RED,34),body('跨来源观点围绕同一命题判断。\n引用经过原文复核，\n结论携带来源和时间位置。',680,490,530,31),
 heading('增量与离线结果协作',1275,402,560,BLUE,34),body('新单集通过任务与事件更新。\n全局主题由 Spark 批处理产出，\n按版本交给在线应用读取。',1275,490,560,31),
 ln(85,730,1750),heading('一套语义表示，支撑多种能力',85,780,1730,RED,42),body('BGE-M3 片段向量复用于召回、推荐与聚类。课程项目的创新重点，是把成熟算法组织成完整的知识发现闭环。',85,866,1730,31)
 ],'三组论证 / 强化主题词')

add(29,'完整的数据与交互链路形成项目优势',[
 heading('用户侧的价值',85,270,830,BLUE),body('从标题列表深入片段内容，减少再次寻找原文的步骤。\n推荐理由对应内容与近期行为，便于理解。\n原文高亮、时间区间与播放入口在同一结果中。\n主题与观点探索为收听后的继续追问提供入口。',85,352,830,31),
 heading('工程侧的支撑',1000,270,830,RED),body('稳定 ID 贯穿采集、任务、片段和搜索文档。\n长耗时计算位于独立 Worker，不占在线请求事务。\nKafka 事件可重放，ES 文档按确定性 ID 覆盖。\n主题与索引保留版本，失败可以追踪和重建。',1000,352,830,31),
 box(85,727,1750,160,BLUE),tx('输入可追踪　处理可恢复　特征可复用　结果可回听',120,772,1660,42,WHITE,True),
 tx('这些优势分别落实到数据模型、事务边界、消费顺序和前端交互中。',85,948,1730,31,RED,True)
 ],'价值对工程 / 整版主张')

add(30,'现场演示用一个问题串联整条数据链',[
 img('assets/home-desktop.png',85,266,535,334),img('assets/search-desktop.png',693,266,535,334),img('assets/episode-desktop.png',1300,266,535,334),
 heading('发现内容',85,652,535,BLUE),body('从兴趣入口展示推荐理由。\n解释用户与内容之间的连接。',85,725,535,30),
 heading('定位知识',693,652,535,RED),body('输入已验收查询，切换检索模式。\n查看命中原文和片段来源。',693,725,535,30),
 heading('回到声音',1300,652,535,BLUE),body('播放片段，观察定位与原文联动。\n再用数据中心解释处理状态。',1300,725,535,30)
 ]+takeaway('讲解顺序：先让老师看懂用户价值，再回到数据规模、算法与工程实现。'),'三幅真实界面 / 演示叙事')

add(31,'让知识回到声音',[
 tx('让知识\n回到声音。',76,150,1740,178,BLUE,True,line=1.14),tx('让知识\n回到声音。',94,150,1740,178,WHITE,True,line=1.14),tx('让知识\n回到声音。',85,150,1740,178,INK,True,line=1.14),
 ln(85,661,1750,WHITE,7),tx('PodcastArk / 播客方舟',85,724,1730,58,WHITE,True),tx('大数据处理组织长音频，语义分析连接知识，时间戳保留原文来源。',85,844,1730,36,WHITE),tx('项目讨论与技术问答',85,952,1730,26,WHITE)
 ],'红色终章 / 错位大字',bg=RED,light=True)

add(32,'上游与下游以稳定数据契约协作',[
 heading('数据与计算',85,269,830,BLUE),body('RSS 接入、规范化、音频下载与 ASR 转写。\n片段、时间戳、摘要和语义向量持久化。\nSpark 主题聚类与版本发布。\n任务状态与事件发布贯穿处理链。',85,350,830,31),
 heading('检索与应用',1000,269,830,RED),body('消费事件，更新单集与片段索引。\n实现三种检索与可解释内容推荐。\n观点比较保留原文引用与音频位置。\n通过 FastAPI 和 Vue 组织完整交互。',1000,350,830,31),
 ln(85,704,1750),heading('交接边界',85,757,510,BLUE),body('Episode / Segment / Vector / Topic 数据结构统一。\n事件只传标识；下游读取当前快照，不重新转写或生成向量。\n接口返回结构与前端类型共同维护在 packages/contracts。',610,752,1200,30)
 ],'职责边界 / 数据契约')

add(33,'技术选型同时考虑输入、产出与运行成本',[
 tx('技术',85,265,420,29,bold=True),tx('输入与主要处理',560,265,650,29,bold=True),tx('产出与服务对象',1280,265,550,29,bold=True),ln(85,320,1750),
 *[e for y,a,b,c in [
 (350,'httpx / feedparser','RSS 请求、解析与字段规范化','新增单集与处理任务'),
 (445,'faster-whisper / PyAV','本地音频解码与语音识别','带时间戳的文本片段'),
 (540,'BGE-M3','文本与查询批量编码、归一化','检索 / 推荐 / 聚类共用向量'),
 (635,'Spark MLlib','向量清洗、KMeans、分区写出','全局主题与片段归属'),
 (730,'MySQL / Kafka / ES','业务事实、任务事件、搜索文档','可持续更新的在线数据'),
 (825,'FastAPI / Vue / Pinia','统一 API 与页面、播放状态管理','用户可操作的知识发现闭环')]
 for e in [tx(a,85,y,420,29,bold=True),tx(b,560,y,650,28),tx(c,1280,y,550,28),ln(85,y+70,1750,'#AAA69E',1)]]
 ],'黑字无填充 / 技术对照表')

add(34,'技术追问与复现入口',[
 heading('为什么在线查询不跑 Spark？',85,270,830,BLUE,34),body('Spark 用于全局主题与离线特征组织；\n在线请求读取预构建的向量和搜索索引。',85,346,830,30),
 heading('为什么使用 RRF？',1000,270,830,RED,34),body('按排名融合两路结果，\n避免直接相加不同量纲的相关性分数。',1000,346,830,30),
 heading('为什么保留片段时间戳？',85,514,830,RED,34),body('同一原文需要被搜索、引用与收听；\n时间坐标使这些入口共享同一定位依据。',85,590,830,30),
 heading('重复执行怎样避免重复数据？',1000,514,830,BLUE,34),body('稳定 ID、条件入队、原子替换与确定性文档 ID，\n共同支撑任务恢复和事件重复投递。',1000,590,830,30),
 ln(85,756,1750),mono('python -m services.cli check\npython scripts/verify_e2e.py\nspark-submit jobs/spark/topic_clustering.py --input <DB> --output <PATH> --run-id <ID> --k <K>',85,804,1730,25)
 ],'问答矩阵 / 复现命令')

css=f'''*{{box-sizing:border-box}}html,body{{margin:0;width:1920px;height:1080px;overflow:hidden}}body{{font-family:"Microsoft YaHei",sans-serif}}section{{position:relative;width:1920px;height:1080px;overflow:hidden}}p{{margin:0;white-space:pre-wrap}}.el{{position:absolute}}img{{object-fit:contain}}'''
for s in slides:
    parts=[]
    for e in s['els']:
        pos=f'left:{e["x"]}px;top:{e["y"]}px;width:{e["w"]}px;'
        if e['type']=='text':parts.append(f'<p class="el txt" style="{pos}font-size:{e["size"]}px;color:{e["color"]};font-weight:{700 if e["bold"] else 400};font-family:{e["font"]};line-height:{e["line"]}">{html.escape(e["text"])}</p>')
        elif e['type']=='rect':parts.append(f'<div class="el rect" style="{pos}height:{e["h"]}px;background:{e["color"]}"></div>')
        else:parts.append(f'<img class="el" src="../{e["src"]}" style="{pos}height:{e["h"]}px" alt="界面或技术图">')
    (SL/f'{s["n"]:02}.html').write_text(f'<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>{s["title"]}</title><style>{css}body{{background:{s["bg"]}}}</style><section>{"".join(parts)}</section></html>',encoding='utf-8')
(ROOT/'deck-data.json').write_text(json.dumps(slides,ensure_ascii=False,indent=2),encoding='utf-8')
shell=(ROOT.parent/'final/index.html').read_text(encoding='utf-8')
manifest=[dict(file=f'slides/{s["n"]:02}.html',label=s['title'],thumb=f'thumbs/{s["n"]:02}.jpg') for s in slides]
shell=re.sub(r'window.DECK_MANIFEST = \[.*?\];','window.DECK_MANIFEST = '+json.dumps(manifest,ensure_ascii=False)+';',shell,flags=re.S)
(OUT/'index.html').write_text(shell,encoding='utf-8')
notes=['# PodcastArk 答辩讲稿与技术依据（内容与版式重制 v2）','保持34页；31页主讲，3页技术附录。']
for s in slides:notes += [f'\n## {s["n"]:02} {s["title"]}',s['notes'],f'依据：{s["source"]}']
(OUT/'答辩讲稿与技术依据.md').write_text('\n\n'.join(notes),encoding='utf-8')
layouts={s['layout'] for s in slides}
oldchars=sum(len(e.get('text','')) for s in BASE for e in s['els'])
newchars=sum(len(e.get('text','')) for s in slides for e in s['els'])
(ROOT/'revision-notes.md').write_text(f'''# v2 修改依据
用户原话：「每一页的内容有点少了吧，而且都是基本上都是四行字，排版单一，颜色也比较单调」。
适用范围：本次PodcastArk课程答辩PPT，保留F错位声场方向，增加内容展开、版式节奏与红蓝配色面积。
本次为已选方向的迭代，不重新走三方向门。v1交付物保留在上一级final。
34页重做，{len(layouts)}种页面构成描述。含字段示例、输入输出对照、真实转写片段、配置解释、代码与公式、架构与状态图、界面解剖和验收不变量。
正文排版文本字符数（含标题脚注与代码，源字符串长度）：v1={oldchars}，v2={newchars}。图内文字不计入。
事实范围沿用前轮代码核实，新增细节重新核对search_query.py、recommendation.py、topic_clustering.py和opinion_compare.py。没有新增虚构评测结果。
架构与流程图保持原生draw.io源；站点无法解析的既有限制下使用SVG渲染，未声称draw.io导出。
''',encoding='utf-8')
print(f'Built {len(slides)} slides, text chars {oldchars} -> {newchars}')
