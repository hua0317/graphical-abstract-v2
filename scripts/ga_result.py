# -*- coding: utf-8 -*-
"""Assemble the structured result a reviewer reads first.

result.json is deliberately redundant: it states the outcome, lists the files with
their hashes, maps every figure element back to a source, and repeats the export
checks, so a reviewer can verify the figure without opening the skill.
"""
from __future__ import print_function

import os
import re

from ga_util import clip, sha256_file, write_json, write_text


def _layer_manifest(svg_path):
    """Recover the real layer/element ids written into the SVG."""
    if not (svg_path and os.path.isfile(svg_path)):
        return []
    txt = open(svg_path, "r", encoding="utf-8", errors="replace").read()
    ids = re.findall(r'<g id="([^"]+)"', txt)
    layers = []
    seen = set()
    for i in ids:
        base = re.sub(r"_\d+$", "", i)
        if base in seen:
            continue
        seen.add(base)
        layers.append({"layer": base, "first_element_id": i})
    return layers[:40]


def build(ctx):
    plan = ctx["plan"]
    ev = ctx["ev"]
    checks = ctx["checks"]
    paths = ctx["paths"]
    outdir = ctx["outdir"]
    elements = ctx["elements"]
    status = ctx["status"]
    material = ctx["material"]

    arts = []
    for key, role, fmt in (("svg", "editable_source", "svg"),
                           ("pdf", "vector_export", "pdf"),
                           ("png", "raster_export", "png"),
                           ("gray", "grayscale_preview", "png")):
        p = paths.get(key)
        if p and os.path.isfile(p):
            arts.append({"id": "art_" + key, "path": os.path.relpath(p, outdir).replace("\\", "/"),
                         "role": role, "format": fmt, "bytes": os.path.getsize(p),
                         "sha256": sha256_file(p)})

    chart_model = {}
    for p in plan["panels"]:
        if p.get("role") == "results":
            chart_model = p.get("_chart_model") or {}

    mapping = []
    for e in elements:
        if not e.get("text") and e.get("kind") not in ("chart_axes", "legend", "node"):
            continue
        item = {"element_id": e["id"], "kind": e["kind"], "panel": e.get("panel"),
                "evidence": e.get("evidence") or []}
        if e.get("text"):
            item["text"] = clip(e["text"], 160)
        refs = []
        for rid in item["evidence"]:
            it = ev.get("by_id", {}).get(rid)
            if it:
                refs.append({"id": rid, "file": it.get("file"), "locator": it.get("locator"),
                             "quote": clip(it.get("quote"), 220)})
        if refs:
            item["source"] = refs
        item["bbox_pt"] = e.get("bbox")
        mapping.append(item)

    gaps = []
    if not checks["summary"]["ready"]:
        gaps.append("checks failed: " + ", ".join(checks["failed"]))
    if checks["warned"]:
        gaps.append("warnings: " + ", ".join(checks["warned"]))
    for t in ctx.get("truncations", []):
        gaps.append("truncated text in %s: %s" % (t.get("panel"), t.get("reason")))

    result = {
        "schema": "graphical-abstract-result/1.2",
        "skill": {"name": "graphical-abstract", "version": ctx.get("skill_version", "1.0")},
        "case_id": plan.get("case_id"),
        "status": status,
        "status_reason": ctx.get("status_reason", ""),
        "summary": ctx.get("summary", ""),
        "figure": {
            "title": plan.get("meta", {}).get("title"),
            "subtitle": plan.get("meta", {}).get("subtitle"),
            "canvas": plan.get("canvas"),
            "reading_order": [{"panel": p.get("id"), "role": p.get("role"),
                               "header": p.get("header")} for p in plan["panels"]],
            "chart": {"type": chart_model.get("kind"),
                      "labels": chart_model.get("labels"),
                      "series": [s.get("name") for s in chart_model.get("series", [])],
                      "ylabel": chart_model.get("ylabel"),
                      "unit": chart_model.get("unit"),
                      "provenance": chart_model.get("provenance")},
            "language": plan.get("language"),
        },
        "artifacts": arts,
        "editable_source": {
            "path": next((a["path"] for a in arts if a["role"] == "editable_source"), None),
            "format": "svg",
            "text_is_live_text": any(c["check"] == "svg_text_live" and c["ok"] for c in checks["checks"]),
            "layers": _layer_manifest(paths.get("svg")),
            "layer_note": "every drawn object carries a stable id (panel_prefixed); "
                          "objects are grouped per panel role, so a user can select, "
                          "recolour, move or retype any element in Inkscape/Illustrator "
                          "without touching the rest of the figure",
        },
        "exports": [
            {"path": next((a["path"] for a in arts if a["role"] == "vector_export"), None),
             "format": "pdf", "vector": True,
             "page_size_pt": [plan["canvas"]["width_pt"], plan["canvas"]["height_pt"]]},
            {"path": next((a["path"] for a in arts if a["role"] == "raster_export"), None),
             "format": "png", "dpi": plan["canvas"]["dpi"],
             "pixels": [int(round(plan["canvas"]["width_pt"] * plan["canvas"]["dpi"] / 72.0)),
                        int(round(plan["canvas"]["height_pt"] * plan["canvas"]["dpi"] / 72.0))]},
        ],
        "sources": {
            "inputs": [{"file": f["rel"], "kind": f["kind"], "bytes": f["bytes"],
                        "sha256": f["sha256"]} for f in material.get("files", [])],
            "evidence_count": len(ev.get("items", [])),
            "evidence_file": "evidence.json",
            "digest_file": "digest.md",
        },
        "element_sources": mapping,
        "checks": {"summary": checks["summary"], "items": checks["checks"]},
        "uncertainty": {
            "ambiguities": ctx.get("ambiguities", []),
            "missing": ctx.get("missing", []),
            "assumptions": ctx.get("assumptions", []),
            "gaps": gaps,
            "human_review": ctx.get("human_review", []),
        },
        "change_log": ctx.get("change_log", []),
        "reproducibility": ctx.get("reproducibility", {}),
        "contract_compliance": ctx.get("contract", {}),
        "reviewer_guide": (
            "Open figure.svg (editable) next to figure.pdf/PNG. To verify any element, "
            "take its element_id from element_sources, read the evidence id, then look up "
            "that id in evidence.json, which gives the file, page and the verbatim quote. "
            "checks.items records what was measured on the exported files "
            "(pixel size, embedded fonts, PDF text round-trip, overflow, colour-blind and "
            "grayscale separation)."),
    }
    write_json(os.path.join(outdir, "result.json"), result)
    write_text(os.path.join(outdir, "result.md"), _markdown(result, plan))
    return result


