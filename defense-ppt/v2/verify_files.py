from pathlib import Path
import json,re,zipfile,xml.etree.ElementTree as ET
ROOT=Path(__file__).resolve().parent
DATA=json.loads((ROOT/'deck-data.json').read_text(encoding='utf-8'))
ns={'a':'http://schemas.openxmlformats.org/drawingml/2006/main'}
norm=lambda s:re.sub(r'\s+','',s)
problems=[]
with zipfile.ZipFile(ROOT/'final/PodcastArk-大数据课程答辩.pptx') as z:
    pages=[n for n in z.namelist() if re.fullmatch(r'ppt/slides/slide\d+.xml',n)]
    assert len(pages)==len(DATA)==34
    for s in DATA:
        tree=ET.fromstring(z.read(f'ppt/slides/slide{s["n"]}.xml'))
        actual=norm(''.join(n.text or '' for n in tree.findall('.//a:t',ns)))
        expected=norm(''.join(e['text'] for e in s['els'] if e['type']=='text'))
        if actual!=expected:problems.append(s['n'])
        assert f'ppt/notesSlides/notesSlide{s["n"]}.xml' in z.namelist()
    for n in z.namelist():
        if n.endswith('.rels'):
            assert all(el.get('TargetMode')!='External' for el in ET.fromstring(z.read(n))),n
assert not problems,problems
assert all(not a['bounds'] and not a['overlap'] for a in json.loads((ROOT/'validation.json').read_text(encoding='utf-8')))
print('PASS: 34 slides, complete editable text, 34 speaker notes, no detected overflow/overlap.')
