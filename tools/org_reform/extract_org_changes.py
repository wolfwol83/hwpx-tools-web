# -*- coding: utf-8 -*-
"""두 직제규정(개편 전/후)을 비교하여 조직명 변경(옛→새, 신설/폐지)을 추출."""
import sys, os, re, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from reglib import parse, strip_rev, norm, diff_runs

def jo3_depts(arts):
    """제3조②항의 부서 목록 추출."""
    for a in arts:
        if a['no']==3 and '조직' in a.get('title',''):
            for h in a['hangs']:
                if h.get('marker')==2:
                    t=strip_rev(h['text'])
                    m=re.search(r'위하여\s*(.+?)\s*의 부서와', t)
                    if m:
                        return [d.strip() for d in re.split(r'[,，]', m.group(1)) if d.strip()]
    return []

def jo_unit_titles(arts):
    """조 제목이 조직 단위명인 것(실/본부/연구소/소/아카데미/본부/원/실)."""
    titles=set()
    for a in arts:
        t=a.get('title','').strip()
        if re.search(r'(실|본부|연구소|소|아카데미|원|단|센터)$', t) and len(t)>=3 \
           and not re.search(r'(목적|범위|조직|정원|구성|위임|책임|대행|기준)', t):
            titles.add(t)
    return titles

def extract(old_path, new_path):
    old_arts,_=parse(old_path); new_arts,_=parse(new_path)
    old_d=jo3_depts(old_arts); new_d=jo3_depts(new_arts)
    old_set, new_set = set(old_d), set(new_d)
    removed = [d for d in old_d if d not in new_set]   # 옛 명칭(폐지/개칭 전)
    added   = [d for d in new_d if d not in old_set]    # 새 명칭(신설/개칭 후)

    # 조 제목 단위명도 보강
    old_titles=jo_unit_titles(old_arts); new_titles=jo_unit_titles(new_arts)
    for t in (old_titles-new_titles):
        if t not in removed: removed.append(t)
    for t in (new_titles-old_titles):
        if t not in added: added.append(t)

    # 1:1 개칭 후보: 제3조③(직위) 등에서 단어 단위 변경 탐지
    renames=[]
    old_by={a['no']:a for a in old_arts}; new_by={a['no']:a for a in new_arts}
    for no in set(old_by)&set(new_by):
        oa,na=old_by[no],new_by[no]
        oh={h.get('marker'):h['text'] for h in oa['hangs']}
        nh={h.get('marker'):h['text'] for h in na['hangs']}
        for mk in set(oh)&set(nh):
            if norm(oh[mk])!=norm(nh[mk]):
                o,n=diff_runs(oh[mk],nh[mk])
                ow=[t for t,u in o if u and t.strip()]
                nw=[t for t,u in n if u and t.strip()]
                # 단일 토큰 치환만 1:1 후보
                if len(ow)==1 and len(nw)==1 and ow[0]!=nw[0]:
                    pair=(ow[0],nw[0])
                    if pair not in renames: renames.append(pair)

    return {
        'removed_terms': removed,   # 대상 규정에서 찾아야 할 옛 명칭
        'added_terms': added,       # 새 명칭 후보
        'auto_renames': renames,    # 단어 단위 1:1 개칭(자동 적용 후보)
        'note': '폐지/신설이 1:1이 아니면(재편) 옛→새 매핑은 사용자 확정 필요',
    }

if __name__=='__main__':
    res=extract(sys.argv[1], sys.argv[2])
    print(json.dumps(res, ensure_ascii=False, indent=2))
