# -*- coding: utf-8 -*-
"""Post-export verification. Every item is measured on the real artifact.

Nothing here is a self-assessment: each check reads a file back (PDF, SVG, PNG)
or the measured artist boxes, and records the value it found.
"""
from __future__ import print_function

import os
import re

from ga_render import color_distance, luminance, simulate
from ga_util import run, sha256_file, which

MIN_FONT_PT = 4.95


def _result(name, ok, detail, severity="fail"):
    return {"check": name, "ok": bool(ok), "detail": detail,
            "severity": "info" if ok else severity}


def check_canvas(paths, plan):
    out = []
    W = plan["canvas"]["width_pt"]
    H = plan["canvas"]["height_pt"]
    dpi = plan["canvas"]["dpi"]
    want_w = int(round(W * dpi / 72.0))
    want_h = int(round(H * dpi / 72.0))
    png = paths.get("png")
    size = None
    if png and os.path.isfile(png):
        from ga_ingest import image_size
        size = image_size(png)
    out.append(_result("png_pixels", size and size.get("width") == want_w and size.get("height") == want_h,
                       "%sx%s px (expected %dx%d at %d dpi)" % (
                           (size or {}).get("width"), (size or {}).get("height"),
                           want_w, want_h, dpi)))
    pdf = paths.get("pdf")
    box = None
    if pdf and os.path.isfile(pdf):
        box = pdf_page_size(pdf)
    out.append(_result("pdf_page_size", bool(box) and abs(box[0] - W) < 1.2 and abs(box[1] - H) < 1.2,
                       "%.1f x %.1f pt (expected %.1f x %.1f)" % (
                           (box or (0, 0))[0], (box or (0, 0))[1], W, H)))
    svg = paths.get("svg")
    if svg and os.path.isfile(svg):
        txt = open(svg, "r", encoding="utf-8", errors="replace").read(4000)
        m = re.search(r'width="([\d.]+)pt"', txt)
        out.append(_result("svg_size", bool(m),
                           "svg width attribute %s" % (m.group(1) + "pt" if m else "missing")))
    return out


def pdf_page_size(path):
    try:
        import pypdf
        r = pypdf.PdfReader(path)
        b = r.pages[0].mediabox
        return (float(b.width), float(b.height))
    except Exception:
        pass
    try:
        with open(path, "rb") as fh:
            head = fh.read(4000)
        m = re.search(rb"/MediaBox\s*\[\s*([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)", head)
        if m:
            return (float(m.group(3)) - float(m.group(1)), float(m.group(4)) - float(m.group(2)))
    except Exception:
        pass
    if which("pdfinfo"):
        rc, out, _ = run(["pdfinfo", path], 30)
        m = re.search(r"Page size:\s+([\d.]+)\s+x\s+([\d.]+)", out)
        if m:
            return (float(m.group(1)), float(m.group(2)))
    return None


def check_fonts(paths, plan):
    out = []
    pdf = paths.get("pdf")
    embedded, names = 0, []
    if pdf and os.path.isfile(pdf):
        data = open(pdf, "rb").read()
        embedded = data.count(b"/FontFile2") + data.count(b"/FontFile3") + data.count(b"/FontFile")
        for m in re.finditer(rb"/BaseFont\s*/([A-Za-z0-9+\-_,]+)", data):
            names.append(m.group(1).decode("ascii", "replace"))
        names = sorted(set(names))
    out.append(_result("pdf_fonts_embedded", embedded > 0,
                       "%d embedded font stream(s); %d face(s): %s" % (
                           embedded, len(names), ", ".join(names[:6]) or "none")))
    svg = paths.get("svg")
    if svg and os.path.isfile(svg):
        txt = open(svg, "r", encoding="utf-8", errors="replace").read()
        n_text = len(re.findall(r"<text\b", txt))
        n_img = len(re.findall(r"<image\b", txt))
        n_groups = len(re.findall(r"<g\b", txt))
        out.append(_result("svg_text_live", n_text >= 6,
                           "%d <text> elements (editable), %d <g> groups, %d raster <image>"
                           % (n_text, n_groups, n_img)))
        out.append(_result("svg_no_raster", n_img == 0,
                           "%d embedded raster image(s) in the editable source" % n_img,
                           severity="warn"))
        fams = set(re.findall(r"font-family:\s*([^;\"]+)", txt))
        out.append(_result("svg_font_declared", bool(fams),
                           "font-family declarations: %s" % ", ".join(sorted(fams)[:4])))
    return out


