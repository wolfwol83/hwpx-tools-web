# -*- coding: utf-8 -*-
"""규정 HWPX 파싱 + 신구대조표용 비교/접기 라이브러리."""
import re, zipfile, difflib
from lxml import etree

def qn(e): return etree.QName(e.tag).localname
CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"
CIRC_IDX = {c: i+1 for i, c in enumerate(CIRCLED)}
def circ(n): return CIRCLED[n-1] if 1 <= n <= len(CIRCLED) else f"({n})"
RE_JO   = re.compile(r'^제\s*(\d+)\s*조(?:\s*의\s*(\d+))?\s*\(([^)]*)\)')
RE_JO_N = re.compile(r'^제\s*(\d+)\s*조(?:\s*의\s*(\d+))?')
RE_HO   = re.compile(r'^(\d+)\.\s')
RE_REV  = re.compile(r'\s*[\(<]\s*\d{4}\.[^)>]*?(?:개정|신설|삭제|제정)[^)>]*[\)>]')
RE_BUL  = re.compile(r'^부\s*칙')
RE_BYP  = re.compile(r'^\[(별표|별지)\s*[^\]]*\]')

def strip_rev(s): return RE_REV.sub(' ', s).strip()

RE_DOCHDR = re.compile(r'[A-Z]{2,4}-\d+\s*/\s*R\d+\s*[:：]\s*\d{4}')  # 문서번호 머리글 누출

def _circled(n):
    return chr(0x2460 + n - 1) if 1 <= n <= 20 else f'({n})'

def _ptext(p):
    """문단 텍스트 — 겹침문자(compose) 동그라미 번호를 ①②… 문자로 복원."""
    buf = []
    for x in p.iter():
        q = qn(x)
        if q == 'compose':
            ct = x.get('circleType', ''); tx = x.get('composeText', '')
            if 'CIRCLE' in ct.upper() and tx.isdigit():
                buf.append(_circled(int(tx)))
        elif q == 't':
            buf.append(x.text or '')
    s = ''.join(buf)
    return RE_DOCHDR.sub('', s)  # 머리글 누출 제거

def _paras(path):
    with zipfile.ZipFile(path) as z:
        sec = etree.fromstring(z.read('Contents/section0.xml'))
    out = []
    def walk(e):
        t = qn(e)
        if t == 'tbl':
            out.append(('TABLE', f"<<표 {e.get('rowCnt')}x{e.get('colCnt')}>>")); return
        if t == 'p':
            if any(qn(c) == 'tbl' for c in e.iter() if c is not e):
                for c in e: walk(c)
                return
            out.append(('P', _ptext(e))); return
        for c in e: walk(c)
    walk(sec)
    return out

def parse(path):
    """조 리스트 + extras(부칙/별표). 조 = {no,title,hangs}. 항={marker,text,hos:[{marker,text}]}"""
    arts, extras, cur, curhang, mode = [], [], None, None, 'body'
    for tag, raw in _paras(path):
        s = raw.strip()
        if tag == 'TABLE':
            tgt = extras[-1] if (mode != 'body' and extras) else None
            if tgt is not None: tgt.setdefault('tables', []).append(s)
            continue
        if not s: continue
        if RE_BUL.match(s):
            mode='extra'; cur=curhang=None; extras.append({'type':'BUCHIK','lines':[s]}); continue
        if RE_BYP.match(s):
            mode='extra'; cur=curhang=None
            extras.append({'type':'BYP','marker':RE_BYP.match(s).group(0),'title':s,'lines':[s]}); continue
        mjo = RE_JO.match(s) or RE_JO_N.match(s)
        if mjo:
            mode='body'
            mfull = RE_JO.match(s)
            title = mfull.group(3) if mfull else ''
            uiN = mjo.group(2)
            jono = f"{mjo.group(1)}의{uiN}" if uiN else mjo.group(1)
            # 조 헤더와 첫 항 ① 분리
            pos = next((i for i,ch in enumerate(s) if ch in CIRC_IDX), -1)
            if pos >= 0:
                header = s[:pos].strip()
                first = s[pos:].strip()
                cur = {'no': jono, 'title': title, 'header': header, 'hangs': []}
                h = {'marker': CIRC_IDX[first[0]], 'text': first, 'hos': []}
            else:
                cur = {'no': jono, 'title': title, 'header': s, 'hangs': []}
                h = {'marker': None, 'text': '', 'hos': []}
            arts.append(cur); cur['hangs'].append(h); curhang = h
            continue
        if mode != 'body':
            if extras: extras[-1]['lines'].append(s)
            continue
        if cur is None: continue
        if s[0] in CIRC_IDX:
            h = {'marker': CIRC_IDX[s[0]], 'text': s, 'hos': []}
            cur['hangs'].append(h); curhang = h
        elif RE_HO.match(s):
            if curhang is not None:
                curhang['hos'].append({'marker': int(RE_HO.match(s).group(1)), 'text': s})
        else:
            if curhang is not None: curhang['text'] += ' ' + s
            elif cur['hangs']: cur['hangs'][-1]['text'] += ' ' + s
    return arts, extras

