from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
HD = Path('C:/Users/zks/.codex/skills/huashu-design')

css = '''
*{box-sizing:border-box}html,body{margin:0;width:1920px;height:1080px;overflow:hidden}body{font-family:"Microsoft YaHei","Segoe UI",sans-serif;color:#18232d;background:#fff}section{width:1920px;height:1080px;position:relative;overflow:hidden;padding:92px 112px}h1,h2,h3,p{margin:0}h1{font-size:108px;line-height:1.17;font-weight:650;letter-spacing:-4px}h2{font-size:72px;line-height:1.2;font-weight:650;letter-spacing:-2px}h3{font-size:36px;font-weight:650}.meta{font-size:24px;letter-spacing:2px}.sub{font-size:32px;line-height:1.7}.small{font-size:22px;line-height:1.6}.foot{position:absolute;bottom:62px;left:112px;right:112px;font-size:21px;line-height:1.6}.serif{font-family:Georgia,"STSong","SimSun",serif;font-weight:400;letter-spacing:-4px}.rule{height:1px;background:currentColor;opacity:.3}.formula{font:48px/1.5 Georgia,serif;white-space:nowrap}.example{font-size:26px;line-height:1.8}.note{font-size:24px;line-height:1.65}.rank{font:46px/1.5 Consolas,monospace}.row{display:flex;align-items:baseline;justify-content:space-between;padding:24px 0;border-bottom:1px solid #b9c0c5}.row span{font-size:28px}.a{background:#111d29;color:#f1f2ed}.a .accent{color:#e8a25c}.b{background:#fcfcfa;color:#172b3a}.b .accent{color:#b3472e}.c{background:#193fbe;color:#fff}.c .accent{color:#ffdb72}.quote{border-left:2px solid currentColor;padding-left:28px}.tag{font-size:24px}.block{position:absolute}.mini-label{font-size:22px;letter-spacing:1px}
'''

def html(theme,content):
    return f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>PodcastArk 答辩预览</title><style>{css}</style></head><body><section class="{theme}">{content}</section></body></html>'

a1='''<div class="meta">大数据课程项目答辩</div>
<div class="block" style="top:245px;left:112px"><h1 class="serif" style="font-size:138px">PodcastArk</h1><h1 style="font-size:86px;margin-top:28px">播客方舟</h1><p class="sub" style="margin-top:44px;color:#ccd4dc">面向播客内容的<br>大数据处理与语义检索平台</p></div>
<div class="block" style="left:1130px;top:220px;width:670px;border-top:1px solid #718190;padding-top:32px"><div class="mini-label accent">内容的检索单位</div><div class="serif" style="font-size:86px;margin-top:35px">Segment</div><p class="small" style="color:#c3cdd6;margin-top:20px">从整集标题深入到带时间戳的原文片段</p>
<div style="margin-top:68px;border-bottom:1px solid #637381;padding-bottom:25px"><span class="rank accent">start_ms</span><p class="small" style="margin-top:8px">片段起点，保留原始音频位置</p></div><div style="padding-top:26px"><span class="rank">evidence_text</span><p class="small" style="margin-top:8px">原文证据，让观点能够回到声音现场</p></div></div>
<div class="foot"><div class="rule" style="margin-bottom:22px"></div>时间感知语义检索　／　跨播客观点比较与原文溯源</div>'''

b1='''<div class="meta">大数据课程项目答辩</div><div class="block" style="left:112px;top:228px;width:1040px"><h1 class="serif" style="font-size:124px">PodcastArk</h1><h1 style="margin-top:26px">播客方舟</h1><p class="sub" style="margin-top:58px">面向播客内容的大数据处理<br>与语义检索平台</p></div>
<div class="block" style="left:1280px;top:105px;height:820px;width:1px;background:#a4adb3"></div><div class="block" style="left:1350px;top:228px;width:450px"><h3 style="font-size:32px">三级内容模型</h3><div style="margin-top:58px"><p class="serif" style="font-size:56px">Podcast</p><p class="small">播客来源</p></div><div style="margin-top:42px"><p class="serif" style="font-size:56px">Episode</p><p class="small">单集元数据</p></div><div style="margin-top:42px"><p class="serif accent" style="font-size:56px">Segment</p><p class="small">带时间戳的检索片段</p></div></div><div class="foot"><div class="rule" style="margin-bottom:22px"></div>时间感知语义检索　／　跨播客观点比较与原文溯源</div>'''

c1='''<div class="meta">大数据课程项目答辩</div><div class="block" style="left:112px;top:230px"><h1 style="font-size:160px;line-height:1.12">播客<br>方舟<span class="accent">。</span></h1></div><div class="block" style="left:990px;top:282px;width:790px"><div class="serif" style="font-size:104px">PodcastArk</div><p class="sub" style="margin-top:48px">面向播客内容的大数据处理<br>与语义检索平台</p><div class="rule" style="margin:60px 0 32px"></div><p class="small">以带时间戳的原文片段为检索单位<br>让知识发现回到可核验的声音来源</p></div><div class="foot">时间感知语义检索　／　跨播客观点比较与原文溯源</div>'''

