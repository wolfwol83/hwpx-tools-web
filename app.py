# -*- coding: utf-8 -*-
import os, sys, json, uuid, shutil, tempfile, zipfile, traceback
from pathlib import Path
from flask import (Flask, render_template, request, send_file,
                   session, redirect, url_for, jsonify, flash)

BASE_DIR = Path(__file__).parent
TOOLS_DIR = BASE_DIR / "tools"
# 각 스크립트가 __file__ 기준으로 자기 디렉터리를 path에 추가하므로
# app에서는 도구 디렉터리만 미리 추가해두면 충분
sys.path.insert(0, str(TOOLS_DIR / "singu_table"))
sys.path.insert(0, str(TOOLS_DIR / "org_reform"))
sys.path.insert(0, str(TOOLS_DIR))

UPLOAD_FOLDER = Path(tempfile.gettempdir()) / "hwpx_web_sessions"
UPLOAD_FOLDER.mkdir(exist_ok=True)
MAX_CONTENT_LENGTH = 50 * 1024 * 1024  # 50MB

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "hwpx-web-dev-key-change-in-prod")
app.config["MAX_CONTENT_LENGTH"] = MAX_CONTENT_LENGTH


# ── 공통 유틸 ────────────────────────────────────────────────────────────────

def session_dir(sid: str) -> Path:
    d = UPLOAD_FOLDER / sid
    d.mkdir(exist_ok=True)
    return d


def save_upload(file, dest_dir: Path, name: str = None) -> Path:
    fname = name or file.filename
    path = dest_dir / fname
    file.save(str(path))
    return path


# ── 인덱스 ───────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")


# ══════════════════════════════════════════════════════════════════════════════
# 신구대조표 생성
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/singu")
def singu_form():
    return render_template("singu.html")


@app.route("/singu", methods=["POST"])
def singu_run():
    old_f   = request.files.get("old_hwpx")
    new_f   = request.files.get("new_hwpx")
    tmpl_f  = request.files.get("tmpl_hwpx")
    jean_il = request.form.get("jean_il", "").strip()
    jean_ja = request.form.get("jean_ja", "").strip()
    title   = request.form.get("title", "").strip() or None

    if not (old_f and new_f and tmpl_f):
        flash("현행·개정·템플릿 HWPX 파일 세 개를 모두 업로드하세요.", "error")
        return redirect(url_for("singu_form"))

    sid = str(uuid.uuid4())
    d   = session_dir(sid)

    old_path  = save_upload(old_f,  d, "현행.hwpx")
    new_path  = save_upload(new_f,  d, "개정.hwpx")
    tmpl_path = save_upload(tmpl_f, d, "템플릿.hwpx")
    out_path  = d / "신구대조표.hwpx"

    log_lines = []
    try:
        import io
        from contextlib import redirect_stdout
        import generate_singu as gs

        buf = io.StringIO()
        with redirect_stdout(buf):
            gs.main(
                str(old_path), str(new_path), str(tmpl_path), str(out_path),
                jean_il=jean_il or None,
                jean_ja=jean_ja or None,
                title=title,
            )
        log_lines = buf.getvalue().splitlines()
    except Exception:
        shutil.rmtree(d, ignore_errors=True)
        return render_template("singu.html",
                               error=traceback.format_exc(),
                               form=request.form)

    session["singu_sid"]  = sid
    session["singu_log"]  = log_lines
    return redirect(url_for("singu_result"))


@app.route("/singu/result")
def singu_result():
    sid = session.get("singu_sid")
    if not sid:
        return redirect(url_for("singu_form"))
    out = session_dir(sid) / "신구대조표.hwpx"
    if not out.exists():
        flash("결과 파일을 찾을 수 없습니다. 다시 시도하세요.", "error")
        return redirect(url_for("singu_form"))
    return render_template("singu_result.html",
                           log=session.get("singu_log", []),
                           sid=sid)


@app.route("/singu/download/<sid>")
def singu_download(sid):
    out = session_dir(sid) / "신구대조표.hwpx"
    if not out.exists():
        return "파일 없음", 404
    return send_file(str(out), as_attachment=True,
                     download_name="신구대조표.hwpx",
                     mimetype="application/octet-stream")


# ══════════════════════════════════════════════════════════════════════════════
# 조직개편 제규정 정비 (2단계)
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/org-reform")
def org_reform_form():
    return render_template("org_reform_step1.html")


