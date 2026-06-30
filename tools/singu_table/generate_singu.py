# -*- coding: utf-8 -*-
"""현행/개정 HWPX → 신구대조표 HWPX 생성.
샘플(신구대조표 템플릿)을 골격으로 복제하고 메인 대조표만 새로 생성해 교체한다.
"""
import sys, os, re, shutil, zipfile, copy
from lxml import etree
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from reglib import parse, diff_article, render_side, strip_rev, norm

HP = "http://www.hancom.co.kr/hwpml/2011/paragraph"
def hp(tag): return f"{{{HP}}}{tag}"
def qn(e): return etree.QName(e.tag).localname

# 표준 스타일 ID (샘플 header.xml 기준)
# 스타일 ID — main()에서 템플릿 기준으로 자동 발견해 덮어씀 (아래는 폴백 기본값)
C_HEADER = "8"; C_BODY = "9"; C_BOLD = "14"; C_UL = "20"
P_CENTER = "19"; P_BODY = "36"; BF_HEADER = "7"; BF_BODY = "3"; OLD_UL = True; C_BU = "20"
KIND2CHAR = {'n': C_BODY, 'b': C_BOLD, 'u': C_UL, 'bu': C_BU}

def discover_styles(sec, hdr):
    """신구대조표 템플릿의 메인표/헤더에서 실제 스타일 ID를 발견."""
    g = {}
    mains=[tb for tb in sec.iter() if qn(tb)=='tbl' and tb.get('colCnt')=='2']
    if not mains: return g
    main=mains[0]; trs=[c for c in main if qn(c)=='tr']
    # 헤더행
    h0=[c for c in trs[0] if qn(c)=='tc'][0]
    hp0=h0.find('.//'+hp('p')); hrun=hp0.find('.//'+hp('run')) if hp0 is not None else None
    if hrun is not None: g['C_HEADER']=hrun.get('charPrIDRef')
    if hp0 is not None: g['P_CENTER']=hp0.get('paraPrIDRef')
    g['BF_HEADER']=h0.get('borderFillIDRef')
    # 내용셀: 조 문단에서 본문 스타일
    if len(trs)>1:
        c1=[c for c in trs[1] if qn(c)=='tc'][0]
        g['BF_BODY']=c1.get('borderFillIDRef')
        sub=c1.find(hp('subList'))
        cbody=pbody=None
        if sub is not None:
            for p in sub.findall(hp('p')):
                t=''.join(x.text or '' for x in p.iter(hp('t'))).strip()
                if t.startswith('제') and '조' in t[:10]:
                    pbody=p.get('paraPrIDRef'); r=p.find(hp('run'))
                    if r is not None: cbody=r.get('charPrIDRef')
                    break
            if pbody is None:
                fp=sub.find(hp('p'))
                if fp is not None:
                    pbody=fp.get('paraPrIDRef'); r=fp.find(hp('run'))
                    if r is not None: cbody=r.get('charPrIDRef')
        if pbody: g['P_BODY']=pbody
        if cbody: g['C_BODY']=cbody
    # header.xml에서 본문 charPr 속성 → 같은 글꼴·크기의 밑줄/볼드 charPr 탐색
    def cp_attr(cid):
        for cp in hdr.iter():
            if qn(cp)=='charPr' and cp.get('id')==cid:
                fr=cp.find('{*}fontRef')
                return cp.get('height'), (fr.get('hangul') if fr is not None else None)
        return None,None
    if g.get('C_BODY'):
        bh,bf=cp_attr(g['C_BODY'])
        ul=bold=bu=normal=None; body_bold=False
        for cp in hdr.iter():
            if qn(cp)!='charPr': continue
            if cp.get('height')!=bh: continue
            fr=cp.find('{*}fontRef'); fh=fr.get('hangul') if fr is not None else None
            if bf is not None and fh!=bf: continue
            u=cp.find('{*}underline'); has_ul=(u is not None and u.get('type') not in (None,'NONE'))
            has_b=cp.find('{*}bold') is not None
            if cp.get('id')==g['C_BODY'] and has_b: body_bold=True
            if not has_ul and not has_b and normal is None: normal=cp.get('id')
            if has_ul and not has_b and ul is None: ul=cp.get('id')
            if has_b and not has_ul and bold is None: bold=cp.get('id')
            if has_ul and has_b and bu is None: bu=cp.get('id')
        if ul: g['C_UL']=ul
        # 본문이 볼드면 같은 크기의 보통 charPr로 교체(신구대조표 본문은 보통이 표준)
        if body_bold and normal: g['C_BODY']=normal
        g['C_BOLD']=bold if bold else g['C_BODY']
        g['C_BU']=bu if bu else g.get('C_UL') or g['C_BODY']  # 볼드+밑줄 없으면 밑줄로   # 볼드 없으면 본문과 동일
    # 현행 칸 밑줄 관행: 현행 내용셀 직속 문단에서 신설/삭제 마커 아닌 밑줄 run 존재?
    ul_ids=set()
    for cp in hdr.iter():
        if qn(cp)=='charPr':
            u=cp.find('{*}underline')
            if u is not None and u.get('type') not in (None,'NONE'): ul_ids.add(cp.get('id'))
    old_ul=False
    if len(trs)>1:
        oc=[c for c in trs[1] if qn(c)=='tc'][0]; osub=oc.find(hp('subList'))
        if osub is not None:
            for p in osub.findall(hp('p')):
                for r in p.findall(hp('run')):
                    if r.get('charPrIDRef') in ul_ids:
                        txt=''.join(x.text or '' for x in r.iter(hp('t'))).strip()
                        if txt and ('신 설' not in txt) and ('삭 제' not in txt):
                            old_ul=True; break
                if old_ul: break
    g['OLD_UL']=old_ul
    return g

