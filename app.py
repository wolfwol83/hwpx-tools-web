# -*- coding: utf-8 -*-
"""
HWPX 규정 정비 웹 앱 (Vercel 서버리스 호환)
- Vercel에서 /tmp 는 요청마다 공유 불보장 → 파일을 요청 내에서만 사용
- org-reform 2단계: 파일 내용을 base64로 form hidden 필드에 포함해 전달
"""
import os, sys, json, uuid, shutil, tempfile, zipfile, traceback, base64, io
from pathlib import Path
from contextlib import redirect_stdout
from flask import (Flask, render_template, request, send_file, Response,
                   redirect, url_for, flash)

BASE_DIR = Path(__file__).parent
TOOLS_DIR = BASE_DIR / "tools"
sys.path.insert(0, str(TOOLS_DIR / "singu_table"))
sys.path.insert(0, str(TOOLS_DIR / "org_reform"))

MAX_CONTENT_LENGTH = 50 * 1024 * 1024  # 50MB

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "hwpx-web-dev-key-change-in-prod")
app.config["MAX_CONTENT_LENGTH"] = MAX_CONTENT_LENGTH


# ── 공통 유틸 ────────────────────────────────────────────────────────────────

def make_tmpdir() -> Path:
    return Path(tempfile.mkdtemp(prefix="hwpx_"))


def save_b64_files(b64_json: str, dest_dir: Path) -> list[Path]:
    """JSON 인코딩된 [{name, data} ...] 리스트를 파일로 복원."""
    paths = []
    for item in json.loads(b64_json):
        p = dest_dir / item["name"]
        p.write_bytes(base64.b64decode(item["data"]))
        paths.append(p)
    return paths


# ── 인덱스 ───────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")


# ══════════════════════════════════════════════════════════════════════════════
# 신구대조표 생성 — 단일 요청: POST → HWPX 파일 직접 반환
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/singu")
def singu_form():
    return render_template("singu.html")


@app.route("/singu", methods=["POST"])
def singu_run():
    old_f   = request.files.get("old_hwpx")
    new_f   = request.files.get("new_hwpx")
    tmpl_f  = request.files.get("tmpl_hwpx")
    jean_il = request.form.get("jean_il", "").strip() or None
    jean_ja = request.form.get("jean_ja", "").strip() or None
    title   = request.form.get("title", "").strip() or None

    if not (old_f and new_f and tmpl_f):
        flash("현행·개정·템플릿 HWPX 파일 세 개를 모두 업로드하세요.", "error")
        return redirect(url_for("singu_form"))

    d = make_tmpdir()
    try:
        old_path  = d / "현행.hwpx";  old_f.save(str(old_path))
        new_path  = d / "개정.hwpx";  new_f.save(str(new_path))
        tmpl_path = d / "템플릿.hwpx"; tmpl_f.save(str(tmpl_path))
        out_path  = d / "신구대조표.hwpx"

        import generate_singu as gs
        buf = io.StringIO()
        with redirect_stdout(buf):
            gs.main(str(old_path), str(new_path), str(tmpl_path), str(out_path),
                    jean_il=jean_il, jean_ja=jean_ja, title=title)
        log = buf.getvalue()

        result_bytes = out_path.read_bytes()
    except Exception:
        shutil.rmtree(d, ignore_errors=True)
        return render_template("singu.html",
                               error=traceback.format_exc(),
                               form=request.form)
    finally:
        shutil.rmtree(d, ignore_errors=True)

    # 결과를 base64로 인코딩 → 다운로드 버튼 포함 결과 페이지 렌더
    result_b64 = base64.b64encode(result_bytes).decode()
    return render_template("singu_result.html",
                           log=log.splitlines(),
                           result_b64=result_b64)


# ══════════════════════════════════════════════════════════════════════════════
# 조직개편 제규정 정비
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/org-reform")
def org_reform_form():
    return render_template("org_reform_step1.html")