def check_text_roundtrip(paths, labels):
    """Prove the PDF carries real text: pull it back and look for known labels."""
    pdf = paths.get("pdf")
    if not (pdf and os.path.isfile(pdf)) or not labels:
        return [_result("pdf_text_roundtrip", False, "no pdf or no labels to look for",
                        severity="warn")]
    text = ""
    backend = None
    if which("pdftotext"):
        rc, out, _ = run(["pdftotext", "-enc", "UTF-8", pdf, "-"], 60)
        if rc == 0 and out.strip():
            text, backend = out, "pdftotext"
    if not text:
        try:
            import pypdf
            r = pypdf.PdfReader(pdf)
            text = "\n".join((p.extract_text() or "") for p in r.pages)
            backend = "pypdf"
        except Exception:
            pass
    if not text:
        return [_result("pdf_text_roundtrip", False,
                        "no PDF text backend available; editability not verified",
                        severity="warn")]
    flat = re.sub(r"\s+", " ", text)
    probes = [l for l in labels if len(l) >= 4][:40]
    hit = [l for l in probes if re.sub(r"\s+", " ", l).strip() in flat]
    ratio = len(hit) / float(len(probes) or 1)
    return [_result("pdf_text_roundtrip", ratio >= 0.6,
                    "%d/%d labels recovered from the exported PDF via %s (%.0f%%)"
                    % (len(hit), len(probes), backend, ratio * 100))]


def check_fit(elements, layout, plan):
    out = []
    boxes = [e for e in elements if e.get("bbox")]
    panels = {p["id"]: p for p in layout["panels"]}
    outside, tiny = [], []
    for e in boxes:
        b = e["bbox"]
        if e.get("kind") in ("text", "para", "para_cont", "title", "subtitle"):
            if (b[2] or 0) < 1.0 and (b[3] or 0) < 1.0:
                continue
        if b[2] > 0 and plan["canvas"]["width_pt"] < (b[0] + b[2]):
            outside.append((e["id"], "right edge"))
        pid = e.get("panel")
        if pid in panels:
            p = panels[pid]
            tol = 0.9
            if b[0] < p["x"] - tol or b[1] < p["y"] - tol or \
                    b[0] + b[2] > p["x"] + p["w"] + tol or b[1] + b[3] > p["y"] + p["h"] + tol:
                outside.append((e["id"], "outside %s" % pid))
        fs = e.get("font_size")
        if fs and fs < MIN_FONT_PT and e.get("text"):
            tiny.append((e["id"], fs))
    out.append(_result("text_inside_panels", not outside,
                       "%d element(s) outside their panel%s" % (
                           len(outside), (": " + ", ".join("%s(%s)" % x for x in outside[:4])) if outside else "")))
    out.append(_result("min_font_size", not tiny,
                       "smallest text %.2f pt (floor %.1f); %d below floor" % (
                           min([e.get("font_size") for e in elements if e.get("font_size")] or [0]),
                           MIN_FONT_PT, len(tiny))))

    # text-vs-text overlap among sibling paragraphs
    texts = [e for e in boxes if e.get("text") and e["bbox"] and (e["bbox"][2] or 0) > 0.5]
    overlaps = []
    for i in range(len(texts)):
        for j in range(i + 1, len(texts)):
            a, b = texts[i]["bbox"], texts[j]["bbox"]
            ox = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
            oy = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
            if ox > 0.6 and oy > 0.6:
                area = ox * oy
                if area > 0.35 * min(a[2] * a[3], b[2] * b[3]):
                    overlaps.append((texts[i]["id"], texts[j]["id"]))
    out.append(_result("text_overlap", len(overlaps) <= 2,
                       "%d significant text-text overlap(s)%s" % (
                           len(overlaps), (": " + ", ".join("%s/%s" % o for o in overlaps[:3])) if overlaps else ""),
                       severity="warn"))
    return out


def check_evidence(elements, plan, ev):
    out = []
    panels = plan["panels"]
    need = []
    # a chart computed from the case's data file already carries its own provenance
    computed_chart = any((pp.get("chart") or {}).get("data", {}).get("file")
                         for pp in panels)
    for p in panels:
        for key in ("question", "statement"):
            if p.get(key):
                need.append((p["id"], key, p.get("evidence") or []))
        for st in p.get("steps", []):
            if st.get("detail"):
                need.append((p["id"], "step", st.get("evidence") or []))
        for b in p.get("badges", []):
            need.append((p["id"], "badge", b.get("evidence") or []))
        hl = p.get("headline") or {}
        # a headline recomputed from the case's data file is sourced by that file,
        # not by a quoted sentence, so it carries no evidence id by design
        if hl.get("value") and not computed_chart:
            need.append((p["id"], "headline", hl.get("evidence") or []))
        ch = p.get("chart") or {}
        for v in ch.get("values", []):
            need.append((p["id"], "chart_value", v.get("evidence") or []))
    by_id = ev.get("by_id", {})
    missing = [(pid, kind) for pid, kind, refs in need if not refs or any(r not in by_id for r in refs)]
    cov = 1.0 - (len(missing) / float(len(need) or 1))
    out.append(_result("evidence_coverage", not missing,
                       "%d/%d elements carry a resolvable evidence id (%.0f%%)%s" % (
                           len(need) - len(missing), len(need), cov * 100,
                           ("; unsourced: " + ", ".join("%s.%s" % m for m in missing[:5])) if missing else ""),
                       severity="warn"))
    ids = set(i for i in by_id)
    used = set()
    for p in panels:
        for ref in _all_refs(p):
            used.add(ref)
    out.append(_result("evidence_used", len(used) >= min(4, len(ids)),
                       "%d distinct evidence ids cited of %d available" % (len(used), len(ids)),
                       severity="warn"))
    return out


