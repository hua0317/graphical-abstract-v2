# -*- coding: utf-8 -*-
"""Environment probe: which renderers, PDF tools and fonts actually exist.

The skill never assumes a package is present. Everything it needs is discovered
once, recorded in work/env.json, and reused; anything missing is reported in the
result instead of crashing a case.
"""
from __future__ import print_function

import os
import sys

from ga_util import which, run

# Ordered preference for CJK text. Families that ship both a regular and a bold
# face come first: a graphical abstract uses bold for titles, and a family with a
# single weight renders every heading in that weight (a variable font read as
# Thin looks washed out in print).
CJK_CANDIDATES = [
    "Source Han Sans SC", "Source Han Sans CN", "Noto Sans CJK SC",
    "Microsoft YaHei", "DengXian", "PingFang SC", "Heiti SC",
    "Noto Sans SC", "Noto Sans CJK JP", "WenQuanYi Zen Hei",
    "WenQuanYi Micro Hei", "SimHei", "Droid Sans Fallback",
    "AR PL UMing CN", "Noto Serif CJK SC", "SimSun",
]
LATIN_CANDIDATES = ["DejaVu Sans", "Arial", "Helvetica", "Liberation Sans", "Nimbus Sans"]


def _mpl_state():
    try:
        import matplotlib
        matplotlib.use("Agg")
        from matplotlib import font_manager
        return matplotlib, font_manager
    except Exception:
        return None, None


def _has_glyph(font_path, chars):
    try:
        from matplotlib.ft2font import FT2Font
        face = FT2Font(font_path)
        for ch in chars:
            if face.get_char_index(ord(ch)) == 0:
                return False
        return True
    except Exception:
        return False


def _pick_face(face_list, target):
    """Closest available face to the requested weight, normal upright preferred."""
    import math
    best, best_d = None, 1e9
    for w, style, path in face_list:
        if style != "normal":
            continue
        d = abs(float(w) - target)
        if d < best_d:
            best, best_d = path, d
    return best


def find_fonts():
    """Return the concrete font choice and the evidence for it."""
    mpl, fm = _mpl_state()
    info = {"matplotlib": None, "latin_family": None, "latin_path": None,
            "cjk_family": None, "cjk_path": None, "families_seen": 0,
            "cjk_checked": []}
    if mpl is None:
        return info
    info["matplotlib"] = getattr(mpl, "__version__", "unknown")
    families = {}
    try:
        for f in fm.fontManager.ttflist:
            families.setdefault(f.name, f.fname)
    except Exception:
        pass
    info["families_seen"] = len(families)

    for fam in LATIN_CANDIDATES:
        if fam in families and os.path.exists(families[fam]):
            info["latin_family"] = fam
            info["latin_path"] = families[fam]
            break
    if not info["latin_family"]:
        try:
            path = fm.findfont(fm.FontProperties(family="sans-serif"), fallback_to_default=True)
            info["latin_family"] = "sans-serif"
            info["latin_path"] = path
        except Exception:
            pass

    faces = {}
    for f in fm.fontManager.ttflist:
        faces.setdefault(f.name, []).append((getattr(f, "weight", 400),
                                             getattr(f, "style", "normal"), f.fname))
    info["cjk_bold_path"] = None
    first_ok = None
    for fam in CJK_CANDIDATES:
        if fam not in faces:
            continue
        reg = _pick_face(faces[fam], 400)
        bold = _pick_face(faces[fam], 700)
        ok = _has_glyph(reg, u"\u571f") and _has_glyph(reg, u"\u7ec6\u80de")
        has_bold = bool(bold) and bold != reg and _has_glyph(bold, u"\u571f")
        info["cjk_checked"].append({"family": fam, "path": reg, "glyphs_ok": ok,
                                    "bold_path": bold if has_bold else None})
        if not ok:
            continue
        if first_ok is None:
            first_ok = (fam, reg, bold if has_bold else None)
        if has_bold:
            first_ok = (fam, reg, bold)
            break
    if first_ok is None and families:
        # nothing in the preference list; take any family that carries 土 and 细胞
        for fam, path in families.items():
            if _has_glyph(path, u"\u571f") and _has_glyph(path, u"\u7ec6\u80de"):
                first_ok = (fam, path, None)
                info["cjk_checked"].append({"family": fam, "path": path,
                                            "glyphs_ok": True, "bold_path": None,
                                            "note": "not in preference list"})
                break
    if first_ok:
        info["cjk_family"], info["cjk_path"], info["cjk_bold_path"] = first_ok
    return info


def probe():
    env = {"python": sys.version.split()[0], "platform": sys.platform,
           "tools": {}, "python_modules": {}, "fonts": find_fonts()}

    for name in ["pdftotext", "pdftoppm", "pdffonts", "pdfinfo", "pdftocairo",
                 "qpdf", "inkscape", "rsvg-convert", "convert", "gs",
                 "libreoffice", "soffice", "tesseract", "fc-list", "xelatex"]:
        path = which(name)
        env["tools"][name] = path or None

    for mod in ["numpy", "pandas", "matplotlib", "pymupdf", "fitz", "pypdf",
                "PyPDF2", "cairosvg", "PIL", "fontTools", "openpyxl", "scipy"]:
        try:
            m = __import__(mod)
            env["python_modules"][mod] = getattr(m, "__version__", "present")
        except Exception:
            env["python_modules"][mod] = None

    env["pdf_backends"] = []
    if env["python_modules"].get("pymupdf") or env["python_modules"].get("fitz"):
        env["pdf_backends"].append("pymupdf")
    if env["tools"].get("pdftotext"):
        env["pdf_backends"].append("pdftotext")
    if env["python_modules"].get("pypdf") or env["python_modules"].get("PyPDF2"):
        env["pdf_backends"].append("pypdf")
    env["pdf_backends"].append("stdlib")  # last resort, low fidelity

    env["render_backends"] = []
    if env["python_modules"].get("matplotlib"):
        env["render_backends"].append("matplotlib")
    if env["python_modules"].get("cairosvg"):
        env["render_backends"].append("cairosvg")
    if env["tools"].get("rsvg-convert"):
        env["render_backends"].append("rsvg-convert")
    if env["tools"].get("inkscape"):
        env["render_backends"].append("inkscape")

    env["can"] = {
        "vector_pdf": bool(env["python_modules"].get("matplotlib")),
        "editable_svg": bool(env["python_modules"].get("matplotlib")),
        "png_300dpi": bool(env["python_modules"].get("matplotlib")
                           or env["python_modules"].get("PIL")),
        "pdf_text_check": bool(env["tools"].get("pdftotext")
                               or env["python_modules"].get("pypdf")),
        "ocr": bool(env["tools"].get("tesseract")),
        "cjk_text": bool(env["fonts"].get("cjk_family")),
    }
    if not env["can"]["png_300dpi"] and env["render_backends"]:
        env["can"]["png_300dpi"] = True
    return env


def choose_font(env, language):
    """Pick family + report whether the requested language can be rendered."""
    fonts = env.get("fonts", {})
    note = {"language_requested": language, "language_rendered": language,
            "family": None, "substitutions": []}
    if language == "zh":
        if fonts.get("cjk_family"):
            note["family"] = fonts["cjk_family"]
            return note
        note["language_rendered"] = "en"
        note["substitutions"].append(
            "no CJK-capable font found on this machine; labels fall back to English "
            "so the export never contains tofu boxes")
    note["family"] = fonts.get("latin_family") or "DejaVu Sans"
    return note


if __name__ == "__main__":
    import json
    print(json.dumps(probe(), ensure_ascii=False, indent=1))