def apply_styles(g):
    global C_HEADER,C_BODY,C_BOLD,C_UL,P_CENTER,P_BODY,BF_HEADER,BF_BODY,KIND2CHAR,OLD_UL,C_BU
    C_HEADER=g.get('C_HEADER',C_HEADER); C_BODY=g.get('C_BODY',C_BODY)
    C_BOLD=g.get('C_BOLD',C_BOLD); C_UL=g.get('C_UL',C_UL)
    P_CENTER=g.get('P_CENTER',P_CENTER); P_BODY=g.get('P_BODY',P_BODY)
    BF_HEADER=g.get('BF_HEADER',BF_HEADER); BF_BODY=g.get('BF_BODY',BF_BODY)
    OLD_UL=g.get('OLD_UL',OLD_UL)
    C_BU=g.get('C_BU',C_BU)
    KIND2CHAR={'n':C_BODY,'b':C_BOLD,'u':C_UL,'bu':C_BU}

_pid = [3000000000]
def nid():
    _pid[0] += 1; return str(_pid[0])

def make_run(text, charpr):
    run = etree.Element(hp('run')); run.set('charPrIDRef', charpr)
    t = etree.SubElement(run, hp('t')); t.text = text
    return run

def make_para(runs_spec, parapr):
    """runs_spec: list of (text, kind). 빈 문단이면 빈 run 하나."""
    p = etree.Element(hp('p'))
    p.set('id', nid()); p.set('paraPrIDRef', parapr); p.set('styleIDRef','0')
    p.set('pageBreak','0'); p.set('columnBreak','0'); p.set('merged','0')
    if not runs_spec:
        r = etree.SubElement(p, hp('run')); r.set('charPrIDRef', C_BODY)
        etree.SubElement(r, hp('t'))
        return p
    for text, kind in runs_spec:
        p.append(make_run(text, KIND2CHAR.get(kind, C_BODY)))
    return p

