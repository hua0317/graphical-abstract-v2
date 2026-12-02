# -*- coding: utf-8 -*-
"""Shared helpers for the graphical-abstract skill.

Design rules enforced here:
  * no wall-clock timestamps inside generated artifacts (determinism);
  * every hash is over raw bytes, never over a re-serialised form;
  * all text handling is UTF-8 first and never raises on decode errors.
"""
from __future__ import print_function

import hashlib
import io
import json
import os
import re
import sys
import unicodedata

# ---------------------------------------------------------------- files

def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path, limit=None):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def ensure_dir(path):
    if path and not os.path.isdir(path):
        os.makedirs(path, exist_ok=True)
    return path


def read_text(path, max_bytes=8 << 20):
    try:
        with open(path, "rb") as fh:
            raw = fh.read(max_bytes)
    except OSError:
        return ""
    for enc in ("utf-8", "utf-8-sig", "gb18030", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def write_text(path, text):
    ensure_dir(os.path.dirname(path))
    with io.open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def write_json(path, obj, indent=1):
    ensure_dir(os.path.dirname(path))
    with io.open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=indent, sort_keys=True)
        fh.write("\n")


def read_json(path, default=None):
    try:
        with io.open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default if default is not None else {}


def rel(path, base):
    try:
        return os.path.relpath(path, base).replace("\\", "/")
    except ValueError:
        return path.replace("\\", "/")


# ---------------------------------------------------------------- text

_CJK = re.compile(u"[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")


def has_cjk(s):
    return bool(_CJK.search(s or ""))


def detect_language(*chunks):
    """Return 'zh' when CJK characters dominate the printable payload."""
    text = " ".join(c for c in chunks if c)
    if not text.strip():
        return "en"
    cjk = len(_CJK.findall(text))
    latin = len(re.findall(r"[A-Za-z]", text))
    return "zh" if cjk * 3 > latin else "en"


def norm_ws(s):
    s = re.sub(r"\s+", " ", (s or "")).strip()
    return s.replace("\u00ad", "").replace("\ufb01", "fi").replace("\ufb02", "fl")


def clean_pdf_text(s):
    """Repair the most common PDF text-layer damage without rewriting words."""
    s = (s or "").replace("\r\n", "\n").replace("\r", "\n")
    s = s.replace("\u00a0", " ").replace("\u2009", " ").replace("\u202f", " ")
    s = re.sub(u"[\u200b\u200c\u200d\ufeff]", "", s)
    # a line that is nothing but a page number is furniture, and joined text would
    # turn "non-\n26\nN-fixing" into "non- 26 N-fixing"
    s = re.sub(r"(?m)^[ \t]*\d{1,4}[ \t]*$\n", "", s)
    # de-hyphenate line breaks: "struc-\nture" -> "structure"
    s = re.sub(r"([A-Za-z])-\n([a-z])", r"\1\2", s)     # hyphenation: join the word
    s = re.sub(r"([A-Za-z])-\n([A-Z0-9])", r"\1-\2", s)   # keep the hyphen, drop the break
    s = re.sub(r"[ \t]+\n", "\n", s)
    return s


def sentences(text):
    """Sentence split that keeps Chinese full stops and abbreviations sane."""
    text = norm_ws(text)
    if not text:
        return []
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z(\[])|(?<=[\u3002\uff01\uff1f])\s*", text)
    out = []
    for p in parts:
        p = p.strip()
        if len(p) >= 2:
            out.append(p)
    return out


def clip(s, n):
    s = norm_ws(s)
    if len(s) <= n:
        return s
    cut = s[:n]
    if " " in cut[max(0, n - 20):]:
        cut = cut[: cut.rfind(" ")]
    return cut.rstrip(" ,;:.-") + "\u2026"


# closing punctuation that must not start a line
FULLWIDTH_CLOSE = u"\u3002\uff0c\u3001\uff1b\uff1a\uff01\uff1f\uff09\u3011\u300b\u300d\u300f"
HALF_CLOSE = u"%,.;:!?)]\u2019\u201d"
CLOSE_PUNCT = FULLWIDTH_CLOSE + HALF_CLOSE


def hang_slack(mark, measure, em=None):
    """Space a closing mark is allowed to hang into the margin, in points.

    A full-width CJK mark occupies exactly one em, so its width is taken from the
    caller's em instead of asking a Latin face for a glyph it does not have.
    """
    if any(ch in FULLWIDTH_CLOSE for ch in mark):
        return (em or 6.0) + 0.2
    return (measure(mark) if measure else 0.0) + 0.2


def _hang_punctuation(lines, width_pt, measure, em=None):
    """Pull a leading closing mark back onto the previous line.

    A stray "。" alone on a line is the most visible typesetting defect in CJK
    panels; hanging it one em into the margin is what a typesetter would do.
    """
    out = []
    for ln in lines:
        if out and ln and ln[0] in CLOSE_PUNCT:
            k = 1
            while k < len(ln) and ln[k] in CLOSE_PUNCT:
                k += 1
            merged = out[-1] + ln[:k]
            # one mark of slack: the mark may hang into the margin
            if measure(merged) <= width_pt + hang_slack(ln[:k], measure, em) + 0.4:
                out[-1] = merged
                ln = ln[k:]
                if not ln.strip():
                    continue
        out.append(ln)
    return out