# ---- 비교 ----
def norm(s):
    s = strip_rev(s)
    s = re.sub(r'[‧․ㆍ·・∙]', '·', s)   # 가운뎃점 변종 통일
    return re.sub(r'\s+', '', s)

def diff_article(a_old, a_new):
    """한 조의 현행/개정 항·호 비교 → 변경여부 플래그 부여. 동일 marker 정렬."""
    res = {'no': a_new['no'], 'title': a_new['title'],
           'old_header': a_old.get('header',''), 'new_header': a_new.get('header',''),
           'rows': [], 'changed': False}
    if norm(a_old.get('header','')) != norm(a_new.get('header','')):
        res['changed'] = True
    old_h = {h['marker']: h for h in a_old['hangs']}
    new_h = {h['marker']: h for h in a_new['hangs']}
    markers = sorted(set(old_h)|set(new_h), key=lambda x: (x is not None, x if x is not None else -1))
    for mk in markers:
        oh, nh = old_h.get(mk), new_h.get(mk)
        ot = oh['text'] if oh else None
        nt = nh['text'] if nh else None
        ch = (norm(ot or '') != norm(nt or ''))
        # 호 비교
        ho_rows = []
        oho = {h['marker']: h['text'] for h in (oh['hos'] if oh else [])}
        nho = {h['marker']: h['text'] for h in (nh['hos'] if nh else [])}
        for hk in sorted(set(oho)|set(nho)):
            hch = norm(oho.get(hk,'')) != norm(nho.get(hk,''))
            ho_rows.append({'marker':hk,'old':oho.get(hk),'new':nho.get(hk),'changed':hch})
        if any(r['changed'] for r in ho_rows): ch = True
        if ch: res['changed'] = True
        res['rows'].append({'marker':mk,'old':ot,'new':nt,'changed':ch,'hos':ho_rows})
    # 조 제목(단위명) 변경 = 전면 개편 → 접지 않고 전체 펼침
    if norm(a_old.get('header','')) != norm(a_new.get('header','')):
        for r in res['rows']:
            r['changed'] = True
            for h in r['hos']: h['changed'] = True
    return res

def collapse_side(diff, side):
    """현행(side='old') / 개정(side='new') 칸 텍스트 줄 생성 (접기 적용). diff={header,rows}"""
    OMIT = '(생 략)' if side=='old' else '(현행과 같음)'
    oh_ = strip_rev(diff.get('old_header','')); nh_ = strip_rev(diff.get('new_header',''))
    header = oh_ if side=='old' else nh_
    uk = 'bu' if side=='new' else 'n'   # 개정안=볼드+밑줄, 현행=보통(강조 없음)
    rows = diff['rows']
    out, buf = [], []
    def flush():
        if not buf: return
        ms = [m for m in buf if m is not None]
        if not ms:
            # marker 없는 단일 항(=조 본문)만 생략
            out.append(OMIT); buf.clear(); return
        if len(ms)==1: out.append(f"{circ(ms[0])} {OMIT}")
        else: out.append(f"{circ(ms[0])} ~ {circ(ms[-1])} {OMIT}")
        buf.clear()
    for r in rows:
        txt = r['old'] if side=='old' else r['new']
        if txt is None:   # 신설/삭제 한쪽 없음
            if side=='old': flush(); out.append('<신 설>')
            else: flush(); out.append('<삭 제>')
            continue
        if not r['changed']:
            buf.append(r['marker']); continue
        flush()
        # 변경 항: 본문 표시 + 호 접기
        out.append(strip_rev(txt))
        # 호 접기
        hbuf=[]
        def hflush():
            if not hbuf: return
            if len(hbuf)==1: out.append(f"  {hbuf[0]}. {OMIT}")
            else: out.append(f"  {hbuf[0]}. ~ {hbuf[-1]}. {OMIT}")
            hbuf.clear()
        for h in r['hos']:
            ht = h['old'] if side=='old' else h['new']
            if ht is None: continue
            if not h['changed']: hbuf.append(h['marker'])
            else: hflush(); out.append('  '+strip_rev(ht))
        hflush()
    flush()
    if header:
        if out: out[0] = (header + ' ' + out[0]).strip()
        else: out = [header]
    return out