def make_cell(paras_spec, col, row, width, is_header=False):
    """paras_spec: list of paragraph (각 paragraph = list of (text,kind)). 헤더는 단일 텍스트."""
    tc = etree.Element(hp('tc'))
    tc.set('name',''); tc.set('header','1' if is_header else '0')
    tc.set('hasMargin','0'); tc.set('protect','0'); tc.set('editable','0')
    tc.set('dirty','0'); tc.set('borderFillIDRef', BF_HEADER if is_header else BF_BODY)
    sub = etree.SubElement(tc, hp('subList'))
    for k,v in [('id',''),('textDirection','HORIZONTAL'),('lineWrap','BREAK'),
                ('vertAlign','CENTER' if is_header else 'TOP'),
                ('linkListIDRef','0'),('linkListNextIDRef','0'),
                ('textWidth','0'),('textHeight','0'),('hasTextRef','0'),('hasNumRef','0')]:
        sub.set(k,v)
    if is_header:
        sub.append(make_para(paras_spec, P_CENTER))
    else:
        for ps in paras_spec:
            sub.append(make_para(ps, P_BODY))
        if not paras_spec:
            sub.append(make_para([], P_BODY))
    etree.SubElement(tc, hp('cellAddr')).attrib.update({'colAddr':str(col),'rowAddr':str(row)})
    etree.SubElement(tc, hp('cellSpan')).attrib.update({'colSpan':'1','rowSpan':'1'})
    etree.SubElement(tc, hp('cellSz')).attrib.update({'width':str(width),'height':'3000'})
    etree.SubElement(tc, hp('cellMargin')).attrib.update({'left':'141','right':'141','top':'141','bottom':'141'})
    return tc

def build_table(rows, template_tbl, keep_rows=None):
    """rows: list of (old_paras, new_paras). template_tbl: 샘플 표(속성 복제용)."""
    W = 23701
    tbl = etree.Element(hp('tbl'))
    for k,v in template_tbl.attrib.items(): tbl.set(k,v)
    nkeep = len(keep_rows) if keep_rows else 0
    tbl.set('id', nid()); tbl.set('rowCnt', str(len(rows)+1+nkeep)); tbl.set('colCnt','2')
    tbl.set('noAdjust','0')  # 한컴 자동 행높이 재계산
    # sz/pos/margins 복제
    for ch in template_tbl:
        if qn(ch) in ('sz','pos','outMargin','inMargin'):
            tbl.append(copy.deepcopy(ch))
    # 헤더행
    tr = etree.SubElement(tbl, hp('tr'))
    tr.append(make_cell([('현   행','b')], 0, 0, W, is_header=True))
    tr.append(make_cell([('개  정  안','b')], 1, 0, W, is_header=True))
    # 헤더셀 텍스트는 C_HEADER로
    for tc in tr:
        for run in tc.iter(hp('run')): run.set('charPrIDRef', C_HEADER)
    # 내용행
    for ri,(old_p, new_p) in enumerate(rows, start=1):
        tr = etree.SubElement(tbl, hp('tr'))
        tr.append(make_cell(old_p, 0, ri, W))
        tr.append(make_cell(new_p, 1, ri, W))
    # 원본 별표/별지 이미지 행 그대로 이어붙이기 (rowAddr 보정)
    if keep_rows:
        base = len(rows)+1
        for off,tr in enumerate(keep_rows):
            tr2 = copy.deepcopy(tr)
            for tc in tr2:
                if qn(tc)=='tc':
                    ca=tc.find(hp('cellAddr'))
                    if ca is not None: ca.set('rowAddr', str(base+off))
            tbl.append(tr2)
    return tbl


# ---- 제안이유/주요내용 자동 초안 ----
def _jolabel(no):
    s=str(no)
    if '의' in s: return '제'+s.replace('의','조의')
    return f'제{s}조'

def autodraft(changed, new_buchik, changed_byp, regname):
    from reglib import diff_runs
    jo_nos = [d['no'] for d in changed if any(r['old'] is not None for r in d['rows'])]
    new_jo = [d['no'] for d in changed if d['rows'] and all(r['old'] is None for r in d['rows'])]
    byp_pyo = [strip_rev(e['title']).split(']')[0]+']' for e in changed_byp if '별표' in e['title']]
    byp_ji  = [strip_rev(e['title']).split(']')[0]+']' for e in changed_byp if '별지' in e['title']]
    has_byp = bool(changed_byp)
    reason = f"「{regname}」의 일부 조문{' 및 별표·별지' if has_byp else ''}을 정비하기 위하여 개정하고자 함"
    items, k = [], 0
    KO = '가나다라마바사아자차'
    def bullet():
        nonlocal k; c=KO[k]; k+=1; return f"{c}. "
    if jo_nos:
        ex=''
        for d in changed:
            for r in d['rows']:
                if r['changed'] and r['old'] and r['new']:
                    o,n=diff_runs(strip_rev(r['old']),strip_rev(r['new']))
                    ow=[t for t,u in o if u and t.strip()]; nw=[t for t,u in n if u and t.strip()]
                    # 짧은 단일 토큰 치환만 예시로 사용
                    if len(ow)==1 and len(nw)==1 and len(ow[0])<=12 and len(nw[0])<=12:
                        ex=f" (예: ‘{ow[0]}’ → ‘{nw[0]}’)"; break
            if ex: break
        items.append(bullet()+f"{'·'.join(_jolabel(n) for n in jo_nos)} 중 관련 명칭 등 정비{ex}")
    if new_jo:
        items.append(bullet()+f"{'·'.join(_jolabel(n) for n in new_jo)} 신설")
    if byp_pyo:
        items.append(bullet()+f"{', '.join(byp_pyo)} 개정")
    if byp_ji:
        items.append(bullet()+f"{', '.join(byp_ji)} 개정")
    if new_buchik:
        items.append(bullet()+"부칙(시행일) 신설")
    return reason, items

