# -*- coding: utf-8 -*-
"""Chart computation: numbers plotted in the figure are derived here, from the
case's own data file, with the row range and formula recorded for provenance.
"""
from __future__ import print_function

import math
import os

from ga_util import sha256_bytes


def _num(v):
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(",", "").replace("\u2009", "").strip())
    except (TypeError, ValueError):
        return None


def _agg(values, how):
    vals = [v for v in values if v is not None]
    if not vals:
        return None
    if how == "sum":
        return sum(vals)
    if how == "median":
        s = sorted(vals)
        k = len(s)
        return s[k // 2] if k % 2 else 0.5 * (s[k // 2 - 1] + s[k // 2])
    if how == "count":
        return float(len(vals))
    if how == "min":
        return min(vals)
    if how == "max":
        return max(vals)
    return sum(vals) / len(vals)


def _spread(values, how):
    vals = [v for v in values if v is not None]
    n = len(vals)
    if n < 2 or how in (None, "none", ""):
        return None
    mean = sum(vals) / n
    var = sum((v - mean) ** 2 for v in vals) / (n - 1)
    sd = math.sqrt(var)
    if how == "sd":
        return sd
    if how == "se":
        return sd / math.sqrt(n)
    if how in ("ci", "ci95"):
        return 1.96 * sd / math.sqrt(n)
    return None


def _find_table(material, name):
    for t in material.get("tables", []):
        if t["file"] == name or os.path.basename(t["file"]) == os.path.basename(str(name)):
            return t
    return None


def _col(table, name):
    for c in table["columns"]:
        if c["name"] == name:
            return c
    return None


def compute(spec, material):
    """Return a render-ready chart model plus a provenance record."""
    out = {"kind": spec.get("type", "bar"), "labels": [], "series": [], "errors": [],
           "unit": spec.get("unit") or "", "xlabel": spec.get("xlabel") or "",
           "ylabel": spec.get("ylabel") or "", "annotations": spec.get("annotations") or [],
           "n_label": spec.get("n_label") or "", "provenance": {}, "warnings": []}

    if spec.get("values"):
        labels, values, errs = [], [], []
        for v in spec["values"]:
            labels.append(str(v.get("label") or ""))
            values.append(_num(v.get("value")))
        out["labels"] = labels
        out["series"] = [{"name": spec.get("ylabel") or "value", "values": values}]
        out["provenance"] = {"mode": "reported_values",
                             "note": "values copied from source text, not recomputed",
                             "items": [{"label": v.get("label"), "value": v.get("value"),
                                        "evidence": v.get("evidence", [])}
                                       for v in spec["values"]]}
        return out

    data = spec.get("data") or {}
    table = _find_table(material, data.get("file"))
    if not table:
        out["warnings"].append("data file not found: %s" % data.get("file"))
        return out

    ycol = _col(table, data.get("y"))
    if not ycol:
        out["warnings"].append("y column not found: %s" % data.get("y"))
        return out
    xcol = _col(table, data.get("x")) if data.get("x") else None
    gcol = _col(table, data.get("group")) if data.get("group") else None
    ecol = _col(table, data.get("err")) if data.get("err") else None

    rows = table["rows"]
    agg = (data.get("agg") or "mean").lower()
    err_mode = (data.get("err_mode") or "se").lower()

    groups = {}
    order = []
    for r in rows:
        y = _num(r[ycol["index"]])
        if y is None:
            continue
        xv = str(r[xcol["index"]]) if xcol else "all"
        gv = str(r[gcol["index"]]) if gcol else ""
        key = (gv, xv)
        if key not in groups:
            groups[key] = {"y": [], "err": []}
            if xv not in order:
                order.append(xv)
        groups[key]["y"].append(y)
        if ecol:
            e = _num(r[ecol["index"]])
            if e is not None:
                groups[key]["err"].append(e)

    series_names = []
    for (gv, _) in groups:
        if gv not in series_names:
            series_names.append(gv)
    if not series_names:
        series_names = [""]

    out["labels"] = order
    for gv in series_names:
        vals, errs = [], []
        for xv in order:
            cell = groups.get((gv, xv))
            if not cell:
                vals.append(None)
                errs.append(None)
                continue
            vals.append(_agg(cell["y"], agg))
            if ecol and cell["err"]:
                errs.append(_agg(cell["err"], "mean"))
            else:
                errs.append(_spread(cell["y"], err_mode))
        out["series"].append({"name": gv, "values": vals})
        out["errors"].append(errs)

    n_rows = sum(len(c["y"]) for c in groups.values())
    out["provenance"] = {
        "mode": "computed",
        "file": table["file"],
        "file_sha256": table["sha256"][:16],
        "rows_used": n_rows,
        "rows_total": table["n_rows"],
        "x": data.get("x"), "y": data.get("y"), "group": data.get("group"),
        "agg": agg, "error": ("column:%s" % data.get("err")) if ecol else err_mode,
        "formula": "%s of '%s' per '%s'%s" % (
            agg, data.get("y"), data.get("x") or "(all rows)",
            (" grouped by '%s'" % data.get("group")) if gcol else ""),
        "extracted": [{"label": x, "series": [s["name"] for s in out["series"]],
                       "values": [s["values"][i] for s in out["series"]]}
                      for i, x in enumerate(order)][:12],
    }
    if not out["unit"]:
        for src in (data.get("y"), spec.get("ylabel")):
            out["unit"] = _unit(src)
            if out["unit"]:
                break
    return out


def _unit(name):
    import re
    m = re.search(r"[\(\[]([^\)\]]{1,14})[\)\]]", str(name or ""))
    return m.group(1).strip() if m else ""


def palette_assign(series_count, palette):
    """Stable colour assignment: series order in, palette order out."""
    cols = []
    for i in range(max(1, series_count)):
        cols.append(palette[i % len(palette)])
    return cols
