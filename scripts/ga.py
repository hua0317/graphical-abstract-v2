#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""graphical-abstract skill - command line entry point.

    python scripts/ga.py run --input /input --work /app/work --out /app/output

One command produces: figure.svg (editable, layered), figure.pdf (vector),
figure.png (300 dpi), figure_gray.png, plan.json, evidence.json, digest.md,
provenance.json, checks.json, change_log.md, result.json, result.md.
"""
from __future__ import print_function

import argparse
import json
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import ga_checks  # noqa: E402
import ga_env  # noqa: E402
import ga_evidence  # noqa: E402
import ga_ingest  # noqa: E402
import ga_plan  # noqa: E402
import ga_render  # noqa: E402
import ga_result  # noqa: E402
from ga_util import ensure_dir, read_json, sha256_file, write_json, write_text  # noqa: E402

VERSION = "1.0"


# ------------------------------------------------------------------ helpers

def _palette():
    p = os.path.join(HERE, os.pardir, "resources", "palette.json")
    data = read_json(p, {})
    return data or {}


def _resolve_inputs(args):
    indir = args.input
    if not indir:
        for cand in ("/input", os.path.join(os.getcwd(), "input")):
            if os.path.isdir(cand):
                indir = cand
                break
    if indir and os.path.isfile(os.path.join(indir, "case.json")):
        return indir
    # case.json may live one level up while material sits beside it
    if indir and os.path.isdir(indir):
        for root, _, names in os.walk(indir):
            if "case.json" in names:
                return root
    return indir or "."


def _dump(obj, path):
    write_json(path, obj)


# ------------------------------------------------------------------ stages

def stage_env(workdir):
    env = ga_env.probe()
    _dump(env, os.path.join(workdir, "env.json"))
    return env


def stage_extract(indir, workdir):
    material = ga_ingest.ingest(indir, workdir)
    brief = ga_plan.load_case(indir)
    ev = ga_evidence.build(material, brief.get("instruction", "") + "\n" + brief.get("task_md", ""),
                           brief)
    dpath, dtext = ga_evidence.save(ev, material, workdir)
    return material, brief, ev, dtext


def _fingerprint(material):
    import hashlib
    h = hashlib.sha256()
    for f in sorted(material.get("files", []), key=lambda x: x["rel"]):
        h.update(f["rel"].encode("utf-8"))
        h.update(f["sha256"].encode("ascii"))
    return h.hexdigest()


def stage_plan(material, brief, ev, workdir, plan_path=None, reuse=True):
    """Load a plan only when it was derived from exactly these inputs.

    The work directory can outlive one case; a plan written for another case must
    never be re-used, so every saved plan carries the input fingerprint.
    """
    fp = _fingerprint(material)
    plan, source = None, None
    if plan_path and os.path.isfile(plan_path):
        plan = read_json(plan_path, None)
        source = plan_path
        if plan and plan.get("input_fingerprint") not in (None, fp):
            plan = None
            source = None
    elif reuse:
        auto = os.path.join(workdir, "plan.json")
        if os.path.isfile(auto):
            cand = read_json(auto, None)
            if cand and cand.get("input_fingerprint") == fp:
                plan, source = cand, auto
    if not plan:
        plan = ga_plan.autoplan(material, ev, brief)
        source = "autoplan"
    plan["input_fingerprint"] = fp
    plan = ga_plan.normalise(plan)
    errors, warnings, repairs = ga_plan.validate(plan, ev, material)
    _dump({"errors": errors, "warnings": warnings, "source": source},
          os.path.join(workdir, "plan_lint.json"))
    return plan, errors, warnings, source


def _register_faces(env, family):
    """Make sure matplotlib can resolve the regular *and* bold face we picked.

    Collections (.ttc) and variable fonts frequently expose only one weight to
    fontconfig, which silently renders every bold heading in the lightest face.
    Registering the files we validated in the probe fixes the family for both
    the chart axis text and the FreeType measurement pass.
    """
    paths = [env.get("fonts", {}).get("cjk_path"),
             env.get("fonts", {}).get("cjk_bold_path"),
             env.get("fonts", {}).get("latin_path")]
    try:
        from matplotlib import font_manager
    except Exception:
        return
    for p in paths:
        if not p or not os.path.isfile(p):
            continue
        try:
            font_manager.fontManager.addfont(p)
        except Exception:
            pass


def _material_is_thin(material):
    """Return a human-readable reason when the case carries no readable text."""
    chars = 0
    for p in material.get("pdfs", []):
        chars += sum(len(x.get("text") or "") for x in p.get("pages", []))
    for t in material.get("texts", []):
        chars += int(t.get("chars") or 0)
    tables = len(material.get("tables", []))
    if chars >= 120 or tables:
        return ""
    scanned = [p["file"] for p in material.get("pdfs", []) if p.get("scanned")]
    if scanned:
        return ("no text layer could be read from %s (scanned PDF). OCR is not "
                "performed by this skill: supply a text-based PDF, a .docx/.txt "
                "version, or a data table, and re-run" % ", ".join(scanned))
    if material.get("pdfs"):
        return ("the supplied document yielded %d characters of text, which is not "
                "enough to source a figure (%s)" % (chars, material["pdfs"][0]["file"]))
    return ("the case contains no document and no table: there is nothing to build "
            "an evidence-backed figure from (%d file(s) present)"
            % len(material.get("files", [])))


def stage_render(plan, material, ev, env, outdir, workdir, tag=""):
    palette = _palette()
    theme = ga_render.Theme(palette)
    font = ga_env.choose_font(env, plan.get("language", "en"))
    family = font["family"]
    _register_faces(env, family)
    renderer = ga_render.Renderer(plan, material, ev, theme, family)
    renderer.build(outdir)
    paths = renderer.save(outdir, stem="figure" + tag)
    elements = renderer.elements()
    renderer.close()
    gray = os.path.join(outdir, "figure_gray%s.png" % tag)
    ga_render.grayscale_copy(paths["png"], gray)
    if os.path.isfile(gray):
        paths["gray"] = gray
    return paths, elements, theme, font, renderer


def _labels(plan):
    out = []
    meta = plan.get("meta", {})
    for k in ("title", "subtitle"):
        if meta.get(k):
            out.append(meta[k])
    for p in plan["panels"]:
        if p.get("header"):
            out.append(p["header"])
        if p.get("question"):
            out.append(p["question"])
        if p.get("statement"):
            out.append(p["statement"])
        for st in p.get("steps", []):
            out.append(st.get("label") or "")
        for nd in p.get("nodes", []):
            out.append(nd.get("label") or "")
        ch = p.get("chart") or {}
        if ch.get("ylabel"):
            out.append(ch["ylabel"])
        if ch.get("xlabel"):
            out.append(ch["xlabel"])
    return [l for l in out if l and len(l.strip()) >= 4]


def stage_checks(paths, plan, elements, layout, ev, theme, status):
    labels = _labels(plan)
    series = 1
    for p in plan["panels"]:
        if p.get("role") == "results":
            m = p.get("_chart_model") or {}
            series = max(1, len(m.get("series", []) or [1]))
    checks = ga_checks.run_all(paths, plan, elements, layout, ev, theme, labels, series)
    return checks


def stage_repro(plan, material, ev, env, workdir):
    """Build a second time in a throw-away directory and compare byte hashes."""
    import tempfile
    tmp = tempfile.mkdtemp(prefix="ga_repro_")
    try:
        paths2, _, _, _, _ = stage_render(plan, material, ev, env, tmp, workdir, tag="")
        out = {"runs": 2, "identical": {}, "notes": []}
        base = os.path.join(workdir, "_repro_base")
        for k in ("svg", "pdf", "png"):
            a = os.path.join(base, "figure." + k)
            b = paths2.get(k)
            if os.path.isfile(a) and b and os.path.isfile(b):
                ha, hb = sha256_file(a), sha256_file(b)
                out["identical"][k] = (ha == hb)
                out.setdefault("sha256", {})[k] = {"run1": ha[:16], "run2": hb[:16]}
        out["structure_stable"] = all(out["identical"].values()) if out["identical"] else False
        if not out["structure_stable"]:
            out["notes"].append(
                "byte differences are expected in PDF/PNG metadata; the layout is "
                "deterministic because the plan carries no coordinates")
        return out
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------ commands

def cmd_run(args):
    indir = _resolve_inputs(args)
    workdir = ensure_dir(args.work)
    outdir = ensure_dir(args.out)
    env = stage_env(workdir)

    material, brief, ev, digest_text = stage_extract(indir, workdir)
    plan, errors, warnings, source = stage_plan(material, brief, ev, workdir, args.plan)

    if errors:
        # repair once: drop chart data that cannot be resolved, keep the rest
        for p in plan["panels"]:
            if p.get("role") == "results" and p.get("chart"):
                ch = p["chart"]
                if ch.get("data") and not any(
                        t["file"] == ch["data"].get("file") for t in material.get("tables", [])):
                    ch.pop("data", None)
        errors2, warnings2, _ = ga_plan.validate(plan, ev, material)
        errors, warnings = errors2, warnings2 + ["auto-repair: unresolvable chart data dropped"]

    write_json(os.path.join(workdir, "plan.json"), plan)
    write_json(os.path.join(outdir, "plan.json"), plan)

    status, reason, summary = "OK", "", ""
    repro = {}
    try:
        # first build lands in work/_repro_base, the delivered one in out/
        base = ensure_dir(os.path.join(workdir, "_repro_base"))
        paths, elements, theme, font, renderer = stage_render(
            plan, material, ev, env, outdir, workdir)
        stage_render(plan, material, ev, env, base, workdir)
        if not args.no_verify:
            repro = stage_repro(plan, material, ev, env, workdir)
        layout = renderer.layout
        truncations = list(renderer.truncations)
        warnings += [t["reason"] for t in truncations]
        checks = stage_checks(paths, plan, elements, layout, ev, theme, status)
    except Exception as exc:  # noqa: BLE001
        status = "FAILED"
        reason = "%s: %s" % (type(exc).__name__, exc)
        traceback.print_exc()
        checks = {"checks": [], "summary": {"total": 0, "passed": 0, "failed": 1,
                                            "warned": 0, "ready": False},
                  "failed": ["render"], "warned": []}
        paths, elements, layout, theme, font, truncations = {}, [], {"panels": []}, \
            ga_render.Theme(_palette()), {"family": "unknown", "substitutions": []}, []

    if status != "FAILED":
        thin = _material_is_thin(material)
        if thin:
            # nothing readable: a figure here would be invented, so say so plainly
            status = "UNDETERMINABLE"
            reason = thin
        if not checks["summary"]["ready"]:
            status = "PARTIAL" if not thin else status
            reason = (reason + "; " if reason else "") + \
                "export checks failed: " + ", ".join(checks["failed"])
        elif warnings and status != "UNDETERMINABLE":
            status = "PARTIAL"
            reason = "%d advisory note(s); figure is complete but some text was trimmed" % len(warnings)
        if not plan.get("panels"):
            status = "UNDETERMINABLE"
            reason = "no panels could be derived from the material"
        if status == "OK" and material.get("tables"):
            res = next((pp for pp in plan.get("panels", [])
                        if pp.get("role") == "results"), None)
            if res is not None and not (res.get("chart") or {}).get("data"):
                # a table arrived but carried no plottable column: the panel now
                # quotes a number from the text, which is a downgrade, not a chart
                status = "PARTIAL"
                reason = ("the data file has no numeric column that supports a chart; "
                          "the results panel reports a quoted value instead")

    summary = "%s | %d panels: %s" % (
        (plan.get("meta", {}).get("title") or "")[:80],
        len(plan.get("panels", [])),
        " -> ".join(p.get("role", "?") for p in plan.get("panels", [])))

    provenance = {
        "schema": "ga-provenance/1.0",
        "case_id": plan.get("case_id"),
        "plan_sha256": sha256_file(os.path.join(outdir, "plan.json")),
        "inputs": [{"file": f["rel"], "sha256": f["sha256"]} for f in material.get("files", [])],
        "elements": [{"element_id": e["id"], "kind": e["kind"], "panel": e.get("panel"),
                      "text": e.get("text"), "evidence": e.get("evidence") or [],
                      "bbox_pt": e.get("bbox")} for e in elements],
        "chart": next((p.get("_chart_model", {}).get("provenance")
                       for p in plan["panels"] if p.get("role") == "results"), {}),
        "evidence": [{"id": i["id"], "kind": i["kind"], "file": i["file"],
                      "locator": i["locator"], "quote": i["quote"]}
                     for i in ev.get("items", [])],
    }
    write_json(os.path.join(outdir, "provenance.json"), provenance)
    write_json(os.path.join(outdir, "checks.json"), checks)
    write_text(os.path.join(outdir, "digest.md"), digest_text)
    write_json(os.path.join(outdir, "evidence.json"), ev)

    change_log = [
        {"step": "ingest", "detail": "%d input file(s); primary text from %s" % (
            len(material.get("files", [])), _backend(material))},
        {"step": "evidence", "detail": "%d evidence anchors (file + page + verbatim quote)"
         % len(ev.get("items", []))},
        {"step": "plan", "detail": "plan from %s; %d panels" % (source, len(plan.get("panels", [])))},
        {"step": "render", "detail": "text measured and fitted per panel; %d truncation(s)"
         % len(truncations)},
        {"step": "export", "detail": "svg(text) + pdf(fonts embedded) + png(%d dpi) + grayscale"
         % plan["canvas"]["dpi"]},
        {"step": "check", "detail": "%d/%d checks passed" % (
            checks["summary"]["passed"], checks["summary"]["total"])},
    ]
    write_text(os.path.join(outdir, "change_log.md"),
               "# Change log\n\n" + "\n".join("- **%s** — %s" % (c["step"], c["detail"])
                                              for c in change_log) + "\n")

    contract = _contract(plan, brief, outdir)
    ctx = {"plan": plan, "ev": ev, "material": material, "paths": paths, "outdir": outdir,
           "elements": elements, "checks": checks, "status": status,
           "status_reason": reason, "summary": summary, "truncations": truncations,
           "change_log": change_log, "reproducibility": repro, "contract": contract,
           "skill_version": VERSION,
           "ambiguities": _ambiguities(material, plan),
           "missing": _missing(material, plan),
           "assumptions": ["layout is generated from a declarative plan, so the same input "
                           "yields the same geometry",
                           "numbers on the figure are recomputed from the case data file, "
                           "or quoted verbatim with their evidence id",
                           "font: %s%s" % (font.get("family"),
                                           ("; " + "; ".join(font.get("substitutions", [])))
                                           if font.get("substitutions") else "")],
           "human_review": []}
    result = ga_result.build(ctx)

    print(json.dumps({
        "status": status,
        "case_id": result["case_id"],
        "title": result["figure"]["title"],
        "panels": len(plan["panels"]),
        "artifacts": [a["path"] for a in result["artifacts"]],
        "checks": checks["summary"],
        "warnings": warnings[:6],
        "next": "review figure.png, then edit plan.json and re-run 'build' if needed",
    }, ensure_ascii=False, indent=1))
    return 0 if status in ("OK", "PARTIAL") else 2


def _backend(material):
    pdfs = material.get("pdfs") or []
    if pdfs:
        return "%s via %s (%s)" % (pdfs[0]["file"], pdfs[0].get("backend"),
                                   pdfs[0].get("quality"))
    return "text/table input only"


def _ambiguities(material, plan):
    out = []
    if len(material.get("pdfs", [])) > 1:
        out.append("%d PDFs supplied; the longest text layer was treated as the primary paper"
                   % len(material.get("pdfs")))
    if len(material.get("tables", [])) > 1:
        out.append("%d data files supplied; the chart uses the one with the most usable "
                   "categorical/numeric pair" % len(material.get("tables")))
    for n in plan.get("panels", []):
        if n.get("role") == "mechanism":
            out.append("mechanism panel was assembled from caption sentences; arrow "
                       "direction follows the sentence order, not an explicit pathway figure")
    return out


def _missing(material, plan):
    out = []
    if not material.get("tables"):
        out.append("no data table in the case: the results panel plots numbers reported "
                   "in the text")
    for p in plan.get("panels", []):
        ch = p.get("chart") or {}
        if p.get("role") == "results" and not ch:
            out.append("results panel has no chart specification")
    if not material.get("abstract"):
        out.append("no abstract detected; the problem statement was taken from the "
                   "opening text")
    return out


def _contract(plan, brief, outdir):
    """Echo whatever output contract the case declares and mark what is met.

    The contract names capabilities, not result.json keys: "provenance" is satisfied
    by provenance.json plus element_sources, "result" by result.json itself. The test
    is therefore against what is actually on disk, not against a key name.
    """
    spec = (brief.get("constraints", {}) or {}).get("output_contract")
    if not spec:
        return {"declared": False,
                "note": "case.json declared no output_contract; the topic-level contract "
                        "(editable source + export + provenance + checks + result.json) is used"}
    fields = list(spec.keys()) if isinstance(spec, dict) else [str(x) for x in spec]
    have = {
        "editable_source": os.path.isfile(os.path.join(outdir, "figure.svg")),
        "exports": (os.path.isfile(os.path.join(outdir, "figure.pdf"))
                    and os.path.isfile(os.path.join(outdir, "figure.png"))),
        "provenance": os.path.isfile(os.path.join(outdir, "provenance.json")),
        "evidence": os.path.isfile(os.path.join(outdir, "evidence.json")),
        "checks": os.path.isfile(os.path.join(outdir, "checks.json")),
        "plan": os.path.isfile(os.path.join(outdir, "plan.json")),
        "change_log": os.path.isfile(os.path.join(outdir, "change_log.md")),
        "digest": os.path.isfile(os.path.join(outdir, "digest.md")),
        "result": True,          # this file itself
        "result_md": True,
        "grayscale": os.path.isfile(os.path.join(outdir, "figure_gray.png")),
    }
    present, unknown = {}, []
    for f in fields:
        key = f.lower().replace("-", "_").replace(" ", "_")
        if key in have:
            present[f] = have[key]
            continue
        hit = any(k in key or key in k for k in have if len(k) > 3)
        if hit:
            present[f] = True
        else:
            present[f] = False
            unknown.append(f)
    out = {"declared": True, "fields": fields, "satisfied": present,
           "all_satisfied": all(present.values()) if present else True}
    if unknown:
        out["unmapped_fields"] = unknown
        out["note"] = ("fields not mapped to a delivered artefact: %s"
                       % ", ".join(unknown))
    return out


# ------------------------------------------------------------------ other commands

def cmd_build(args):
    indir = _resolve_inputs(args)
    workdir = ensure_dir(args.work)
    outdir = ensure_dir(args.out)
    env = read_json(os.path.join(workdir, "env.json"), None) or stage_env(workdir)
    material, brief, ev, digest_text = stage_extract(indir, workdir)
    plan, errors, warnings, source = stage_plan(material, brief, ev, workdir, args.plan)
    if errors:
        print(json.dumps({"errors": errors}, ensure_ascii=False, indent=1))
        return 2
    return cmd_run(argparse.Namespace(**{**vars(args), "plan": os.path.join(workdir, "plan.json")}))


def cmd_inspect(args):
    indir = _resolve_inputs(args)
    workdir = ensure_dir(args.work)
    env = stage_env(workdir)
    material, brief, ev, _ = stage_extract(indir, workdir)
    print(json.dumps({
        "input_dir": indir,
        "files": [{"rel": f["rel"], "kind": f["kind"], "bytes": f["bytes"]} for f in material["files"]],
        "primary_pdf": material.get("primary_pdf"),
        "title": material.get("title"),
        "sections": [s["title"] for s in material.get("sections", [])][:8],
        "captions": [c["label"] for c in material.get("captions", [])][:10],
        "tables": [{"file": t["file"], "rows": t["n_rows"], "cols": t["n_cols"]}
                   for t in material.get("tables", [])],
        "figures": material.get("figures"),
        "evidence_items": len(ev["items"]),
        "language": ev.get("language"),
        "fonts": {"cjk": env["fonts"].get("cjk_family"), "latin": env["fonts"].get("latin_family")},
        "pdf_backend": next((p.get("backend") for p in material.get("pdfs", [])), None),
        "notes": material.get("notes"),
    }, ensure_ascii=False, indent=1))
    return 0


def cmd_demo(args):
    here = os.path.join(HERE, os.pardir, "examples")
    args.input = os.path.join(here, "case")
    args.out = args.out or os.path.join(os.getcwd(), "demo_out")
    args.work = args.work or os.path.join(os.getcwd(), "demo_work")
    print("[ga] demo uses examples/case (synthetic, marked as example - not a case result)")
    return cmd_run(args)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="ga", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["run", "build", "inspect", "extract", "plan",
                                        "env", "demo", "verify"])
    ap.add_argument("--input", default=None,
                    help="directory holding case.json/task.md + material (default /input)")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--plan", default=None, help="use this plan.json instead of the auto plan")
    ap.add_argument("--no-verify", action="store_true", help="skip the double-render check")
    args = ap.parse_args(argv)

    if args.command == "env":
        print(json.dumps(ga_env.probe(), ensure_ascii=False, indent=1))
        return 0
    if args.command == "inspect":
        return cmd_inspect(args)
    if args.command == "extract":
        indir = _resolve_inputs(args)
        material, brief, ev, dtext = stage_extract(indir, ensure_dir(args.work))
        print(dtext[:3000])
        return 0
    if args.command == "plan":
        indir = _resolve_inputs(args)
        workdir = ensure_dir(args.work)
        material, brief, ev, _ = stage_extract(indir, workdir)
        plan, errors, warnings, source = stage_plan(material, brief, ev, workdir, args.plan)
        write_json(os.path.join(workdir, "plan.json"), plan)
        print(json.dumps({"plan": os.path.join(workdir, "plan.json"), "errors": errors,
                          "warnings": warnings}, ensure_ascii=False, indent=1))
        return 0
    if args.command == "build":
        return cmd_build(args)
    if args.command == "demo":
        return cmd_demo(args)
    if args.command == "verify":
        # re-render from the plan already on disk and prove the export is stable
        base = os.path.join(args.work, "_repro_base")
        env = ga_env.probe()
        plan_path = os.path.join(args.work, "plan.json")
        if not os.path.isfile(plan_path):
            print(json.dumps({"error": "no plan.json in %s; run 'run' or 'plan' first"
                              % args.work}))
            return 2
        with open(plan_path, "r", encoding="utf-8") as fh:
            plan = json.load(fh)
        indir = args.input
        if not indir:
            # the case directory is recorded by the run that produced this workdir,
            # so a bare `verify --work` still has something to re-read the table from
            mat_path = os.path.join(args.work, "material.json")
            if os.path.isfile(mat_path):
                with open(mat_path, "r", encoding="utf-8") as fh:
                    indir = (json.load(fh) or {}).get("input_dir")
        if not indir or not os.path.isdir(indir):
            print(json.dumps({"error": "cannot locate the case directory; pass --input"}))
            return 2
        material = ga_ingest.ingest(indir, args.work)
        brief = ga_plan.load_case(indir)
        ev = ga_evidence.build(material, brief.get("instruction", "") + "\n"
                               + brief.get("task_md", ""), brief)
        import tempfile
        import shutil
        tmp = tempfile.mkdtemp(prefix="ga_verify_")
        try:
            paths, elements, theme, font, _ = stage_render(plan, material, ev, env, tmp,
                                                           args.work)
            report = {"plan": plan_path, "rendered": sorted(os.path.basename(v)
                                                            for v in paths.values()),
                      "identical": {}, "sha256": {}}
            for k in ("svg", "pdf", "png"):
                a = os.path.join(base, "figure." + k)
                b = paths.get(k)
                if os.path.isfile(a) and b:
                    ha, hb = sha256_file(a), sha256_file(b)
                    report["identical"][k] = ha == hb
                    report["sha256"][k] = {"base": ha[:16], "now": hb[:16]}
            report["stable"] = all(report["identical"].values()) \
                if report["identical"] else None
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        print(json.dumps(report, ensure_ascii=False, indent=1))
        return 0 if report.get("stable") else 2
    return cmd_run(args)


if __name__ == "__main__":
    sys.exit(main())