a2='''<div class="meta accent">核心技术 / 混合检索</div><h2 style="margin-top:52px">关键词与语义召回，如何共同排序？</h2><p class="sub" style="margin-top:24px;color:#c9d2db">应用侧 RRF 融合，让两种相关性信号在排名层面协作</p>
<div class="block" style="left:112px;top:390px;width:720px"><h3>两路召回，各自擅长不同问题</h3><div style="margin-top:40px"><span class="rank accent">BM25</span><p class="note">IK 分词与字段加权，强调原文关键词命中<br>片段正文权重为 3，标题作为辅助字段</p></div><div style="margin-top:36px"><span class="rank accent">BGE-M3</span><p class="note">将查询与片段编码为 1024 维向量<br>通过 cosine kNN 召回语义相近的表达</p></div></div>
<div class="block" style="left:1010px;top:390px;width:790px;border-top:1px solid #6d7f8c;padding-top:28px"><p class="formula">RRF(d) = Σ 1 / (60 + rankᵢ(d))</p><p class="note" style="margin-top:24px;color:#c9d2db">rank 从 1 开始，仅累计该片段出现的榜单<br>按 segment_id 合并，不直接相加异尺度分数</p><div class="quote" style="margin-top:55px"><p class="example">计算示例：同一片段在两路分别排第 1、3 名</p><p class="rank accent" style="margin-top:15px;font-size:35px">1/61 + 1/63 ≈ 0.03227</p></div></div>
<div class="foot" style="color:#c9d2db">工程边界：文档与查询向量必须来自同一模型；切换模型需要重新嵌入并重建索引<br>实现依据：services/worker/search_query.py、bge_embedder.py　　公式示例不代表实验效果</div>'''

b2='''<div class="meta accent">核心技术 / 混合检索</div><h2 style="margin-top:52px">关键词与语义召回，如何共同排序？</h2><div class="rule" style="margin-top:42px"></div>
<div class="block" style="left:112px;top:355px;width:690px"><h3>两路候选，按片段合并</h3><div class="row"><span>BM25 关键词召回</span><b style="font-size:32px">IK 分词</b></div><p class="note" style="margin-top:18px">片段正文权重为 3，标题作为辅助字段<br>适合原文中出现明确关键词的查询</p><div class="row" style="margin-top:20px"><span>BGE-M3 语义召回</span><b style="font-size:32px">1024 维</b></div><p class="note" style="margin-top:18px">查询与片段使用同一模型编码<br>通过 cosine kNN 召回语义相近的表达</p></div>
<div class="block" style="left:945px;top:355px;width:855px"><h3>应用侧 RRF 融合</h3><p class="formula" style="margin-top:40px;font-size:46px">RRF(d) = Σ 1 / (60 + rankᵢ(d))</p><p class="note" style="margin-top:26px">rank 从 1 开始，仅累计该片段出现的榜单<br>按 segment_id 合并，避免异尺度分数直接相加</p><div class="rule" style="margin-top:40px"></div><p class="example" style="margin-top:25px">计算示例：两路分别排第 1、3 名</p><p class="rank accent" style="font-size:38px;margin-top:10px">1/61 + 1/63 ≈ 0.03227</p></div>
<div class="foot">工程边界：文档与查询向量必须来自同一模型；切换模型需要重新嵌入并重建索引<br>实现依据：services/worker/search_query.py、bge_embedder.py　　公式示例不代表实验效果</div>'''

c2='''<div class="meta">核心技术 / 混合检索</div><h2 style="margin-top:52px">关键词与语义召回，如何共同排序？</h2>
<div class="block" style="left:112px;top:345px;width:720px"><p class="serif accent" style="font-size:124px">RRF</p><p class="note" style="margin-top:20px">应用侧融合两路排名<br>按 segment_id 合并同一片段<br>避免异尺度分数直接相加</p><p class="formula" style="font-size:42px;margin-top:35px">Σ 1 / (60 + rankᵢ(d))</p><p class="small" style="margin-top:16px">rank 从 1 开始，仅累计片段出现的榜单</p></div>
<div class="block" style="left:1010px;top:360px;width:790px"><h3>BM25 关键词召回</h3><p class="note" style="margin-top:18px">IK 分词与字段加权，片段正文权重为 3<br>强调明确关键词命中，标题作为辅助字段</p><div class="rule" style="margin:32px 0"></div><h3>BGE-M3 语义召回</h3><p class="note" style="margin-top:18px">查询与片段编码为 1024 维向量<br>通过 cosine kNN 寻找语义相近的表达</p><div class="rule" style="margin:32px 0"></div><p class="example">计算示例：同一片段两路排第 1、3 名</p><p class="rank accent" style="font-size:35px;margin-top:12px">1/61 + 1/63 ≈ 0.03227</p></div>
<div class="foot">工程边界：文档与查询向量必须来自同一模型；切换模型需要重新嵌入并重建索引<br>实现依据：services/worker/search_query.py、bge_embedder.py　　公式示例不代表实验效果</div>'''