@app.route("/org-reform/analyze", methods=["POST"])
def org_reform_analyze():
    old_f   = request.files.get("old_jeje")
    new_f   = request.files.get("new_jeje")
    targets = request.files.getlist("targets")

    if not (old_f and new_f):
        flash("직제규정 개편 전·후 HWPX를 업로드하세요.", "error")
        return redirect(url_for("org_reform_form"))

    d = make_tmpdir()
    try:
        old_path = d / "직제_전.hwpx"; old_f.save(str(old_path))
        new_path = d / "직제_후.hwpx"; new_f.save(str(new_path))

        target_paths = []
        for tf in targets:
            if tf and tf.filename:
                tp = d / tf.filename; tf.save(str(tp))
                target_paths.append(tp)

        from extract_org_changes import extract
        from scan_regs import scan

        spec = extract(str(old_path), str(new_path))
        rep  = scan(spec, [str(p) for p in target_paths]) if target_paths else []

        # 대상 파일 내용을 base64로 직렬화 → step2 form hidden 필드로 전달
        files_payload = json.dumps([
            {"name": p.name, "data": base64.b64encode(p.read_bytes()).decode()}
            for p in target_paths
        ])
        total_b64_kb = len(files_payload) // 1024

    except Exception:
        shutil.rmtree(d, ignore_errors=True)
        return render_template("org_reform_step1.html",
                               error=traceback.format_exc())
    finally:
        shutil.rmtree(d, ignore_errors=True)

    return render_template("org_reform_step2.html",
                           spec=spec, rep=rep,
                           files_payload=files_payload,
                           total_b64_kb=total_b64_kb,
                           target_names=[p.name for p in target_paths])


@app.route("/org-reform/apply", methods=["POST"])
def org_reform_apply():
    # 매핑
    old_terms = request.form.getlist("old_term")
    new_terms = request.form.getlist("new_term")
    mapping   = {o: n for o, n in zip(old_terms, new_terms) if o.strip() and n.strip()}

    rev_date    = request.form.get("rev_date", "").strip() or None
    buchik_text = request.form.get("buchik_text", "").strip() or None
    buchik_list = [f"부칙({rev_date})", buchik_text] if (buchik_text and rev_date) else None

    # base64로 전달된 대상 파일 복원
    files_payload = request.form.get("files_payload", "[]")

    d = make_tmpdir()
    try:
        target_paths = save_b64_files(files_payload, d)

        # 신구대조표 템플릿 (업로드, 선택)
        tmpl_map: dict[str, Path] = {}
        for tf in request.files.getlist("singu_templates"):
            if tf and tf.filename:
                tp = d / f"tmpl_{tf.filename}"; tf.save(str(tp))
                tmpl_map[tf.filename] = tp

        from apply_changes import apply_map
        import generate_singu as gs

        results, errors = [], []
        for src in target_paths:
            stem    = src.stem
            out_rev = d / f"{stem}_개정.hwpx"
            try:
                r = apply_map(str(src), str(out_rev), mapping,
                              rev_date=rev_date, buchik_text=buchik_list)
                entry = {"name": src.name, "revised": out_rev.name,
                         "changes": r["replacements"], "paras": r["changed_paragraphs"],
                         "singu": None}

                tmpl_path = _find_template(tmpl_map, src.name)
                if tmpl_path:
                    out_sg = d / f"{stem}_신구대조표.hwpx"
                    buf = io.StringIO()
                    try:
                        with redirect_stdout(buf):
                            gs.main(str(src), str(out_rev), str(tmpl_path), str(out_sg))
                        entry["singu"] = out_sg.name
                    except Exception as ex:
                        errors.append(f"{src.name} 신구대조표: {ex}")
                results.append(entry)
            except Exception:
                errors.append(f"{src.name}: {traceback.format_exc()}")

        # ZIP 생성
        zip_buf = io.BytesIO()
        with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for entry in results:
                for key in ("revised", "singu"):
                    if entry.get(key):
                        fp = d / entry[key]
                        if fp.exists():
                            zf.write(str(fp), entry[key])
        zip_bytes = zip_buf.getvalue()

    except Exception:
        shutil.rmtree(d, ignore_errors=True)
        # 에러 페이지
        spec_json = request.form.get("spec_json", "{}")
        try: spec = json.loads(spec_json)
        except Exception: spec = {}
        return render_template("org_reform_step2.html",
                               error=traceback.format_exc(),
                               spec=spec, rep=[], files_payload=files_payload,
                               total_b64_kb=len(files_payload)//1024,
                               target_names=[])
    finally:
        shutil.rmtree(d, ignore_errors=True)

    # 결과 페이지 (ZIP을 base64로 내장)
    zip_b64 = base64.b64encode(zip_bytes).decode()
    return render_template("org_reform_result.html",
                           results=results, errors=errors,
                           zip_b64=zip_b64)


def _find_template(tmpl_map: dict, target_name: str):
    for tmpl_name, tmpl_path in tmpl_map.items():
        if target_name in tmpl_name or tmpl_name in target_name:
            return tmpl_path
    return None


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