@app.route("/org-reform/analyze", methods=["POST"])
def org_reform_analyze():
    old_f    = request.files.get("old_jeje")
    new_f    = request.files.get("new_jeje")
    targets  = request.files.getlist("targets")

    if not (old_f and new_f):
        flash("직제규정 개편 전·후 HWPX를 업로드하세요.", "error")
        return redirect(url_for("org_reform_form"))

    sid = str(uuid.uuid4())
    d   = session_dir(sid)

    old_path = save_upload(old_f, d, "직제_전.hwpx")
    new_path = save_upload(new_f, d, "직제_후.hwpx")

    target_paths = []
    for tf in targets:
        if tf and tf.filename:
            tp = save_upload(tf, d, tf.filename)
            target_paths.append(tp)

    try:
        from extract_org_changes import extract
        from scan_regs import scan

        spec = extract(str(old_path), str(new_path))
        rep  = scan(spec, [str(p) for p in target_paths]) if target_paths else []
    except Exception:
        shutil.rmtree(d, ignore_errors=True)
        return render_template("org_reform_step1.html",
                               error=traceback.format_exc())

    # 보고서 저장
    (d / "change_spec.json").write_text(
        json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    (d / "scan_report.json").write_text(
        json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")

    session["org_sid"]          = sid
    session["org_target_names"] = [p.name for p in target_paths]
    return redirect(url_for("org_reform_review"))


@app.route("/org-reform/review")
def org_reform_review():
    sid = session.get("org_sid")
    if not sid:
        return redirect(url_for("org_reform_form"))
    d = session_dir(sid)
    spec = json.loads((d / "change_spec.json").read_text(encoding="utf-8"))
    rep  = json.loads((d / "scan_report.json").read_text(encoding="utf-8"))
    return render_template("org_reform_step2.html",
                           spec=spec, rep=rep, sid=sid,
                           target_names=session.get("org_target_names", []))


@app.route("/org-reform/apply", methods=["POST"])
def org_reform_apply():
    sid = session.get("org_sid")
    if not sid:
        return redirect(url_for("org_reform_form"))

    d = session_dir(sid)
    spec = json.loads((d / "change_spec.json").read_text(encoding="utf-8"))

    # 사용자 확정 매핑
    old_terms = request.form.getlist("old_term")
    new_terms = request.form.getlist("new_term")
    mapping   = {o: n for o, n in zip(old_terms, new_terms)
                 if o.strip() and n.strip()}

    rev_date   = request.form.get("rev_date", "").strip() or None
    buchik_text= request.form.get("buchik_text", "").strip() or None
    buchik_list= None
    if buchik_text and rev_date:
        buchik_list = [f"부칙({rev_date})", buchik_text]

    # 신구대조표 템플릿 파일 (선택, 대상 파일명별)
    tmpl_files = {}
    for tf in request.files.getlist("singu_templates"):
        if tf and tf.filename:
            name = tf.filename
            tp = d / f"tmpl_{name}"
            tf.save(str(tp))
            # 대상파일명과 매칭: 파일명 앞부분 일치 우선
            tmpl_files[name] = tp

    target_names = session.get("org_target_names", [])
    results = []
    errors  = []

    try:
        from apply_changes import apply_map
        import io
        from contextlib import redirect_stdout
        import generate_singu as gs
    except Exception:
        return render_template("org_reform_step2.html",
                               error=traceback.format_exc(),
                               spec=spec,
                               rep=json.loads((d / "scan_report.json").read_text(encoding="utf-8")),
                               sid=sid,
                               target_names=target_names)

    for name in target_names:
        src = d / name
        if not src.exists():
            errors.append(f"{name}: 원본 파일 없음")
            continue

        stem    = Path(name).stem
        out_rev = d / f"{stem}_개정.hwpx"

        try:
            r = apply_map(str(src), str(out_rev), mapping,
                          rev_date=rev_date, buchik_text=buchik_list)
            entry = {"name": name, "revised": out_rev.name,
                     "changes": r["replacements"], "paras": r["changed_paragraphs"],
                     "singu": None}

            # 신구대조표 생성 (템플릿 있을 때만)
            tmpl_path = _find_template(tmpl_files, name, d)
            if tmpl_path and tmpl_path.exists():
                out_sg = d / f"{stem}_신구대조표.hwpx"
                buf = io.StringIO()
                try:
                    with redirect_stdout(buf):
                        gs.main(str(src), str(out_rev), str(tmpl_path), str(out_sg))
                    entry["singu"] = out_sg.name
                except Exception as ex:
                    errors.append(f"{name} 신구대조표 생성 오류: {ex}")

            results.append(entry)
        except Exception as ex:
            errors.append(f"{name}: {traceback.format_exc()}")

    # 결과 ZIP 묶기
    zip_path = d / "결과.zip"
    with zipfile.ZipFile(str(zip_path), "w", zipfile.ZIP_DEFLATED) as zf:
        for entry in results:
            rev_file = d / entry["revised"]
            if rev_file.exists():
                zf.write(str(rev_file), entry["revised"])
            if entry.get("singu"):
                sg_file = d / entry["singu"]
                if sg_file.exists():
                    zf.write(str(sg_file), entry["singu"])

    session["org_results"] = results
    session["org_errors"]  = errors
    return redirect(url_for("org_reform_result"))


def _find_template(tmpl_files: dict, target_name: str, d: Path):
    """템플릿 파일 매칭: 정확히 일치 → 없으면 None."""
    for tmpl_name, tmpl_path in tmpl_files.items():
        if target_name in tmpl_name or tmpl_name in target_name:
            return tmpl_path
    return None


@app.route("/org-reform/result")
def org_reform_result():
    sid = session.get("org_sid")
    if not sid:
        return redirect(url_for("org_reform_form"))
    return render_template("org_reform_result.html",
                           results=session.get("org_results", []),
                           errors=session.get("org_errors", []),
                           sid=sid)


@app.route("/org-reform/download/<sid>")
def org_reform_download(sid):
    zip_path = session_dir(sid) / "결과.zip"
    if not zip_path.exists():
        return "파일 없음", 404
    return send_file(str(zip_path), as_attachment=True,
                     download_name="조직개편_정비결과.zip",
                     mimetype="application/zip")


# ── 정리 (선택) ──────────────────────────────────────────────────────────────

@app.cli.command("cleanup")
def cleanup_sessions():
    """오래된 세션 디렉터리 정리 (수동 실행)."""
    import time
    cutoff = time.time() - 3600 * 24  # 24시간 이상 된 것
    for d in UPLOAD_FOLDER.iterdir():
        if d.is_dir() and d.stat().st_mtime < cutoff:
            shutil.rmtree(d, ignore_errors=True)
            print(f"삭제: {d.name}")


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