names=['A 深海研究室','B 学术编辑部','C 蓝色发布会']
for code,theme,slides in [('a','a',[a1,a2]),('b','b',[b1,b2]),('c','c',[c1,c2])]:
    folder=ROOT/code
    folder.mkdir(exist_ok=True)
    for i,content in enumerate(slides,1):
        (folder/f'{i:02}.html').write_text(html(theme,content),encoding='utf-8')
    shell=(HD/'assets/deck_index.html').read_text(encoding='utf-8')
    shell=re.sub(r'window.DECK_MANIFEST = \[.*?\];', 'window.DECK_MANIFEST = [{ file: "01.html", label: "封面" },{ file: "02.html", label: "混合检索技术" }];\nwindow.DECK_OVERVIEW="grid";',shell,flags=re.S)
    (folder/'index.html').write_text(shell,encoding='utf-8')

# A comparison sheet uses rendered images; slides remain independent 1920 × 1080 HTML.
board_css='''*{box-sizing:border-box}body{margin:0;background:#e9ebef;color:#1a222d;font-family:"Microsoft YaHei",sans-serif;padding:46px 54px}h1{font-size:32px;margin:0 0 12px}p{margin:0;font-size:16px}.row{display:grid;grid-template-columns:275px 1fr 1fr;gap:22px;align-items:center;margin-top:32px}.row img{width:100%;display:block;box-shadow:0 4px 14px #0002}.label h2{font-size:24px;margin:0 0 14px}.label p{font-size:17px;line-height:1.8}.top{display:flex;justify-content:space-between;align-items:baseline}.click{color:inherit;text-decoration:none}'''
rows=''
descs=['深蓝底与克制暖金，突出片段索引。<br>适合技术讲解与现场演示。','白底、细线与双栏论证。<br>适合信息密度较高的课程答辩。','钴蓝、超大汉字与强字号对比。<br>适合大教室投影与开场陈述。']
for idx,code in enumerate('abc'):
    rows+=f'<div class="row"><div class="label"><h2>{names[idx]}</h2><p>{descs[idx]}</p></div><a href="{code}/index.html"><img src="{code}/01.png"></a><a href="{code}/index.html"><img src="{code}/02.png"></a></div>'
(ROOT/'comparison.html').write_text(f'<!doctype html><meta charset="utf-8"><title>三种答辩风格预览</title><style>{board_css}</style><div class="top"><h1>PodcastArk 大数据课程答辩</h1><p>三种方向 · 每种两页真实代表稿</p></div><p>左列为封面，右列为相同技术内容的版式对比。点击页面可打开演示。</p>{rows}',encoding='utf-8')

alt=[('D 数学讲义','白色底，黑色衬线大标题；公式置于中央，注释围绕证据展开。','#fff','#152f3e'),('E 夜色聚焦','黑底，中心单一概念；依次突出语义检索中的关键机制。','#111','#edb676'),('F 错位声场','错位叠字与红蓝文字残影；把声音的复述与原文对齐作为视觉主题。','#f3f0e5','#232323')]
cells=''
for code,name in zip('abc',names):
    cells+=f'<div class="cell"><img src="{code}/01.png"><h2>{name} · 已展开</h2></div>'
for name,desc,bg,fg in alt:
    if name.startswith('D'):
        art='<div style="text-align:center"><p style="font:24px Georgia;margin-top:18px">PodcastArk / 播客方舟</p><h3 style="font:46px Georgia;margin:30px 0 16px">RRF(d) = Σ 1/(k+r)</h3><div style="border-top:1px solid;margin:20px 30px"></div><p style="font-size:16px">片段级语义检索的技术与实践</p></div>'
    elif name.startswith('E'):
        art='<div style="text-align:center"><h3 style="font:96px/1 Georgia;margin:35px 0 20px">Segment.</h3><p style="font-size:21px;color:#fff">声音中的知识，以片段为单位</p><p style="font-size:15px;margin-top:30px">PodcastArk 大数据课程项目</p></div>'
    else:
        art='<h3 style="font:900 76px/1.1 Microsoft YaHei;text-shadow:5px 0 #ef5745,-5px 0 #387ace;margin:20px 0 10px">播客<br>方舟</h3><p style="border-top:4px solid;padding-top:10px;font-size:19px">PodcastArk / 声音中的知识索引</p>'
    cells+=f'<div class="cell"><div class="alt" style="background:{bg};color:{fg}"><span style="font-size:14px">大数据课程项目答辩</span>{art}</div><h2>{name}</h2><p>{desc}</p></div>'
(ROOT/'thumbs.html').write_text('''<!doctype html><meta charset="utf-8"><title>六个方向</title><style>body{margin:0;padding:38px;background:#e9ebef;font:18px "Microsoft YaHei";color:#18232d}h1{font-size:30px}.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:30px}.cell img{width:100%;display:block}.cell h2{font-size:22px;margin:13px 0}.cell p{font-size:16px;line-height:1.6}.alt{aspect-ratio:16/9;padding:24px;overflow:hidden}h3{letter-spacing:-2px}</style><h1>六个设计候选 / A、B、C 已展开为两页代表稿</h1><div class="grid">'''+cells+'</div>',encoding='utf-8')
print('Created six representative slides and comparison pages:',ROOT)