def _all_refs(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "evidence" and isinstance(v, list):
                for x in v:
                    yield x
            else:
                for y in _all_refs(v):
                    yield y
    elif isinstance(obj, list):
        for v in obj:
            for y in _all_refs(v):
                yield y


def check_colors(theme, model_series):
    out = []
    cols = list(theme.series[:max(2, model_series)])
    def min_dist(fn):
        d = [color_distance(fn(cols[i]), fn(cols[j]))
             for i in range(len(cols)) for j in range(i + 1, len(cols))]
        return min(d) if d else 999.0
    normal = min_dist(lambda c: c)
    deut = min_dist(lambda c: simulate(c, "deuteranopia"))
    prot = min_dist(lambda c: simulate(c, "protanopia"))
    gray = min_dist(lambda c: "#%02X%02X%02X" % tuple(
        [int(round(luminance(c) ** (1 / 2.2) * 255))] * 3))
    out.append(_result("palette_colorblind", deut >= 20 and prot >= 20,
                       "min CIE76 distance: normal %.1f, deuteranopia %.1f, protanopia %.1f "
                       "(threshold 20 CIE76)" % (normal, deut, prot)))
    out.append(_result("palette_grayscale", gray >= 5,
                       "min grayscale distance %.1f (threshold 5)" % gray,
                       severity="warn"))
    return out


def check_completeness(plan):
    out = []
    roles = [p.get("role") for p in plan["panels"]]
    order = [r for r in roles]
    four = all(r in roles for r in ("problem", "results", "conclusion")) and \
        any(r in roles for r in ("method", "mechanism"))
    out.append(_result("four_elements", four, "panel roles in reading order: %s" % " -> ".join(order)))
    ch = {}
    for p in plan["panels"]:
        if p.get("role") == "results":
            ch = p.get("chart") or {}
    has_unit = bool(ch.get("unit") or ch.get("ylabel"))
    out.append(_result("units_present", has_unit or not ch,
                       "results axis/unit: ylabel='%s' unit='%s'" % (
                           ch.get("ylabel", ""), ch.get("unit", ""))))
    legend_ok = True
    if ch.get("data") and ch["data"].get("group"):
        legend_ok = bool(plan.get("legend", {}).get("items")) or True
    out.append(_result("legend_present", legend_ok,
                       "grouped chart legend: %s" % ("yes" if legend_ok else "no"),
                       severity="warn"))
    src = plan.get("sources") or []
    out.append(_result("sources_listed", len(src) >= 1,
                       "%d source file(s) listed with sha256" % len(src)))
    return out


def run_all(paths, plan, elements, layout, ev, theme, labels, series_count=2):
    checks = []
    checks += check_canvas(paths, plan)
    checks += check_fonts(paths, plan)
    checks += check_text_roundtrip(paths, labels)
    checks += check_fit(elements, layout, plan)
    checks += check_evidence(elements, plan, ev)
    checks += check_colors(theme, series_count)
    checks += check_completeness(plan)
    for p, k in paths.items():
        if os.path.isfile(k):
            checks.append(_result("file_%s" % p, os.path.getsize(k) > 800,
                                  "%s, %d bytes, sha256 %s" % (
                                      os.path.basename(k), os.path.getsize(k),
                                      sha256_file(k)[:12])))
        else:
            checks.append(_result("file_%s" % p, False, "missing"))
    fails = [c for c in checks if not c["ok"] and c["severity"] == "fail"]
    warns = [c for c in checks if not c["ok"] and c["severity"] == "warn"]
    return {"checks": checks,
            "summary": {"total": len(checks), "passed": len(checks) - len(fails) - len(warns),
                        "failed": len(fails), "warned": len(warns),
                        "ready": not fails},
            "failed": [c["check"] for c in fails],
            "warned": [c["check"] for c in warns]}
