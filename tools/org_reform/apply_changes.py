# -*- coding: utf-8 -*-
"""확정된 옛→새 매핑을 대상 규정 HWPX에 적용(치환) → 개정본 생성.
구조 변경(조 신설/삭제, 별표 직제표)은 자동 치환하지 않고, 명칭 치환만 수행한다.
치환 발생 문단에 (개정일 개정) 마커, 문서 끝에 신설 부칙을 추가한다.
"""
import sys, os, re, zipfile, shutil, json
from lxml import etree
def qn(e): return etree.QName(e.tag).localname
HP="http://www.hancom.co.kr/hwpml/2011/paragraph"
def hp(t): return f"{{{HP}}}{t}"

def apply_map(in_path, out_path, mapping, rev_date=None, buchik_text=None):
    """mapping: dict {옛명칭: 새명칭}. 긴 키 우선 치환."""
    work=out_path+'_w'
    if os.path.exists(work): shutil.rmtree(work)
    os.makedirs(work)
    with zipfile.ZipFile(in_path) as z: z.extractall(work)
    secp=os.path.join(work,'Contents','section0.xml')
    tree=etree.parse(secp); root=tree.getroot()
    # 헤더(charPr): 치환 텍스트에 밑줄 부여용 charPr 생성
    hdrp=os.path.join(work,'Contents','header.xml')
    htree=etree.parse(hdrp); hroot=htree.getroot()
    charprops=next((e for e in hroot.iter() if qn(e)=='charProperties'), None)
    import copy as _cp
    _ids=[int(c.get('id')) for c in (list(charprops) if charprops is not None else []) if qn(c)=='charPr' and (c.get('id') or '').isdigit()]
    _next=[max(_ids)+1] if _ids else [1000]; _ulcache={}
    def _ensure_ul(base_id):
        if base_id in _ulcache: return _ulcache[base_id]
        base=next((c for c in charprops if qn(c)=='charPr' and c.get('id')==base_id), None) if charprops is not None else None
        if base is None: _ulcache[base_id]=base_id; return base_id
        nc=_cp.deepcopy(base); nid=str(_next[0]); _next[0]+=1; nc.set('id',nid)
        u=nc.find('{*}underline')
        if u is None:
            ns=etree.QName(nc).namespace; u=etree.SubElement(nc, f'{{{ns}}}underline'); u.set('shape','SOLID'); u.set('color','#000000')
        u.set('type','BOTTOM')
        charprops.append(nc)
        if charprops.get('itemCnt'): charprops.set('itemCnt', str(int(charprops.get('itemCnt'))+1))
        _ulcache[base_id]=nid; return nid
    keys=sorted(mapping, key=len, reverse=True)
    changed_paras=0; total=0
    for p in root.iter(hp('p')):
        ptxt=''.join(t.text or '' for t in p.iter(hp('t')))
        if not any(k in ptxt for k in keys): continue
        hit=False
        for run in list(p.findall(hp('run'))):
            ts=[c for c in run if qn(c)=='t']; others=[c for c in run if qn(c)!='t']
            rtext=''.join(t.text or '' for t in ts)
            if not any(k in rtext for k in keys): continue
            if others or not ts:   # 복잡한 run은 평문 치환(밑줄 생략)
                for t in ts:
                    if t.text:
                        for k in keys: t.text=t.text.replace(k, mapping[k])
                hit=True; continue
            segs=[(rtext, False)]   # (텍스트, 변경여부)
            for k in keys:
                ns=[]
                for txt,ch in segs:
                    if ch: ns.append((txt,ch)); continue
                    parts=txt.split(k)
                    for i,part in enumerate(parts):
                        if part: ns.append((part, False))
                        if i < len(parts)-1: ns.append((mapping[k], True))
                segs=ns
            if not any(ch for _,ch in segs): continue
            idx=list(p).index(run); base_cp=run.get('charPrIDRef'); ulcp=_ensure_ul(base_cp)
            newruns=[]
            for txt,ch in segs:
                nr=etree.Element(hp('run')); nr.set('charPrIDRef', ulcp if ch else (base_cp or ''))
                nt=etree.SubElement(nr, hp('t')); nt.text=txt; newruns.append(nr)
            p.remove(run)
            for off,nr in enumerate(newruns): p.insert(idx+off, nr)
            total += sum(1 for _,ch in segs if ch); hit=True
        if hit:
            changed_paras+=1
            if rev_date:
                runs=[r for r in p.findall(hp('run'))]
                if runs:
                    last=runs[-1]; lt=[x for x in last.iter(hp('t'))]
                    if lt: lt[-1].text=(lt[-1].text or '')+f"({rev_date} 개정)"
            for ls in [c for c in p if qn(c)=='linesegarray']: p.remove(ls)
    # 신설 부칙 추가 (개정 시행일 조항)
    if buchik_text:
        import copy as _copy
        sec_el = root if qn(root)=='sec' else next((e for e in root.iter() if qn(e)=='sec'), root)
        children=[c for c in sec_el]
        # 깨끗한 텍스트 문단(표 없음, 글자 있음)만 클론 대상; 마지막 부칙 시행문 선호
        def _isclean(p):
            return qn(p)=='p' and not any(qn(c)=='tbl' for c in p.iter()) \
                   and any((t.text or '').strip() for t in p.iter(hp('t')))
        clean=[p for p in children if _isclean(p)]
        tmpl = clean[-1] if clean else None
        # 기존 마지막 '부 칙' 헤더 위치 → 그 다음(시행문 다음)에 삽입
        last_buchik=None
        for i,c in enumerate(children):
            if qn(c)=='p':
                tt=''.join(t.text or '' for t in c.iter(hp('t'))).strip()
                if re.match(r'^부\s*칙', tt): last_buchik=i
        insert_at = (last_buchik+2) if last_buchik is not None else len(children)
        def _mk(textval):
            if tmpl is None: return None
            np=_copy.deepcopy(tmpl)
            for ls in [c for c in np if qn(c)=='linesegarray']: np.remove(ls)
            runs=[r for r in np if qn(r)=='run']
            if runs:
                keep=runs[0]
                for x in [e for e in keep if qn(e) in ('t','compose')]: keep.remove(x)
                etree.SubElement(keep, hp('t')).text=textval
                for ex in runs[1:]: np.remove(ex)
            return np
        lines = buchik_text if isinstance(buchik_text,list) else [buchik_text]
        for j,line in enumerate(lines):
            np=_mk(line)
            if np is not None: sec_el.insert(insert_at+j, np)
    # 변경 내용을 디스크에 기록 (부칙 유무와 무관하게 항상)
    tree.write(secp, xml_declaration=True, encoding=tree.docinfo.encoding or 'UTF-8',
               standalone=tree.docinfo.standalone)
    htree.write(hdrp, xml_declaration=True, encoding=htree.docinfo.encoding or 'UTF-8',
                standalone=htree.docinfo.standalone)
    # 재패키징
    if os.path.exists(out_path): os.remove(out_path)
    with zipfile.ZipFile(out_path,'w') as zf:
        mt=os.path.join(work,'mimetype')
        if os.path.exists(mt): zf.write(mt,'mimetype',compress_type=zipfile.ZIP_STORED)
        for dp,_,fs in os.walk(work):
            for f in fs:
                fp=os.path.join(dp,f); arc=os.path.relpath(fp,work)
                if arc=='mimetype': continue
                zf.write(fp,arc,compress_type=zipfile.ZIP_DEFLATED)
    shutil.rmtree(work)
    return {'changed_paragraphs':changed_paras, 'replacements':total}

if __name__=='__main__':
    # 인자: in out mapping.json [rev_date]
    mapping=json.load(open(sys.argv[3],encoding='utf-8'))
    rev=sys.argv[4] if len(sys.argv)>4 else None
    # 부칙: 5번째 인자 "날짜|시행문" (선택)
    buchik=None
    if len(sys.argv)>5 and sys.argv[5].strip():
        parts=sys.argv[5].split('|')
        date=parts[0].strip(); body=parts[1].strip() if len(parts)>1 else '이 개정 규정은 회장의 승인을 받은 날부터 시행한다.'
        buchik=[f"부칙({date})", body]
    r=apply_map(sys.argv[1], sys.argv[2], mapping, rev_date=rev, buchik_text=buchik)
    print(json.dumps(r, ensure_ascii=False))