def _ptext(p):
    return ''.join(x.text or '' for x in p.iter() if qn(x)=='t')

def _set_p(p, text):
    runs=[r for r in p.iter(hp('run'))]
    if not runs:
        r=etree.SubElement(p, hp('run')); r.set('charPrIDRef', C_BODY); runs=[r]
    first=runs[0]
    for t in list(first.iter(hp('t'))): t.getparent().remove(t)
    etree.SubElement(first, hp('t')).text=text
    for extra in runs[1:]: extra.getparent().remove(extra)
    for ls in [c for c in p if qn(c)=='linesegarray']: p.remove(ls)

def replace_frontmatter(root, jean_il, jean_ja, reason, items):
    paras = [e for e in root.iter() if qn(e)=='p']
    # 제안일/제안자: 표0의 값 셀(colAddr=3,rowAddr=0)만 정확히 교체
    tbls=[e for e in root.iter() if qn(e)=='tbl']
    if tbls and (jean_il or jean_ja):
        box=tbls[0]
        for tc in box.iter(hp('tc')):
            ca=tc.find(hp('cellAddr'))
            if ca is not None and ca.get('colAddr')=='3' and ca.get('rowAddr')=='0':
                cell_ps=[pp for pp in tc.iter(hp('p'))]
                if len(cell_ps)>=1 and jean_il: _set_p(cell_ps[0], jean_il)
                if len(cell_ps)>=2 and jean_ja: _set_p(cell_ps[1], jean_ja)
                break
    def set_para_text(p, text):
        runs=[r for r in p.iter(hp('run'))]
        if not runs: return
        first=runs[0]
        for t in list(first.iter(hp('t'))): t.getparent().remove(t)
        etree.SubElement(first, hp('t')).text=text
        for extra in runs[1:]: extra.getparent().remove(extra)
        for ls in [c for c in p if qn(c)=='linesegarray']: p.remove(ls)
    for i,p in enumerate(paras):
        if _ptext(p).strip()=='제안이유':
            for j in range(i+1,len(paras)):
                if _ptext(paras[j]).strip()=='주요내용': break
                if _ptext(paras[j]).strip():
                    set_para_text(paras[j], '   '+reason)
                    for jj in range(j+1,len(paras)):
                        if _ptext(paras[jj]).strip()=='주요내용': break
                        set_para_text(paras[jj], '')
                    break
            break
    import re as _re
    BULLET=_re.compile(r'^\s*[가-힣]\.\s')
    for i,p in enumerate(paras):
        if _ptext(p).strip()=='주요내용':
            # 라벨 직후 연속된 가/나/다 불릿 문단만 수집 (표 시작 전까지)
            bullet_ps=[]
            for j in range(i+1,len(paras)):
                if BULLET.match(_ptext(paras[j])): bullet_ps.append(paras[j])
                elif _ptext(paras[j]).strip()=='': continue
                else: break
            if not bullet_ps: break
            parent=bullet_ps[0].getparent()
            anchor=bullet_ps[-1]
            # 기존 문단 채우기
            for idx in range(min(len(items), len(bullet_ps))):
                set_para_text(bullet_ps[idx], '   '+items[idx])
            # 항목이 더 많으면 마지막 불릿 문단 복제해 삽입
            if len(items) > len(bullet_ps):
                pos=list(parent).index(anchor)
                for idx in range(len(bullet_ps), len(items)):
                    clone=copy.deepcopy(bullet_ps[-1])
                    set_para_text(clone, '   '+items[idx])
                    pos+=1; parent.insert(pos, clone)
            # 항목이 더 적으면 남는 불릿 문단 제거
            elif len(items) < len(bullet_ps):
                for extra in bullet_ps[len(items):]:
                    extra.getparent().remove(extra)
            break

