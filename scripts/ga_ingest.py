# -*- coding: utf-8 -*-
"""Read the real input: inventory, PDF text, tables, figures, captions, sections.

Nothing here decides what the figure means. It only produces a faithful, hashed
record of what the case actually contains, so that later stages can quote it.
"""
from __future__ import print_function

import csv
import html
import io
import os
import re
import zipfile

from ga_util import (clean_pdf_text, ensure_dir, has_cjk, norm_ws, read_text,
                     run, sentences, sha256_file, which, write_json)

TEXT_EXT = {".txt", ".md", ".text", ".log", ".json", ".yaml", ".yml", ".tex", ".rtf"}
TABLE_EXT = {".csv", ".tsv", ".txt", ".xlsx", ".xls", ".json"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp", ".gif"}
VECTOR_EXT = {".svg", ".pdf", ".eps"}


# ------------------------------------------------------------------ inventory

def classify(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        return "pdf"
    if ext in (".csv", ".tsv"):
        return "table"
    if ext in (".xlsx", ".xls"):
        return "spreadsheet"
    if ext in IMAGE_EXT:
        return "image"
    if ext == ".svg":
        return "svg"
    if ext == ".eps":
        return "vector"
    if ext in TEXT_EXT:
        return "text"
    if ext in (".docx", ".pptx", ".xlsx"):
        return "office"
    return "other"


def office_text(path):
    """Text of a .docx / .pptx without a third-party parser.

    Both are zip containers of XML; a manuscript draft is read paragraph by
    paragraph in document order, a deck slide by slide. Returns "" when the file
    is not a readable OOXML package (an old .doc, a corrupt zip).
    """
    ext = os.path.splitext(path)[1].lower()
    try:
        with zipfile.ZipFile(path) as z:
            if ext == ".docx":
                part = "word/document.xml"
                if part not in z.namelist():
                    return ""
                xml = z.read(part).decode("utf-8", "ignore")
                blocks = re.split(r"</w:p>", xml)
                paras = []
                for b in blocks:
                    txt = "".join(re.findall(r"<w:t[^>]*>(.*?)</w:t>", b, re.S))
                    txt = html.unescape(txt)
                    if txt.strip():
                        paras.append(txt.strip())
                return "\n\n".join(paras)
            if ext == ".pptx":
                names = sorted(n for n in z.namelist()
                               if re.match(r"ppt/slides/slide\d+\.xml$", n))
                out = []
                for n in names:
                    xml = z.read(n).decode("utf-8", "ignore")
                    for b in re.split(r"</a:p>", xml):
                        txt = "".join(re.findall(r"<a:t[^>]*>(.*?)</a:t>", b, re.S))
                        txt = html.unescape(txt)
                        if txt.strip():
                            out.append(txt.strip())
                return "\n\n".join(out)
    except Exception:
        return ""
    return ""


def inventory(indir):
    files = []
    for root, dirs, names in os.walk(indir):
        dirs[:] = [d for d in sorted(dirs) if not d.startswith(".")]
        for name in sorted(names):
            if name.startswith("."):
                continue
            path = os.path.join(root, name)
            if not os.path.isfile(path):
                continue
            if os.path.basename(path).lower() in ("case.json", "task.md"):
                kind = "case_meta"
            else:
                kind = classify(path)
            files.append({
                "path": path,
                "rel": os.path.relpath(path, indir).replace("\\", "/"),
                "kind": kind,
                "bytes": os.path.getsize(path),
                "sha256": sha256_file(path),
            })
    return files


# ------------------------------------------------------------------ PDF text

def _pdf_pymupdf(path):
    try:
        import pymupdf
    except Exception:
        try:
            import fitz as pymupdf
        except Exception:
            return None
    doc = pymupdf.open(path)
    pages = []
    for i, page in enumerate(doc):
        pages.append({"n": i + 1, "text": clean_pdf_text(page.get_text("text") or "")})
    meta = {}
    try:
        meta = {k: v for k, v in (doc.metadata or {}).items() if v}
    except Exception:
        pass
    info = {"pages": pages, "meta": meta, "backend": "pymupdf",
            "quality": "high", "page_count": len(pages)}
    doc.close()
    return info


def _pdf_pdftotext(path):
    if not which("pdftotext"):
        return None
    rc, out, err = run(["pdftotext", "-enc", "UTF-8", "-nopgbrk", path, "-"], timeout=180)
    if rc != 0 or not out.strip():
        rc, out, err = run(["pdftotext", path, "-"], timeout=180)
    if rc != 0 or not out.strip():
        return None
    # pdftotext without -nopgbrk separates pages with \f
    rc2, out2, _ = run(["pdftotext", "-enc", "UTF-8", path, "-"], timeout=180)
    raw = out2 if (rc2 == 0 and "\f" in out2) else out
    chunks = raw.split("\f")
    pages = []
    for i, chunk in enumerate(chunks):
        if i == len(chunks) - 1 and not chunk.strip():
            continue
        pages.append({"n": i + 1, "text": clean_pdf_text(chunk)})
    return {"pages": pages, "meta": {}, "backend": "pdftotext",
            "quality": "high", "page_count": len(pages)}


def _pdf_pypdf(path):
    mod = None
    try:
        import pypdf as mod
    except Exception:
        try:
            import PyPDF2 as mod
        except Exception:
            return None
    try:
        reader = mod.PdfReader(path)
    except Exception:
        return None
    pages = []
    for i, page in enumerate(reader.pages):
        try:
            txt = page.extract_text() or ""
        except Exception:
            txt = ""
        pages.append({"n": i + 1, "text": clean_pdf_text(txt)})
    meta = {}
    try:
        meta = {k: str(v) for k, v in (reader.metadata or {}).items()}
    except Exception:
        pass
    return {"pages": pages, "meta": meta, "backend": "pypdf",
            "quality": "medium", "page_count": len(pages)}


_STDLIB_OBJ = re.compile(rb"(\d+)\s+0\s+obj(.*?)endobj", re.S)
_STREAM = re.compile(rb"stream\r?\n(.*?)endstream", re.S)


def _pdf_stdlib(path):
    """Last-resort text pull from uncompressed/flate content streams.

    Handles the common Tj/TJ/'/" operators. Font encoding is not decoded, so the
    output is reported as low quality and never used when a real backend exists.
    """
    import zlib
    raw = open(path, "rb").read()
    texts = []
    for m in _STREAM.finditer(raw):
        blob = m.group(1)
        try:
            blob = zlib.decompress(blob)
        except Exception:
            pass
        if b"Tj" not in blob and b"TJ" not in blob:
            continue
        chunk = []
        for tm in re.finditer(rb"\((?:\\.|[^\\()])*\)|TJ|Tj|'|\"|T\*|ET", blob):
            tok = tm.group(0)
            if tok.startswith(b"(") :
                s = tok[1:-1]
                s = re.sub(rb"\\([()\\])", rb"\1", s)
                s = s.replace(b"\\n", b" ").replace(b"\\r", b" ")
                try:
                    chunk.append(s.decode("latin-1"))
                except Exception:
                    pass
            elif tok in (b"T*", b"ET", b"'"):
                chunk.append("\n")
        txt = "".join(chunk)
        if txt.strip():
            texts.append(txt)
    full = clean_pdf_text("\n".join(texts))
    return {"pages": [{"n": 1, "text": full}], "meta": {}, "backend": "stdlib",
            "quality": "low", "page_count": 1}


def pdf_text(path, prefer=None):
    order = [prefer] if prefer else []
    order += ["pymupdf", "pdftotext", "pypdf", "stdlib"]
    impl = {"pymupdf": _pdf_pymupdf, "pdftotext": _pdf_pdftotext,
            "pypdf": _pdf_pypdf, "stdlib": _pdf_stdlib}
    tried = []
    best = None
    for name in order:
        if not name:
            continue
        try:
            info = impl[name](path)
        except Exception as exc:  # noqa: BLE001
            info = None
            tried.append({"backend": name, "error": "%s: %s" % (type(exc).__name__, exc)})
        if info and info.get("pages"):
            total = sum(len(p["text"]) for p in info["pages"])
            if total > 40:
                info["tried"] = tried
                return info
            # keep the attempt that at least opened the file: a scanned PDF still
            # has pages, and the caller must be able to say so instead of "0 pages"
            if best is None or total > best[0]:
                best = (total, info)
        tried.append({"backend": name, "error": "no usable text"})
    if best is not None:
        info = best[1]
        info["quality"] = "none" if best[0] == 0 else "low"
        info["tried"] = tried
        info["page_count"] = info.get("page_count") or len(info["pages"])
        return info
    return {"pages": [], "meta": {}, "backend": None, "quality": "none",
            "page_count": 0, "tried": tried}


def pdf_scanned(info):
    pages = info.get("pages") or []
    if not pages:
        return True
    thin = sum(1 for p in pages if len(p["text"].strip()) < 60)
    return thin >= max(1, int(0.6 * len(pages)))


# ------------------------------------------------------------------ tables

def _sniff_delim(sample):
    best, best_n = ",", -1
    for d in [",", "\t", ";", "|"]:
        n = sample.count(d)
        if n > best_n:
            best, best_n = d, n
    return best


def _coerce(v):
    v = (v or "").strip()
    if v == "":
        return None
    t = v.replace(",", "").replace("\u2009", "").replace("%", "")
    try:
        return float(t)
    except ValueError:
        return v


def read_table(path, max_rows=20000):
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xls"):
        return _read_xlsx(path, max_rows)
    raw = ""
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            raw = open(path, "r", encoding=enc, newline="").read()
            break
        except UnicodeDecodeError:
            continue
        except OSError:
            return None
    if not raw.strip():
        return None
    delim = "\t" if ext == ".tsv" else _sniff_delim(raw[:4000])
    rows = list(csv.reader(io.StringIO(raw), delimiter=delim))
    rows = [r for r in rows if any((c or "").strip() for c in r)]
    if len(rows) < 2:
        return None
    header = [norm_ws(c) or ("col%d" % i) for i, c in enumerate(rows[0])]
    body = rows[1:max_rows + 1]
    width = len(header)
    body = [(r + [""] * width)[:width] for r in body]
    return _tabulate(path, header, body)


def _read_xlsx(path, max_rows):
    try:
        import openpyxl
    except Exception:
        return None
    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        ws = wb[wb.sheetnames[0]]
        rows = []
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            if i > max_rows:
                break
            rows.append(["" if v is None else str(v) for v in row])
        wb.close()
    except Exception:
        return None
    if len(rows) < 2:
        return None
    header = [norm_ws(c) or ("col%d" % i) for i, c in enumerate(rows[0])]
    width = len(header)
    body = [(r + [""] * width)[:width] for r in rows[1:]]
    return _tabulate(path, header, body)


def _tabulate(path, header, body):
    values = [[_coerce(c) for c in r] for r in body]
    cols = []
    for j, name in enumerate(header):
        col = [r[j] for r in values]
        nums = [v for v in col if isinstance(v, float)]
        cats = [v for v in col if isinstance(v, str) and v]
        cols.append({
            "name": name,
            "index": j,
            "numeric": len(nums) >= max(3, int(0.5 * max(1, len([v for v in col if v is not None])))),
            "n_numeric": len(nums),
            "n_unique": len(set(str(v) for v in col if v not in (None, ""))),
            "categories": sorted(set(str(v) for v in cats))[:24],
            "min": min(nums) if nums else None,
            "max": max(nums) if nums else None,
        })
    return {"path": path, "sha256": sha256_file(path), "header": header,
            "rows": values, "n_rows": len(values), "n_cols": len(header),
            "columns": cols}


# ------------------------------------------------------------------ figures

def image_size(path):
    try:
        from PIL import Image
        with Image.open(path) as im:
            return {"width": im.size[0], "height": im.size[1], "mode": im.mode}
    except Exception:
        pass
    try:
        with open(path, "rb") as fh:
            head = fh.read(32)
        if head[:8] == b"\x89PNG\r\n\x1a\n":
            import struct
            w, h = struct.unpack(">II", head[16:24])
            return {"width": w, "height": h, "mode": "unknown"}
        if head[:2] == b"\xff\xd8":
            data = open(path, "rb").read()
            i = 2
            while i < len(data) - 9:
                if data[i] != 0xFF:
                    i += 1
                    continue
                marker = data[i + 1]
                if marker in (0xC0, 0xC1, 0xC2):
                    import struct
                    h, w = struct.unpack(">HH", data[i + 5:i + 9])
                    return {"width": w, "height": h, "mode": "unknown"}
                i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
    except Exception:
        pass
    return {}


def svg_stats(path):
    txt = read_text(path, 6 << 20)
    return {
        "text_elements": len(re.findall(r"<text\b", txt)),
        "groups": len(re.findall(r"<g\b", txt)),
        "images": len(re.findall(r"<image\b", txt)),
        "paths": len(re.findall(r"<path\b", txt)),
        "has_viewbox": "viewBox" in txt,
        "named_layers": len(re.findall(r'inkscape:groupmode="layer"', txt)),
    }


# ------------------------------------------------------------------ structure

CAP_RE = re.compile(
    r"^\s*(fig(?:ure)?\.?|table|scheme|chart|plate|\u56fe|\u8868)\s*"
    r"([0-9]{1,2}(?:[.\-][0-9]{1,2})?[A-Za-z]?)\s*[.:|\u2014\u2013-]?\s*",
    re.I)


def captions(pages, limit=40):
    """Find figure/table captions and the text block that follows the label."""
    found = []
    for p in pages:
        lines = p["text"].split("\n")
        for i, line in enumerate(lines):
            m = CAP_RE.match(line)
            if not m:
                continue
            label = "%s %s" % (m.group(1).rstrip(".").capitalize(), m.group(2))
            body = [line[m.end():].strip()]
            j = i + 1
            while j < len(lines) and j <= i + 8:
                nxt = lines[j].strip()
                if not nxt:
                    break
                if CAP_RE.match(nxt) or re.match(r"^\d+(\.\d+)*\s+[A-Z]", nxt):
                    break
                body.append(nxt)
                if sum(len(b) for b in body) > 700:
                    break
                j += 1
            text = norm_ws(" ".join(body))
            if len(text) < 25:
                continue
            found.append({
                "label": label,
                "kind": "table" if m.group(1).lower().startswith("tab") else "figure",
                "number": m.group(2),
                "page": p["n"],
                "text": text[:900],
            })
            if len(found) >= limit:
                return found
    return found


HEAD_RE = re.compile(
    r"^(?:\d+(?:\.\d+)*\.?\s*)?(?:[\u4e00-\u9fff]+\s*)?"
    r"(abstract|introduction|background|related work|"
    r"materials? and methods?|methods?|methodology|results?|results? and discussion|"
    r"discussion|conclusions?|concluding remarks|summary|acknowledg\w*|references|"
    r"keywords|highlights|significance|"
    r"\u6458\u8981|\u5f15\u8a00|\u524d\u8a00|\u5e8f\u8a00|\u6750\u6599\u4e0e\u65b9\u6cd5|"
    r"\u65b9\u6cd5|\u5b9e\u9a8c\u65b9\u6cd5|\u7ed3\u679c|\u8ba8\u8bba|\u7ed3\u8bba|"
    r"\u53c2\u8003\u6587\u732e|\u5173\u952e\u8bcd|\u81f4\u8c22|\u7814\u7a76\u80cc\u666f)"
    r"(?![a-z])",
    re.I)


def sections(pages):
    """Detect the coarse IMRaD skeleton with page anchors."""
    found = []
    for p in pages:
        for line in p["text"].split("\n"):
            s = line.strip()
            if not s or len(s) > 90:
                continue
            m = HEAD_RE.match(s)
            if not m:
                continue
            if re.search(r"[.!?]$", s):
                continue
            title = norm_ws(s)
            if any(x["title"].lower() == title.lower() for x in found):
                continue
            found.append({"title": title, "page": p["n"], "line": s})
    return found


def section_text(pages, title_regex, max_chars=6000, start_pages=8):
    """Text of one section: from its heading to the next heading, then stop.

    Stopping matters: a PDF may repeat a heading later (an appendix, a running
    head, a references list), and continuing would silently append foreign text.
    """
    out, grabbing, budget = [], False, max_chars
    started = False
    for p in pages:
        if p["n"] > start_pages and not started:
            continue
        for line in p["text"].split("\n"):
            s = line.strip()
            if not s:
                continue
            is_head = bool(HEAD_RE.match(s)) and len(s) < 90 and not re.search(r"[.!?]$", s)
            if is_head:
                if grabbing and not re.search(title_regex, s, re.I):
                    return norm_ws(" ".join(out))
                if re.search(title_regex, s, re.I):
                    grabbing, started = True, True
                    continue
            if grabbing:
                out.append(s)
                budget -= len(s)
                if budget <= 0:
                    return norm_ws(" ".join(out))
    return norm_ws(" ".join(out))


def abstract_text(pages):
    txt = section_text(pages, r"^(?:abstract|\u6458\u8981)", 4000)
    if len(txt) > 120:
        return txt
    # fall back to the first page's densest paragraph block
    if pages:
        blocks = [b for b in re.split(r"\n\s*\n", pages[0]["text"]) if len(b) > 200]
        if blocks:
            return norm_ws(max(blocks, key=len))[:2500]
    return ""


BOILER = re.compile(
    r"(postscript|accepted manuscript|preprint|authors? accepted|arxiv:|doi:|"
    r"department of|university|institute|college|@|received:|revised:|published:|"
    r"keywords?:|copyright|\u00a9|all rights reserved|elsevier|springer|wiley)", re.I)


# sentence end in either script; used to cut a paragraph into title-sized pieces
SENT_SPLIT = re.compile(u"(?<=[\u3002\uff1b\uff01\uff1f])|(?<=[.!?])\\s+(?=[A-Z\u4e00-\u9fff])")

SENTENCY = re.compile(u"[\u3002\uff1b]|\\.\\s+[A-Z]")

# first words that mark running prose rather than a heading
BODYISH = re.compile(u"^(\u6211\u4eec|\u672c\u7814\u7a76|\u672c\u6587|\u8be5\u7814\u7a76|\u8bd5\u9a8c|\u5b9e\u9a8c"
                     u"|\u6570\u636e|\u7ed3\u679c|\u8ba8\u8bba|\u65b9\u6cd5|"
                     r"We |Our |Here |This study|These results|The results|"
                     r"Results|Methods|Discussion|Conclusion)", re.I)


def _segments(line, cap=110):
    """A long paragraph is not a title: cut it into sentence-sized pieces."""
    if len(line) <= cap:
        return [line]
    segs = [s.strip() for s in SENT_SPLIT.split(line) if s and s.strip()]
    return segs or [line]


def title_of(pages, meta, fallback=""):
    for key in ("title", "Title", "/Title"):
        if meta.get(key) and len(str(meta[key])) > 12:
            t = norm_ws(str(meta[key]))
            if not BOILER.search(t):
                return t
    # a title is a run of 1-3 consecutive lines on an early page, not a letterhead
    best, best_score = "", -1e9
    for page in pages[:4]:
        raw = [l.strip() for l in page["text"].split("\n")]
        # split overly long lines first, keeping their index so the page order
        # still breaks ties the way a human reader would
        lines = []
        for ln in raw:
            for seg in _segments(ln):
                lines.append(seg)
        i = 0
        while i < len(lines):
            if not lines[i] or len(lines[i]) < 6:
                i += 1
                continue
            run = [lines[i]]
            j = i + 1
            # a wrapped title continues on the next line while that line stays
            # title-sized and does not start like a sentence
            while j < len(lines) and lines[j] and 20 <= len(lines[j]) <= 130 \
                    and len(run) < 3 and not BODYISH.match(lines[j]):
                run.append(lines[j])
                j += 1
            cand = norm_ws(" ".join(run))
            n_digits = len(re.findall(r"\d", cand))
            n_commas = cand.count(",") + cand.count(u"\uff0c")
            authorish = n_digits >= 2 or (n_commas >= 3 and n_digits >= 1) or \
                bool(re.search(r"(et al\.?|\*|\bet\b\s+al)", cand))
            sentency = bool(SENTENCY.search(cand))
            ok = (6 <= len(cand) <= 200
                  and not cand.endswith(".") and not BOILER.search(cand)
                  and not re.match(r"^\d", cand) and not authorish and not sentency
                  and not BODYISH.match(cand))
            if ok:
                # titles sit high on the page and read as one noun phrase, so the
                # score rewards position, brevity and absence of clause commas
                score = (110.0 - 30.0 * (page["n"] - 1) - 3.0 * i
                         - abs(len(cand) - 70) / 4.0)
                if n_commas == 0:
                    score += 8.0
                if len(cand) <= 45:
                    score += 6.0
                if score > best_score:
                    best, best_score = cand, score
            i = max(j, i + 1)
    if best:
        return best
    if pages:
        lines = [l.strip() for l in pages[0]["text"].split("\n") if l.strip()]
        cand = [l for l in lines[:12] if 6 <= len(l) <= 180]
        if cand:
            return norm_ws(cand[0])
    return fallback


def ingest(indir, workdir):
    ensure_dir(workdir)
    files = inventory(indir)

    material = {"input_dir": indir, "files": files, "pdfs": [], "tables": [],
                "figures": [], "texts": [], "notes": []}

    pdfs = [f for f in files if f["kind"] == "pdf"]
    for f in pdfs[:4]:
        info = pdf_text(f["path"])
        info["file"] = f["rel"]
        info["sha256"] = f["sha256"]
        info["scanned"] = pdf_scanned(info)
        info["chars"] = sum(len(p["text"]) for p in info["pages"])
        material["pdfs"].append(info)
        if info["scanned"]:
            material["notes"].append(
                "%s looks scanned (thin text layer): %s chars over %s pages"
                % (f["rel"], info["chars"], info.get("page_count")))

    for f in files:
        if f["kind"] == "table":
            t = read_table(f["path"])
            if t:
                t["file"] = f["rel"]
                material["tables"].append(t)
        elif f["kind"] == "spreadsheet":
            t = read_table(f["path"])
            if t:
                t["file"] = f["rel"]
                material["tables"].append(t)
            else:
                material["notes"].append("%s: spreadsheet could not be read "
                                         "(openpyxl missing or empty sheet)" % f["rel"])
        elif f["kind"] == "image":
            material["figures"].append({"file": f["rel"], "kind": "raster",
                                        "sha256": f["sha256"],
                                        "size": image_size(f["path"])})
        elif f["kind"] == "svg":
            material["figures"].append({"file": f["rel"], "kind": "svg",
                                        "sha256": f["sha256"],
                                        "stats": svg_stats(f["path"])})
        elif f["kind"] == "text" and f["bytes"] < (2 << 20):
            txt = read_text(f["path"])
            if len(txt.strip()) > 80:
                material["texts"].append({"file": f["rel"], "sha256": f["sha256"],
                                          "chars": len(txt), "text": txt[:60000]})
        elif f["kind"] == "office" and f["bytes"] < (20 << 20):
            txt = office_text(f["path"])
            if len(txt.strip()) > 80:
                material["texts"].append({"file": f["rel"], "sha256": f["sha256"],
                                          "chars": len(txt), "text": txt[:60000]})
            else:
                material["notes"].append(
                    "%s: no paragraph text could be read (legacy .doc or a "
                    "presentation with text in images)" % f["rel"])

    # structure of the primary paper: the PDF with the most usable text wins,
    # and a plain text/markdown brief is treated as a one-page document when no
    # PDF is supplied at all
    primary = None
    if material["pdfs"]:
        primary = max(material["pdfs"], key=lambda x: x.get("chars", 0))
    elif material["texts"]:
        best = max(material["texts"], key=lambda t: t["chars"])
        doc = {"file": best["file"], "sha256": best["sha256"], "backend": "text",
               "quality": "high", "page_count": 1, "chars": best["chars"],
               "scanned": False, "meta": {},
               "pages": [{"n": 1, "text": clean_pdf_text(best["text"])}]}
        material["pdfs"].append(doc)
        primary = doc
    if primary:
        material["primary_pdf"] = primary["file"]
        material["title"] = title_of(primary["pages"], primary.get("meta", {}),
                                     primary["file"])
        material["abstract"] = abstract_text(primary["pages"])
        material["captions"] = captions(primary["pages"])
        material["sections"] = sections(primary["pages"])

    if not material.get("title"):
        for t in material["texts"]:
            for line in t["text"].split("\n")[:8]:
                if 12 <= len(line.strip()) <= 160:
                    material["title"] = norm_ws(line)
                    break
            if material.get("title"):
                break

    write_json(os.path.join(workdir, "material.json"),
               _compact_material(material))
    # keep page text on disk so the reviewer can re-read exactly what we read
    pdir = ensure_dir(os.path.join(workdir, "pages"))
    for p in material["pdfs"]:
        for page in p["pages"]:
            name = "%s_p%03d.txt" % (os.path.splitext(os.path.basename(p["file"]))[0],
                                     page["n"])
            with io.open(os.path.join(pdir, name), "w", encoding="utf-8", newline="\n") as fh:
                fh.write(page["text"])
    return material


def _compact_material(m):
    out = {k: v for k, v in m.items() if k not in ("pdfs", "texts")}
    out["pdfs"] = []
    for p in m.get("pdfs", []):
        out["pdfs"].append({k: v for k, v in p.items() if k != "pages"})
    out["texts"] = [{k: v for k, v in t.items() if k != "text"} for t in m.get("texts", [])]
    out["tables"] = [{"file": t["file"], "header": t["header"], "n_rows": t["n_rows"],
                      "n_cols": t["n_cols"], "columns": t["columns"],
                      "sha256": t["sha256"]} for t in m.get("tables", [])]
    return out
