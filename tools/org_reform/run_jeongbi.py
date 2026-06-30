# -*- coding: utf-8 -*-
"""조직개편 정비 오케스트레이터: 직제규정 비교→변경 추출→대상 규정 파악→보고서.
수정·신구대조표는 매핑 확정 후 apply_changes.py / singu-table로 별도 실행.
"""
import sys, os, json, argparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from extract_org_changes import extract
from scan_regs import scan

def report_md(spec, rep, old_jeje, new_jeje):
    L=[]
    L.append("# 조직개편 제규정 정비 — 파악 보고서\n")
    L.append(f"- 기준: `{os.path.basename(old_jeje)}` → `{os.path.basename(new_jeje)}`\n")
    L.append("## 1. 조직명 변경 (직제규정 비교 자동 추출)\n")
    L.append("| 구분 | 명칭 |")
    L.append("|---|---|")
    L.append(f"| 폐지/구명칭 | {', '.join(spec['removed_terms']) or '-'} |")
    L.append(f"| 신설/신명칭 | {', '.join(spec['added_terms']) or '-'} |")
    if spec['auto_renames']:
        L.append(f"| 1:1 개칭(자동후보) | {', '.join(f'{o}→{n}' for o,n in spec['auto_renames'])} |")
    L.append("\n> 폐지·신설이 1:1이 아닌 재편이면 옛→새 매핑은 검토·확정 필요.\n")
    L.append("## 2. 영향 문서 (옛 명칭 출현)\n")
    if not rep:
        L.append("_옛 명칭이 발견된 대상 문서 없음._\n")
    for r in rep:
        if r.get('error'):
            L.append(f"### {r['file']}  ⚠️ {r['error']}"); continue
        L.append(f"### {r['file']}")
        L.append("| 옛 명칭 | 출현 위치 | 건수 |")
        L.append("|---|---|---|")
        for h in r['hits']:
            locs='; '.join(h['locations'])
            L.append(f"| {h['term']} | {locs} | {h['count']} |")
        L.append("")
    L.append("## 3. 다음 단계\n")
    L.append("1. 옛→새 매핑 확정(재편은 사람이 판단).")
    L.append("2. `apply_changes.py`로 영향 문서 치환 수정 → 개정본.")
    L.append("3. 각 개정본에 `singu-table` 실행 → 신구대조표.\n")
    return '\n'.join(L)

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('old_jeje'); ap.add_argument('new_jeje')
    ap.add_argument('targets', nargs='*', help='스캔할 제규정 HWPX들')
    ap.add_argument('--out', default='파악보고서.md')
    ap.add_argument('--spec-out', default='change_spec.json')
    a=ap.parse_args()
    spec=extract(a.old_jeje, a.new_jeje)
    json.dump(spec, open(a.spec_out,'w',encoding='utf-8'), ensure_ascii=False, indent=2)
    rep=scan(spec, a.targets) if a.targets else []
    md=report_md(spec, rep, a.old_jeje, a.new_jeje)
    open(a.out,'w',encoding='utf-8').write(md)
    print(f"변경 추출: 폐지 {len(spec['removed_terms'])}·신설 {len(spec['added_terms'])}")
    print(f"영향 문서: {len([r for r in rep if r.get('hits')])}건")
    print(f"보고서: {a.out} / 변경정의: {a.spec_out}")

if __name__=='__main__':
    main()