def _jokey(no):
    import re as _re
    m=_re.match(r'(\d+)(?:의(\d+))?', str(no))
    return (int(m.group(1)), int(m.group(2) or 0)) if m else (9999,0)

def detect_changes(old_path, new_path):
    old_arts, old_ex = parse(old_path)
    new_arts, new_ex = parse(new_path)
    old_by = {a['no']:a for a in old_arts}; new_by = {a['no']:a for a in new_arts}
    changed = []
    for no in sorted(set(old_by)&set(new_by), key=_jokey):
        d = diff_article(old_by[no], new_by[no])
        if d['changed']: changed.append(d)
    # 신설 조
    for no in sorted(set(new_by)-set(old_by), key=_jokey):
        changed.append({'no':no,'title':new_by[no]['title'],'old_header':'','new_header':new_by[no].get('header',''),
                        'rows':[{'marker':h.get('marker'),'old':None,'new':h['text'],'changed':True,
                                 'hos':[{'marker':ho['marker'],'old':None,'new':ho['text'],'changed':True} for ho in h.get('hos',[])]}
                                for h in new_by[no]['hangs']]})
    # 신설 부칙
    old_b = {norm(' '.join(e['lines'])) for e in old_ex if e['type']=='BUCHIK'}
    new_buchik = [e for e in new_ex if e['type']=='BUCHIK' and norm(' '.join(e['lines'])) not in old_b]
    # 변경 별표/별지: 신설 부칙 날짜 마커 보유 항목
    rev_date = None
    if new_buchik:
        m = re.search(r'(\d{4}\.\s*\d+\.\s*\d+\.)', new_buchik[-1]['lines'][0])
        rev_date = m.group(1).replace(' ','') if m else None
    changed_byp = []
    if rev_date:
        for e in new_ex:
            if e['type']=='BYP':
                full = ' '.join(e['lines'])
                if rev_date.replace('.','') in re.sub(r'\s','',full).replace('.',''):
                    changed_byp.append(e)
    return changed, new_buchik, changed_byp