def _avoid_widow(lines):
    """Never leave one or two characters alone on the last line.

    CJK breaks per character, so a paragraph can end with "\u8bba\u3002" on a line of
    its own. Pulling a character down from the line above is what a typesetter
    does; a three-character tail reads as a line, a two-character tail reads as
    a mistake.
    """
    if len(lines) < 2 or not lines[-1] or not has_cjk(lines[-1]):
        return lines
    while len(lines[-1]) < 3 and len(lines[-2]) >= 4:
        lines[-1] = lines[-2][-1] + lines[-1]
        lines[-2] = lines[-2][:-1].rstrip()
    return [l for l in lines if l.strip()]


def wrap(text, width_pt, measure, max_lines=None, ellipsis=u"\u2026", em=None):
    """Greedy wrap using a caller supplied width measurer.

    ``measure(s)`` returns the rendered width in points for a run of text.
    CJK runs are broken per character, Latin runs per word. ``em`` is the type
    size in points, used to price hanging punctuation without a font query.
    """
    text = norm_ws(text)
    if not text:
        return [], False
    tokens = []
    buf = ""
    for ch in text:
        if has_cjk(ch):
            if buf:
                tokens.append(buf)
                buf = ""
            tokens.append(ch)
        elif ch == " ":
            if buf:
                tokens.append(buf)
                buf = ""
            tokens.append(" ")
        else:
            buf += ch
    if buf:
        tokens.append(buf)

    lines, cur = [], ""
    for tok in tokens:
        cand = cur + tok
        if cur and measure(cand) > width_pt:
            lines.append(cur.rstrip())
            cur = "" if tok == " " else tok
        else:
            cur = cand
    if cur.strip():
        lines.append(cur.rstrip())
    lines = [l for l in lines if l.strip()]
    lines = _hang_punctuation(lines, width_pt, measure, em)
    lines = _avoid_widow(lines)
    if max_lines and len(lines) > max_lines:
        kept = lines[:max_lines]
        last = kept[-1]
        while last and measure(last + ellipsis) > width_pt:
            last = last[:-1]
        kept[-1] = last.rstrip() + ellipsis
        return kept, True
    return lines, False


NUM_RE = re.compile(
    r"(?<![\w.])"
    r"([-+\u2212]?\d{1,3}(?:[,\u2009]\d{3})*(?:\.\d+)?|[-+\u2212]?\.\d+)"
    r"\s*"
    r"(%|\u2030|ppm|ppb|mg|g|kg|t|ha|m2|m\u00b2|m3|m\u00b3|cm|mm|km|m|"
    r"\u00b5m|nm|\u00b0C|K|yr|years|days|d|h|min|s|nmol|mmol|\u00b5mol|mol|"
    r"Pa|kPa|MPa|GPa|J|kJ|MJ|W|kW|V|mV|mA|A|Hz|kHz|MHz|Da|kDa|bp|kb|Gb|"
    r"cells|cell|individuals|samples|sites|plots|studies|replicates|observations|"
    r"articles|papers|profiles|records|datasets|trees|species|patients|subjects|"
    r"measurements|surveys|transects|cores|profiles|fold)?",
    re.UNICODE,
)


def numeric_facts(text):
    """Yield (raw_match, value, unit) for numbers that carry a unit or a decimal."""
    out = []
    for m in NUM_RE.finditer(text or ""):
        raw, unit = m.group(1), (m.group(2) or "")
        try:
            val = float(raw.replace(",", "").replace("\u2009", "").replace("\u2212", "-"))
        except ValueError:
            continue
        if not unit and "." not in raw:
            # bare integers are usually years, counts or page numbers
            if abs(val) > 2100 or val < 0:
                continue
        out.append((raw.strip(), val, unit.strip()))
    return out


def slug(s, n=40):
    s = unicodedata.normalize("NFKD", s or "")
    s = re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-").lower()
    return (s[:n] or "item")


def short_hash(text, n=8):
    return sha256_bytes((text or "").encode("utf-8"))[:n]


# ---------------------------------------------------------------- misc

def which(name):
    from shutil import which as _w
    return _w(name)


def run(cmd, timeout=120, cwd=None):
    """Run a command, return (rc, stdout, stderr) with text decoded safely."""
    import subprocess
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=timeout, cwd=cwd)
        return (p.returncode,
                p.stdout.decode("utf-8", "replace"),
                p.stderr.decode("utf-8", "replace"))
    except Exception as exc:  # noqa: BLE001 - reported, never raised
        return 127, "", "%s: %s" % (type(exc).__name__, exc)


def pct(a, b):
    return 0.0 if not b else round(100.0 * a / b, 1)


def log(msg):
    sys.stderr.write("[ga] %s\n" % msg)