# ---- 단어 단위 밑줄 diff ----
import difflib as _dl
_TOK = re.compile(r'[가-힣A-Za-z0-9·‧․ㆍ]+|\s+|[^가-힣A-Za-z0-9·‧․ㆍ\s]')
def _tok(s): return _TOK.findall(s)
def diff_runs(old_text, new_text):
    """반환 (old_segs, new_segs). seg=(text, underline:bool). 변경 단어만 밑줄."""
    o, n = _tok(strip_rev(old_text)), _tok(strip_rev(new_text))
    sm = _dl.SequenceMatcher(None, o, n, autojunk=False)
    olds, news = [], []
    def emit(segs, toks, ul):
        txt = ''.join(toks)
        if txt == '': return
        if segs and segs[-1][1] == ul: segs[-1] = (segs[-1][0]+txt, ul)
        else: segs.append((txt, ul))
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == 'equal':
            emit(olds, o[i1:i2], False); emit(news, n[j1:j2], False)
        else:
            # 변경/삽입/삭제: 공백 토큰은 밑줄 제외, 단어는 밑줄
            for t in o[i1:i2]: emit(olds, [t], not t.isspace())
            for t in n[j1:j2]: emit(news, [t], not t.isspace())
    return olds, news

# ---- 구조화 렌더링 (밑줄/볼드 run 정보 포함) ----
# 반환: paragraphs. para = list of (text, kind). kind in {'n'(normal),'b'(bold 조헤더),'u'(underline)}
def render_side(diff, side, old_ul=True):
    OMIT = '(생 략)' if side=='old' else '(현행과 같음)'
    oh_ = strip_rev(diff.get('old_header','')); nh_ = strip_rev(diff.get('new_header',''))
    header = oh_ if side=='old' else nh_
    uk = 'bu' if side=='new' else 'n'   # 개정안=볼드+밑줄, 현행=보통(강조 없음)
    rows = diff['rows']
    paras = []
    buf = []
    def flush_hang():
        if not buf: return
        ms=[m for m in buf if m is not None]
        if not ms: paras.append([(OMIT,'n')])
        elif len(ms)==1: paras.append([(f" {circ(ms[0])} {OMIT}",'n')])
        else: paras.append([(f" {circ(ms[0])} ~ {circ(ms[-1])} {OMIT}",'n')])
        buf.clear()
    for r in rows:
        txt = r['old'] if side=='old' else r['new']
        if txt is None:
            flush_hang()
            paras.append([('<신 설>' if side=='old' else '<삭 제>','u')])
            continue
        if not r['changed']:
            buf.append(r['marker']); continue
        flush_hang()
        # 변경 항: 밑줄 run 분해
        os_, ns_ = diff_runs(r['old'] or '', r['new'] or '')
        segs = os_ if side=='old' else ns_
        para = [(t, uk if u else 'n') for t,u in segs if t]
        paras.append(para)
        # 호 접기
        hbuf=[]
        def flush_ho():
            if not hbuf: return
            if len(hbuf)==1: paras.append([(f"  {hbuf[0]}. {OMIT}",'n')])
            else: paras.append([(f"  {hbuf[0]}. ~ {hbuf[-1]}. {OMIT}",'n')])
            hbuf.clear()
        for h in r['hos']:
            o_, n_ = h['old'], h['new']
            if side=='old' and o_ is None:   # 신설된 호 → 현행 측 신설표기
                flush_ho(); paras.append([(f"  {h['marker']}. <신 설>",'u')]); continue
            if side=='new' and n_ is None:   # 삭제된 호 → 개정 측 삭제표기
                flush_ho(); paras.append([(f"  {h['marker']}. 삭제",'u')]); continue
            ht = o_ if side=='old' else n_
            if not h['changed']: hbuf.append(h['marker'])
            elif (o_ is None) or (n_ is None):
                flush_ho(); paras.append([('  '+strip_rev(ht),'n')])  # 한쪽만 존재(맥락) 평문
            else:
                flush_ho()
                ho_o,ho_n = diff_runs(o_, n_)
                hsegs = ho_o if side=='old' else ho_n
                paras.append([('  ','n')]+[(t,uk if u else 'n') for t,u in hsegs if t])
        flush_ho()
    flush_hang()
    # 조 헤더 prepend (제목 변경 시 변경어 밑줄)
    if header:
        if norm(oh_) != norm(nh_):
            ho,hn = diff_runs(oh_, nh_)
            hsegs = ho if side=='old' else hn
            head=[(t,uk if u else 'n') for t,u in hsegs if t]
        else:
            head=[(header,'n')]
        if head:
            head[-1]=(head[-1][0]+' ', head[-1][1])
        if paras: paras[0] = head + paras[0]
        else: paras = [head]
    return paras
