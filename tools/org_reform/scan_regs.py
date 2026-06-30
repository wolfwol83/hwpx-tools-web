# -*- coding: utf-8 -*-
"""대상 제규정 HWPX들에서 옛 조직명(removed_terms) 출현 위치를 스캔 → 파악 보고."""
import sys, os, re, zipfile, json
from lxml import etree
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from reglib import parse
def qn(e): return etree.QName(e.tag).localname

def _all_paras(path):
    """(위치라벨, 텍스트) 리스트. 본문 조/항 + 표 셀 + 별표/별지."""
    with zipfile.ZipFile(path) as z:
        sec=etree.fromstring(z.read('Contents/section0.xml'))
    arts, extras = parse(path)
    items=[]
    # 본문 조/항
    for a in arts:
        for h in a['hangs']:
            loc=f"제{a['no']}조({a['title']})" + (f" {h['marker']}항" if h.get('marker') else "")
            items.append((loc, h['text']))
            for ho in h.get('hos',[]):
                items.append((loc+f" {ho['marker']}호", ho['text']))
    for e in extras:
        if e['type']=='BYP':
            items.append((e['title'][:20], ' '.join(e['lines'])))
        else:
            items.append(('부칙', ' '.join(e['lines'])))
    # 표 셀 텍스트 (별표 직제표 등)
    for tb in sec.iter():
        if qn(tb)=='tbl':
            for p in tb.iter():
                if qn(p)=='p':
                    t=''.join(x.text or '' for x in p.iter() if qn(x)=='t')
                    if t.strip(): items.append(('[표]', t))
    return items

def scan(change_spec, target_paths):
    terms = change_spec['removed_terms']
    report=[]
    for path in target_paths:
        name=os.path.basename(path)
        hits=[]
        try: items=_all_paras(path)
        except Exception as ex:
            report.append({'file':name,'error':str(ex)}); continue
        for loc, txt in items:
            for term in terms:
                if term in txt:
                    hits.append({'term':term,'loc':loc})
        # 위치별 중복 정리
        agg={}
        for h in hits:
            agg.setdefault(h['term'],set()).add(h['loc'])
        if agg:
            report.append({'file':name,
                'hits':[{'term':k,'locations':sorted(v),'count':len(v)} for k,v in agg.items()]})
    return report

if __name__=='__main__':
    spec=json.load(open(sys.argv[1],encoding='utf-8'))
    rep=scan(spec, sys.argv[2:])
    print(json.dumps(rep, ensure_ascii=False, indent=2))