def _markdown(r, plan):
    L = []
    L.append("# %s" % (r["figure"]["title"] or "Graphical abstract"))
    L.append("")
    L.append("- case: `%s`  status: **%s**" % (r["case_id"], r["status"]))
    L.append("- canvas: %s x %s pt @ %s dpi" % (
        r["figure"]["canvas"]["width_pt"], r["figure"]["canvas"]["height_pt"],
        r["figure"]["canvas"]["dpi"]))
    L.append("- reading order: " + " -> ".join(
        "%s (%s)" % (p["panel"], p["role"]) for p in r["figure"]["reading_order"]))
    L.append("")
    L.append("## Deliverables")
    for a in r["artifacts"]:
        L.append("- `%s` — %s (%d bytes, sha256 %s)" % (a["path"], a["role"], a["bytes"], a["sha256"][:12]))
    L.append("")
    L.append("## Checks")
    s = r["checks"]["summary"]
    L.append("passed %d / failed %d / warned %d — ready: %s" % (
        s["passed"], s["failed"], s["warned"], s["ready"]))
    L.append("")
    for c in r["checks"]["items"]:
        L.append("- [%s] %s: %s" % ("ok" if c["ok"] else "!", c["check"], c["detail"]))
    L.append("")
    if r["uncertainty"]["gaps"]:
        L.append("## Open points")
        for g in r["uncertainty"]["gaps"]:
            L.append("- %s" % g)
        L.append("")
    L.append("## Element sources (first 20)")
    L.append("")
    L.append("| element | panel | text | evidence |")
    L.append("|---|---|---|---|")
    for m in r["element_sources"][:20]:
        L.append("| `%s` | %s | %s | %s |" % (
            m["element_id"], m.get("panel") or "-",
            (m.get("text") or "")[:60].replace("|", "/"),
            ", ".join(m.get("evidence") or []) or "-"))
    return "\n".join(L) + "\n"