def main(old_path, new_path, sample_path, out_path, jean_il=None, jean_ja=None, reason=None, items=None, title=None):
    changed, new_buchik, changed_byp = detect_changes(old_path, new_path)
    print(f"변경 조: {[d['no'] for d in changed]}")
    print(f"신설 부칙: {len(new_buchik)}건, 변경 별표/별지: {[e['title'].split(']')[0]+']' for e in changed_byp]}")

    # --- 샘플 골격 복제 + 스타일 자동 발견 (행 생성보다 먼저!) ---
    work = out_path + '_build'
    if os.path.exists(work): shutil.rmtree(work)
    os.makedirs(work)
    with zipfile.ZipFile(sample_path) as z: z.extractall(work)
    secp = os.path.join(work,'Contents','section0.xml')
    tree = etree.parse(secp); root = tree.getroot()
    hdrp=os.path.join(work,'Contents','header.xml')
    try:
        hdr=etree.parse(hdrp).getroot()
        g=discover_styles(root, hdr); apply_styles(g)
        print(f"발견 스타일: 본문 c{C_BODY}/p{P_BODY}, 볼드 c{C_BOLD}, 밑줄 c{C_UL}, 헤더 c{C_HEADER}/p{P_CENTER}, 테두리 {BF_HEADER}/{BF_BODY}, 현행밑줄={OLD_UL}")
    except Exception as ex:
        print(f"스타일 자동발견 실패(폴백 사용): {ex}")

    # --- 조문 행 (스타일 발견 후 렌더) ---
    old_cell, new_cell = [], []
    for i,d in enumerate(changed):
        if i>0: old_cell.append([]); new_cell.append([])
        old_cell += render_side(d,'old',old_ul=OLD_UL); new_cell += render_side(d,'new')
    for b in new_buchik:
        old_cell.append([]); new_cell.append([])
        old_cell.append([('<신 설>','u')])
        for ln in b['lines']:
            new_cell.append([(strip_rev(ln),'bu')])
    rows = [(old_cell, new_cell)]
    # 규정명 추출 (제목에서 " 개정(안)" 제거)
    regname = '규정'
    for e in root.iter():
        if qn(e)=='p':
            tx=''.join(x.text or '' for x in e.iter() if qn(x)=='t').strip()
            if tx.endswith('개정(안)'):
                regname = tx.replace('개정(안)','').strip(); break
    if title:  # 제목 지정 시 제목 문단 교체 + 규정명 갱신
        regname = title.replace('개정(안)','').replace('개정안','').strip()
        for e in root.iter():
            if qn(e)=='p':
                tx=''.join(x.text or '' for x in e.iter() if qn(x)=='t').strip()
                if tx.endswith('개정(안)'):
                    runs=[r for r in e.iter(hp('run'))]
                    if runs:
                        for t in list(runs[0].iter(hp('t'))): t.getparent().remove(t)
                        etree.SubElement(runs[0], hp('t')).text=title
                        for ex in runs[1:]: ex.getparent().remove(ex)
                    break
    if reason is None or items is None:
        reason, items = autodraft(changed, new_buchik, changed_byp, regname)
    replace_frontmatter(root, jean_il, jean_ja, reason, items)
    print(f"[제안이유] {reason}")
    print("[주요내용]"); [print("  "+it) for it in items]
    tbls = [e for e in root.iter() if qn(e)=='tbl']
    main_tbl = tbls[1]
    # 원본 표에서 이미지가 든 별표/별지 행 보존
    keep_rows = []
    for tr in [c for c in main_tbl if qn(c)=='tr']:
        if any(qn(e)=='img' for e in tr.iter()):
            keep_rows.append(tr)
    print(f"보존할 별표/별지 이미지 행: {len(keep_rows)}개")
    new_tbl = build_table(rows, main_tbl, keep_rows=keep_rows)
    main_tbl.getparent().replace(main_tbl, new_tbl)
    # 신구대조표 캡션 규정명 보정 (저장 직전) — '○○ 신‧구조문/대조표' 앞 규정명 교체
    import re as _rec
    if regname:
        for _t in root.iter(hp('t')):
            if not _t.text: continue
            mm=_rec.search(r'신.{0,3}구.{0,4}(조\s*문|대\s*조|대\s*비)', _t.text)
            if mm and regname not in _t.text:
                _t.text = regname + ' ' + _t.text[mm.start():]

    tree.write(secp, xml_declaration=True, encoding=tree.docinfo.encoding or 'UTF-8',
               standalone=tree.docinfo.standalone)

    # --- 재패키징 ---
    if os.path.exists(out_path): os.remove(out_path)
    with zipfile.ZipFile(out_path,'w') as zf:
        mt = os.path.join(work,'mimetype')
        if os.path.exists(mt): zf.write(mt,'mimetype',compress_type=zipfile.ZIP_STORED)
        for dp,_,fs in os.walk(work):
            for f in fs:
                fp=os.path.join(dp,f); arc=os.path.relpath(fp,work)
                if arc=='mimetype': continue
                zf.write(fp,arc,compress_type=zipfile.ZIP_DEFLATED)
    shutil.rmtree(work)
    print(f"생성 완료: {out_path}")
    return len(changed) + len(new_buchik) + len(changed_byp)

if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser(description='현행/개정 HWPX → 신구대조표 HWPX 생성')
    ap.add_argument('old', help='현행(개정 전) HWPX')
    ap.add_argument('new', help='개정(개정 후) HWPX')
    ap.add_argument('template', help='신구대조표 템플릿 HWPX (표지/스타일 골격)')
    ap.add_argument('out', help='출력 HWPX 경로')
    ap.add_argument('--jean-il', default=None, help='제안일 (예: "2026. 6. 8.")')
    ap.add_argument('--jean-ja', default=None, help='제안자 (예: "경영기획부장 홍길동")')
    ap.add_argument('--title', default=None, help='신구대조표 제목/규정명 (다른 규정 템플릿을 골격으로 쓸 때, 예: "○○지침 개정(안)")')
    a = ap.parse_args()
    main(a.old, a.new, a.template, a.out, jean_il=a.jean_il, jean_ja=a.jean_ja, title=a.title)
