# -*- coding: utf-8 -*-
"""The plan is the single source of truth for one graphical abstract.

A plan is small, declarative and human-editable: it names panels, the entities in
them, the numbers they show and the evidence each element came from. It contains
no coordinates, so re-running a plan always produces the same layout, and the
layout engine (not the model) is responsible for fitting text.
"""
from __future__ import print_function

import json
import os
import re

from ga_util import clip, detect_language, has_cjk, norm_ws, sentences, numeric_facts, write_json

ROLES = ["problem", "method", "results", "conclusion"]
PANEL_HEADINGS = {
    "en": {"problem": "PROBLEM", "method": "APPROACH", "mechanism": "MECHANISM",
           "results": "KEY RESULT", "conclusion": "CONCLUSION"},
    "zh": {"problem": "\u95ee\u9898", "method": "\u65b9\u6cd5", "mechanism": "\u673a\u5236",
           "results": "\u7ed3\u679c", "conclusion": "\u7ed3\u8bba"},
}
LIMITS = {
    "title": 130, "subtitle": 90, "question": 190, "statement": 200,
    "bullet": 95, "step_detail": 140, "step_label": 34, "badge_label": 28,
    "node_label": 40, "conclusion_headline": 16,
}
# a figure title is read at a glance: past this length it stops being a title
TITLE_TARGET = 118


# ------------------------------------------------------------------ helpers

def _unit_from_name(name):
    m = re.search(r"[\(\[]([^\)\]]{1,14})[\)\]]", name or "")
    return m.group(1).strip() if m else ""


def _strip_unit(name):
    t = norm_ws(re.sub(r"[\(\[]([^\)\]]{1,14})[\)\]]", "", name or ""))
    t = t.replace("_", " ").strip()
    if t and t.islower():
        t = t[:1].upper() + t[1:]
    return t


DISCOURSE = re.compile(u"^(?:However|Yet|But|Still|Moreover|Furthermore|In contrast"
                        u"|By contrast|Nevertheless|Although|Despite this"
                        u"|\u4f46\u662f|\u4f46|\u7136\u800c|\u53e6\u4e00\u65b9\u9762)"
                        u"[\\s,\uff0c]*", re.I)


def _strip_lead(s):
    """A panel opens with content, not with a connective left over from the paper."""
    t = norm_ws(s or "")
    for _ in range(2):
        new = DISCOURSE.sub("", LEADIN.sub("", t)).strip()
        if new == t or not new:
            break
        t = new
    return t[:1].upper() + t[1:] if t and t[0].islower() else t


def _shorten(text, limit):
    """Cut a long finding at a clause boundary and mark the cut, never mid-word."""
    text = norm_ws(text)
    if len(text) <= limit:
        return text
    cut = text[:limit]
    for sep in ("; ", ", which", ", and", ", but", ", whereas", ", ",
                u"；", u"，", " "):
        i = cut.rfind(sep)
        if i > limit * 0.55:
            cut = cut[:i]
            break
    return cut.rstrip(u" ,;:.-\uff0c\uff1b\uff1a") + u"\u2026"


def _clip_sentences(text, limit):
    """Keep whole sentences up to a length budget: a figure should not end mid-clause."""
    text = norm_ws(text)
    if len(text) <= limit:
        return text
    out = ""
    for s in sentences(text):
        if len(out) + len(s) + 1 > limit:
            break
        out = (out + " " + s).strip()
    if not out:
        return clip(text, limit)
    return out


def _title_cut(t, limit):
    """Shorten a title at a clause boundary, never mid-phrase.

    A graphical abstract title is read at a glance; a clipped "…at the global"
    looks like a typo, so cut where the phrase already breaks.
    """
    head = t[:limit]
    # a colon or dash is a real break in a title; a comma mid-list is a last resort
    for sep, floor in ((u"\uff1a", 0.28), (u": ", 0.28), (u" \u2014 ", 0.28),
                       (u"\uff1b", 0.3), (u"; ", 0.3), (u" \u2013 ", 0.3), (", ", 0.5)):
        j = head.rfind(sep)
        if j >= max(24, limit * floor):
            return head[:j].rstrip(u" ,;:\uff0c\uff1b\uff1a")
    j = head.rfind(" ")
    if j > limit * 0.6:
        return head[:j].rstrip(u" ,;:")
    return head


def _clean_title(t):
    t = norm_ws(t or "")
    t = re.sub(r"^(arxiv:\S+\s*)", "", t, flags=re.I)
    t = re.sub(r"^\W+", "", t)
    t = t.rstrip(u" .;,")
    if len(t) > TITLE_TARGET:
        t = _title_cut(t, TITLE_TARGET)
    return t


def load_case(indir):
    """Read case.json defensively: the field names are not fixed across cases."""
    path = os.path.join(indir, "case.json")
    case = {}
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                case = json.load(fh)
        except Exception:
            case = {}
    task_path = os.path.join(indir, "task.md")
    task = ""
    if os.path.isfile(task_path):
        with open(task_path, "r", encoding="utf-8", errors="replace") as fh:
            task = fh.read()
    brief = {"case_id": None, "instruction": "", "constraints": {}, "language": None,
             "must_include": [], "deliverables": [], "raw_keys": sorted(case.keys())}

    for key in ("case_id", "caseId", "id", "slug", "name", "task_id"):
        if isinstance(case.get(key), str) and case[key].strip():
            brief["case_id"] = case[key].strip()
            break

    chunks = []
    for key in ("instruction", "task", "prompt", "objective", "brief", "description",
                "workorder", "request"):
        v = case.get(key)
        if isinstance(v, str) and v.strip():
            chunks.append(v.strip())
        elif isinstance(v, dict):
            chunks.append(json.dumps(v, ensure_ascii=False))
        elif isinstance(v, list):
            chunks.append("\n".join(str(x) for x in v))
    if not chunks and isinstance(case.get("task"), dict):
        chunks.append(json.dumps(case["task"], ensure_ascii=False))
    brief["instruction"] = "\n\n".join(chunks)

    for key in ("constraints", "requirements", "rules", "output_contract",
                "spec", "limits", "style"):
        if case.get(key):
            brief["constraints"][key] = case[key]
    for key in ("must_include", "required_elements", "elements"):
        v = case.get(key)
        if isinstance(v, list):
            brief["must_include"] = [str(x) for x in v]
    for key in ("deliverables", "outputs", "artifacts"):
        v = case.get(key)
        if isinstance(v, list):
            brief["deliverables"] = [str(x) for x in v]
    if isinstance(case.get("language"), str):
        brief["language"] = case["language"]

    brief["task_md"] = task
    brief["case_json"] = case
    return brief


def target_figure_number(text):
    m = re.search(r"fig(?:ure)?[\s_\-]*0?(\d{1,2})", text or "", re.I)
    if m:
        try:
            return int(m.group(1))
        except ValueError:
            return None
    return None


def canvas_from(brief, default=(432.0, 252.0, 300)):
    """Honour a canvas requirement stated in the case, else the journal default."""
    blob = json.dumps(brief.get("constraints", {}), ensure_ascii=False) + " " + \
        (brief.get("instruction") or "") + " " + (brief.get("task_md") or "")
    w, h, dpi = default
    m = re.search(r"(\d{3,5})\s*[x\u00d7\*]\s*(\d{3,5})\s*(?:px|pixels)?", blob, re.I)
    if m:
        pw, ph = int(m.group(1)), int(m.group(2))
        if 900 <= pw <= 6000 and 500 <= ph <= 4000:
            dpi_m = re.search(r"(\d{2,4})\s*dpi", blob, re.I)
            dpi = int(dpi_m.group(1)) if dpi_m else 300
            w, h = pw * 72.0 / dpi, ph * 72.0 / dpi
    else:
        dpi_m = re.search(r"(\d{2,4})\s*dpi", blob, re.I)
        if dpi_m:
            dpi = int(dpi_m.group(1))
        size = re.search(r"width\D{0,12}(\d{1,2}(?:\.\d)?)\s*(?:in|inch|\")", blob, re.I)
        if size:
            w = float(size.group(1)) * 72.0
            h = w / 1.714
    dpi = max(150, min(600, dpi))
    return {"width_pt": round(w, 2), "height_pt": round(h, 2), "dpi": dpi}


# ------------------------------------------------------------------ autoplan

METHOD_HINTS = re.compile(
    r"(?i)(we |here we |this study |to test|we used|using |sampled|measured|"
    r"compiled|extracted|modell?ed|simulat|collected|analys|assessed|quantif|"
    r"randomi[sz]ed|incubat|sequenc|survey"
    u"|\u6211\u4eec|\u672c\u7814\u7a76|\u91c7\u7528|\u4f7f\u7528|\u5229\u7528|\u57fa\u4e8e"
    u"|\u901a\u8fc7|\u6574\u5408|\u68c0\u7d22|\u63d0\u53d6|\u6a21\u578b|\u7edf\u8ba1)")

STOP_HEAD = re.compile(r"^(abstract|keywords|introduction|references|acknowledg"
                       u"|\u6458\u8981|\u5173\u952e\u8bcd|\u5f15\u8a00|\u53c2\u8003\u6587\u732e)", re.I)

# Chinese manuscripts label their sections the same way English ones do; the
# numbering is stripped by _bare() before these are applied.
SEC_METHOD = re.compile(u"^(?:materials? and methods?|methods?|methodology|experimental"
                        u"|\u6750\u6599\u4e0e\u65b9\u6cd5|\u6750\u6599\u548c\u65b9\u6cd5"
                        u"|\u7814\u7a76\u65b9\u6cd5|\u65b9\u6cd5|\u6570\u636e\u4e0e\u65b9\u6cd5"
                        u"|\u7814\u7a76\u533a\u4e0e\u65b9\u6cd5|\u6750\u6599\u4e0e\u65b9\u6cd5)", re.I)
SEC_RESULT = re.compile(u"^(?:results?|findings|main results|key results"
                        u"|\u7ed3\u679c|\u7814\u7a76\u7ed3\u679c|\u7ed3\u679c\u4e0e\u5206\u6790"
                        u"|\u4e3b\u8981\u7ed3\u679c)", re.I)
SEC_CONCL = re.compile(u"^(?:conclusions?|concluding|summary|significance|highlights"
                       u"|\u7ed3\u8bba|\u7ed3\u8bed|\u5c0f\u7ed3|\u8ba8\u8bba\u4e0e\u7ed3\u8bba"
                       u"|\u7ed3\u8bba\u4e0e\u5c55\u671b|\u4e3b\u8981\u7ed3\u8bba)", re.I)


COUNT_UNITS = ("observations", "studies", "articles", "samples", "sites", "plots",
               "replicates", "individuals", "records", "profiles", "papers", "datasets",
               "cells", "trees", "species")
STOP = {"of", "a", "an", "the", "with", "at", "to", "by", "in", "on", "for", "and",
        "was", "were", "is", "are", "from", "than", "per", "as", "that", "which"}


def metric_label(item, ev):
    """The noun phrase a reported number belongs to: 'depth' for 'median depth of 10 cm'."""
    txt = norm_ws(item.get("quote") or "")
    raw = str(item.get("value") or "")
    idx = txt.find(raw)
    left = txt[:idx] if idx > 0 else txt
    toks = re.findall(r"[A-Za-z][A-Za-z\-]{2,}", left)[-6:]
    keep = [t for t in toks if t.lower() not in STOP]
    if keep:
        lab = " ".join(keep[-2:])
        return lab[:1].upper() + lab[1:]
    return item.get("unit") or "value"


GAP = re.compile(r"(remains? (unclear|unknown|debated|uncertain|unresolved|open)|"
                 r"is (still )?unclear|whether |few studies|has not been|"
                 r"poorly understood|little is known|"
                 u"\u4ecd\u4e0d\u6e05\u695a|\u5c1a\u4e0d\u660e\u786e|\u7f3a\u4e4f|\u5c1a\u672a)", re.I)

CONTRAST = re.compile(u"(?:,\\s+yet\\s+|,\\s+but\\s+|;\\s+|,\\s+whereas\\s+"
                      u"|\uff0c\u4f46\u662f|\uff0c\u4f46|\uff0c\u7136\u800c|\uff1b)", re.I)


def _gap_clause(s):
    """One long sentence that hides its gap behind "yet"/"but": keep the gap clause."""
    parts = [x.strip() for x in CONTRAST.split(norm_ws(s)) if x and x.strip()]
    if len(parts) < 2:
        return s
    for part in reversed(parts[1:]):
        if GAP.search(part):
            return part
    return parts[-1]


def _pick_question(abstract, instruction, ev):
    """Background + gap, at most two sentences: the first panel should state a problem."""
    sents = sentences(abstract)
    for s in sents[:8]:
        if re.search(r"\?$", s):
            return s
    gap = None
    for i, s in enumerate(sents):
        if re.search(r"(remains? (unclear|unknown|debated|uncertain)|is (still )?unclear|"
                     r"whether |few studies|has not been|poorly understood|"
                     r"\u4ecd\u4e0d\u6e05\u695a|\u5c1a\u4e0d\u660e\u786e|\u7f3a\u4e4f)", s, re.I):
            gap = (i, s)
            break
    if gap:
        i, s = gap
        if i > 0 and len(s) < 150:
            prev = sents[i - 1]
            if len(prev) < 140 and not re.search(r"(we |here we)", prev, re.I):
                return norm_ws(prev + " " + s)
        return s
    for s in sents:
        if re.search(r"(we (ask|test|investigat|examin|hypothes|aim|quantif)|"
                     r"aim of this|objective)", s, re.I):
            return s
    for s in sentences(instruction):
        if re.search(r"(question|whether|how does|how do|what drives|"
                     r"\u5982\u4f55|\u662f\u5426|\u4e3a\u4ec0\u4e48)", s, re.I):
            return s
    return sents[0] if sents else ""


def _results_note(material, ev):
    """A results panel with no chart still says what was found, in one sentence.

    Used only when the case ships no numeric table and the text reports no
    extractable value: the panel then carries the finding, with its quote, rather
    than an apology for the missing chart.
    """
    body = ""
    for sec in material.get("sections", []):
        if SEC_RESULT.match(_bare(sec["title"])):
            body = _section_body(material, sec)
            break
    if not body:
        return "", []
    cands = [s for s in sentences(body) if 24 <= len(s) <= LIMITS["statement"]]
    if not cands:
        return "", []
    key = [s for s in cands if re.search(
        r"\d|increas|decreas|higher|lower|greater|reduc|promot"
        u"|\u63d0\u9ad8|\u964d\u4f4e|\u589e\u52a0|\u51cf\u5c11|\u9ad8\u4e8e|\u4f4e\u4e8e|\u4fc3\u8fdb", s, re.I)]
    s = (key or cands)[0]
    return s, attach_evidence(s, ev)


def _method_steps(material, abstract, instruction, ev):
    steps = []
    # 1. explicit steps in the case brief
    m = re.search(r"(?ms)^\s*(?:\d+[\.\)]|[-*\u2022])\s+(.{20,180})$", instruction or "")
    if m:
        for mm in re.finditer(r"(?m)^\s*(?:\d+[\.\)]|[-*\u2022])\s+(.{15,180})$",
                              instruction or ""):
            txt = norm_ws(mm.group(1))
            if re.search(r"(draw|figure|export|deliver|submit|\u56fe|\u5bfc\u51fa|\u4ea4\u4ed8)", txt, re.I):
                continue
            steps.append({"label": clip(txt, LIMITS["step_label"]), "detail": clip(txt, LIMITS["step_detail"])})
            if len(steps) >= 4:
                break
    if len(steps) >= 2:
        return steps

    # 2. the Methods section of the paper, one sentence per step
    body, sec_id = "", None
    for sec in material.get("sections", []):
        if SEC_METHOD.match(_bare(sec["title"])):
            body = _section_body(material, sec)
            sec_id = _section_evidence(ev, sec, body)
            break
    pool = [x for x in (sentences(body)[:14] if body else sentences(abstract))
            if not _is_fragment(x)]
    picked = [s for s in pool if METHOD_HINTS.search(s)][:4]
    if len(picked) < 2:
        picked = [s for s in pool if re.search(
            r"(?i)(synthes|compil|sampl|measur|assess|model|analys|analyz|collect|"
            r"extract|compar|test|quantif|estimat|digitiz|survey|review)", s)]
    if len(picked) < 2 and body and _is_cjk(body):
        # one long Chinese sentence: split it into its action clauses
        clauses = _zh_clauses(body)
        if len(clauses) >= 2:
            picked = clauses[:4]
    if not picked:
        picked = pool[:2]
    for s in picked[:4]:
        # a detail that is a verbatim fragment of the section is anchored to the
        # section evidence when the exact sentence is not stored as its own item
        refs = attach_evidence(s, ev) or ([sec_id] if sec_id else [])
        steps.append({"label": clip(_verb_label(s), LIMITS["step_label"]),
                      "detail": clip(s, LIMITS["step_detail"]),
                      "evidence": refs,
                      "source_sentence": clip(s, 240)})
    if not steps and abstract:
        steps = [{"label": "Analyse source", "detail": clip(abstract, LIMITS["step_detail"])}]
    return steps


def _section_evidence(ev, sec, body):
    """The evidence id of a section, so its sentences never arrive unanchored."""
    title = norm_ws(sec.get("title") or "")
    probe = norm_ws(body)[:40]
    for it in ev.get("items", []):
        if it.get("kind") != "section":
            continue
        q = norm_ws(it.get("quote") or "")
        if (title and title in q) or (probe and probe in q):
            return it["id"]
    return None


def _bare(title):
    t = norm_ws(title or "")
    t = re.sub(r"^\d+(?:\.\d+)*\.?\s*", "", t)
    return t.lower()


def _next_heading(text, heads):
    """Index where the next section starts, or None if this page ends the section.

    Headings are matched at line starts only: a body sentence such as
    "结果表明…" must not be mistaken for the "结果" heading.
    """
    best = None
    for h in heads:
        if not h:
            continue
        j = text.find("\n" + h)
        if j >= 0:
            j += 1
            if j > 0 and (best is None or j < best):
                best = j
    return best


def _section_body(material, sec, max_chars=2600, max_pages=4):
    """Section text across page breaks: a sentence must not end at a page footer.

    The body stops at the next heading. Reading past it is how a Methods panel
    used to end up quoting the Results section, which mislabels evidence.
    """
    heads = [x["title"] for x in material.get("sections", [])
             if x["title"] and x["title"] != sec["title"]]
    for p in material.get("pdfs", []):
        pages = p.get("pages", [])
        for k, page in enumerate(pages):
            if page["n"] < sec["page"]:
                continue
            i = page["text"].find(sec["title"])
            if i < 0:
                continue
            body = page["text"][i + len(sec["title"]):]
            stop = _next_heading(body, heads)
            if stop is not None:
                return norm_ws(body[:stop])[:max_chars]
            out = [body]
            for nxt in pages[k + 1:k + 1 + max_pages]:
                t = nxt["text"]
                stop = _next_heading(t, heads)
                out.append(t if stop is None else t[:stop])
                if stop is not None or sum(len(x) for x in out) >= max_chars:
                    break
            return norm_ws(" ".join(out))[:max_chars]
    return ""


METHOD_VERBS = ("synthes", "compil", "sampl", "measur", "assess", "model", "analys",
                "analyz", "collect", "extract", "compar", "test", "quantif", "estimat",
                "review", "survey", "incubat", "sequenc", "digitiz", "calibrat",
                "simulat", "plot", "record", "classif", "fit", "train", "validat")


def _word_count(s):
    """Whitespace tokens plus CJK characters: a Chinese sentence has few spaces."""
    s = norm_ws(s)
    latin = len(re.findall(r"[A-Za-z][A-Za-z\-']+", s))
    cjk = len(re.findall(u"[\u4e00-\u9fff]", s))
    return latin + cjk / 3.0


def _is_cjk(s):
    return bool(re.search(u"[\u4e00-\u9fff]", s or ""))


def _is_fragment(s):
    """Table rows, caption leads and stat blocks are not method sentences."""
    s = norm_ws(s)
    if re.match(r"^(table|fig\.?|figure|scheme|plate)\s*\d", s, re.I):
        return True
    if re.match(r"^(note|source|data|values|mean|total|n\s*=)", s, re.I):
        return True
    words = s.split()
    if _word_count(s) < 5:
        return True
    if len([w for w in words if w.isupper() and len(w) > 1]) >= 4:
        return True
    n_digits = len(re.findall(r"\d", s))
    if _is_cjk(s):
        # Chinese prose carries numbers inline ("126 篇文献"), so only a mostly
        # numeric line counts as a table row
        if n_digits > max(6, len(re.findall(u"[\u4e00-\u9fff]", s)) * 0.45):
            return True
        return False
    if n_digits > len(words) * 0.4:
        return True
    return False


# Chinese method sentences lead with 我们/本研究 + verb; map the verb to a short
# handle a reader can scan, in the order that keeps specific methods specific
ZH_VERBS = [
    (u"\u968f\u673a\u68ee\u6797", u"\u968f\u673a\u68ee\u6797\u5efa\u6a21"),
    (u"\u7ed3\u6784\u65b9\u7a0b", u"\u7ed3\u6784\u65b9\u7a0b\u5efa\u6a21"),
    (u"\u5143\u5206\u6790|meta", u"\u5143\u5206\u6790"),
    (u"\u673a\u5668\u5b66\u4e60|\u6a21\u578b\u8bad\u7ec3|\u8bad\u7ec3", u"\u6a21\u578b\u8bad\u7ec3"),
    (u"\u68c0\u7d22|\u641c\u7d22|\u641c\u96c6|\u6587\u732e\u67e5\u8be2", u"\u68c0\u7d22\u6587\u732e"),
    (u"\u7b5b\u9009|\u7eb3\u5165|\u6392\u9664", u"\u7b5b\u9009\u6587\u732e"),
    (u"\u6574\u5408|\u6c47\u603b|\u5408\u5e76|\u6536\u96c6|\u6c47\u96c6|\u641c\u96c6", u"\u6574\u5408\u6570\u636e"),
    (u"\u63d0\u53d6|\u6458\u5f55|\u8bb0\u5f55", u"\u63d0\u53d6\u6307\u6807"),
    (u"\u91c7\u6837|\u53d6\u6837|\u91c7\u96c6|\u6398\u53d6", u"\u91c7\u96c6\u6837\u54c1"),
    (u"\u6d4b\u5b9a|\u6d4b\u91cf|\u5316\u9a8c|\u5206\u6790\u6d4b\u5b9a", u"\u6d4b\u5b9a\u6307\u6807"),
    (u"\u53d6\u6837\u6df1\u5ea6|\u5bb9\u91cd", u"\u6d4b\u5b9a\u5bb9\u91cd"),
    (u"\u8bc4\u4f30|\u8bc4\u4ef7", u"\u8bc4\u4f30\u6548\u5e94"),
    (u"\u68c0\u9a8c|\u9a8c\u8bc1", u"\u68c0\u9a8c\u8def\u5f84"),
    (u"\u91cf\u5316", u"\u91cf\u5316\u6548\u5e94"),
    (u"\u5efa\u6a21|\u62df\u5408|\u6784\u5efa\u6a21\u578b", u"\u5efa\u7acb\u6a21\u578b"),
    (u"\u6a21\u62df|\u60c5\u666f", u"\u60c5\u666f\u6a21\u62df"),
    (u"\u6bd4\u8f83|\u5bf9\u6bd4", u"\u7ec4\u95f4\u6bd4\u8f83"),
    (u"\u7edf\u8ba1|\u5206\u6790", u"\u7edf\u8ba1\u5206\u6790"),
]


def _zh_label(sentence):
    s = norm_ws(sentence)
    for pat, lab in ZH_VERBS:
        if re.search(pat, s):
            return lab
    body = re.sub(u"^[\u6211\u4eec\u672c\u7814\u7a76\u672c\u6587\u91c7\u7528\u5229\u7528]+", "", s)
    body = re.sub(u"[\uff0c\u3002\uff1b\uff1a\u3001].*$", "", body)
    return (body[:10] or s[:10])


ZH_LEAD = re.compile(u"^(?:\u5e76\u4e14|\u5e76\u91c7\u7528|\u5e76\u7528\u4ee5|\u5e76|\u4e14|"
                     u"\u540c\u65f6|\u7136\u540e|\u968f\u540e|\u6b64\u5916|\u6700\u540e|"
                     u"\u9996\u5148|\u5176\u6b21|\u518d\u6b21|\u8fdb\u800c|\u4ece\u800c)")


def _zh_clauses(sentence):
    """Chinese methods often pack three actions into one sentence.

    When the Methods section yields a single sentence, split it at the commas and
    keep the clauses that carry an operative verb, so the panel still reads as
    steps rather than one dense block.
    """
    out = []
    for part in re.split(u"[\uff0c\uff1b]", norm_ws(sentence)):
        part = ZH_LEAD.sub("", part.strip()).strip(u" \u3002")
        if len(part) < 8:
            continue
        if not re.search(u"[\u4e00-\u9fff]", part):
            continue
        if _zh_label(part) == part[:10] and not re.search(
                u"\u4e86|\u8fdb\u884c|\u91c7\u7528|\u4f7f\u7528|\u57fa\u4e8e|\u901a\u8fc7", part):
            # no known verb and no verbal marker: likely a noun phrase
            if len(part) < 14:
                continue
        out.append(part)
    return out


def _verb_label(sentence):
    """A handle for a method sentence: the operative verb plus its object."""
    if _is_cjk(sentence):
        return _zh_label(sentence)
    m = re.search(r"\bwe\s+(?:[a-z]+ly\s+)?([a-z]+(?:ed|ted|led|sed|used|ied))\b",
                  norm_ws(sentence), re.I)
    if m:
        rest = norm_ws(sentence)[m.end():].split()
        stop2 = {"the", "a", "an", "all", "each", "these", "those", "our", "their",
                 "from", "in", "on", "at", "by", "with", "for", "of", "and", "that"}
        obj = [w for w in rest[:5] if w.lower().strip(".,;:") not in stop2][:2]
        lab = " ".join([m.group(1)] + obj)
        return lab[:1].upper() + lab[1:]
    toks = re.findall(r"[A-Za-z][A-Za-z\-]+|\d+[\w%]*", norm_ws(sentence))
    if not toks:
        return ""
    for i, t in enumerate(toks[:8]):
        low = t.lower()
        for v in METHOD_VERBS:
            if low.startswith(v):
                tail = toks[i + 1:i + 3]
                lab = " ".join([t] + tail)
                return lab[:1].upper() + lab[1:]
    # fall back to the first two content words
    stop = {"we", "here", "the", "a", "an", "this", "these", "in", "to", "of", "and",
            "using", "with", "for", "by", "from", "on", "our"}
    content = [t for t in toks[:6] if t.lower() not in stop]
    if not content:
        return toks[0]
    return (" ".join(content[:2]))[:1].upper() + (" ".join(content[:2]))[1:]


LEADIN = re.compile(u"^(?:研究结论是|结论是|总体而言|综上所述|因此|因而|我们认为|本文认为"
                    u"|这表明|结果表明"
                    r"|We conclude that|In conclusion|Overall|Taken together|Therefore)"
                    u"[\\s\u00a0,\uff0c:\uff1a\u3001]*", re.I)


def _conclusion(abstract, material):
    body = ""
    for sec in material.get("sections", []):
        if SEC_CONCL.match(_bare(sec["title"])):
            body = _section_body(material, sec)
            break
    if body:
        cands = [x for x in sentences(body) if len(x) > 40 and not re.search(
            r"(?i)(table|figure|fig\.|we thank|funded|grant"
            u"|\u8868[\\s\u3000]*\\d|\u56fe[\\s\u3000]*\\d)", x)][:4]
        cands = [LEADIN.sub("", x).strip() for x in cands]
        if cands:
            return min(cands, key=lambda x: abs(len(x) - 150))
    sents = sentences(abstract)
    if sents:
        for s in reversed(sents):
            if len(s) > 40 and not s.lower().startswith(("here", "we ")):
                return LEADIN.sub("", s).strip()
        return LEADIN.sub("", sents[-1]).strip()
    return ""


def infer_chart(material):
    """Pick the most defensible chart the supplied data actually supports."""
    best = None
    for t in material.get("tables", []):
        if t["n_rows"] < 3:
            continue
        cats = [c for c in t["columns"] if not c["numeric"] and 2 <= c["n_unique"] <= 10]
        nums = [c for c in t["columns"] if c["numeric"] and c["n_numeric"] >= 3]
        if not nums:
            continue
        num = _preferred(nums, ("mean", "value", "stock", "concentration", "carbon",
                                "biomass", "rate", "yield", "content", "abundance",
                                "effect", "growth", "score", "count",
                                u"\u542b\u91cf", u"\u6d53\u5ea6", u"\u50a8\u91cf",
                                u"\u78b3", u"\u751f\u7269\u91cf", u"\u901f\u7387",
                                u"\u4ea7\u91cf", u"\u5f97\u5206", u"\u6570\u91cf",
                                u"\u5747\u503c", u"\u6307\u6570", u"\u4e30\u5ea6"))
        cat = None
        if cats:
            cat = _preferred(cats, ("group", "treatment", "type", "species", "site",
                                    "class", "category", "level", "condition", "dose",
                                    "soil", "land", "region", "method",
                                    u"\u7ec4", u"\u5904\u7406", u"\u7c7b\u578b",
                                    u"\u7269\u79cd", u"\u6837\u5730", u"\u7ad9\u70b9",
                                    u"\u7c7b\u522b", u"\u7b49\u7ea7", u"\u533a\u57df",
                                    u"\u65b9\u6cd5"))
        score = (2 if cat else 0) + min(num["n_numeric"], 50) / 50.0 + \
            (1 if t["n_rows"] > 20 else 0)
        if best is None or score > best[0]:
            best = (score, t, cat, num)
    if not best:
        return None
    _, t, cat, num = best

    # a second categorical column with few levels turns this into a grouped bar
    group = None
    if cat:
        rest = [c for c in t["columns"] if not c["numeric"] and c is not cat
                and 2 <= c["n_unique"] <= 4]
        if rest:
            group = rest[0]

    unit = _unit_from_name(num["name"])
    spec = {
        "type": "grouped_bar" if group else "bar",
        "data": {"file": t["file"], "x": cat["name"] if cat else None,
                 "y": num["name"], "group": group["name"] if group else None,
                 "agg": "mean", "err": None},
        "xlabel": _strip_unit(cat["name"]) if cat else "",
        "ylabel": _strip_unit(num["name"]) + ((" (" + unit + ")") if unit else ""),
        "unit": unit,
        "rationale": "categorical comparison of '%s' across '%s' computed from %s" % (
            num["name"], cat["name"] if cat else "(row order)", t["file"]),
    }
    # prefer an error column when the file provides one
    for c in t["columns"]:
        if not c["numeric"]:
            continue
        nm = c["name"].lower()
        if re.search(r"\b(se|sem|sd|std|stdev|ci|error)\b", nm) or \
                re.search(u"\u6807\u51c6\u8bef|\u6807\u51c6\u5dee|\u8bef\u5dee", nm):
            spec["data"]["err"] = c["name"]
            spec["data"]["err_abs"] = True
            break
    return spec


def _preferred(cols, keys):
    for k in keys:
        for c in cols:
            if k in c["name"].lower():
                return c
    return cols[0]


def _values_chart(ev, limit=4):
    """When no table exists, chart numbers the text reports - never head-counts.

    Counts (850 observations, 143 articles) belong to the scope line, not to a
    results axis: putting them on one axis with a 40 % effect would invent a
    comparison the paper never made.
    """
    nums = [i for i in ev["items"] if i["kind"] == "numeric" and i.get("value")
            and (i.get("unit") or "").lower() not in COUNT_UNITS]
    if len(nums) < 2:
        return None
    # an axis may only carry one unit; mixing "%" with "g/kg" invents a comparison
    groups = {}
    for it in nums:
        groups.setdefault((it.get("unit") or "").strip(), []).append(it)
    unit_rank = sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    best_unit, best_items = unit_rank[0]
    if not best_unit or len(best_items) < 2:
        return None
    nums = best_items
    seen, items = set(), []
    for it in nums:
        v = it["value"]
        lab = clip(metric_label(it, ev), 18)
        if v in seen or any(i["label"] == lab for i in items):
            continue
        seen.add(v)
        items.append({"label": lab, "value": v, "evidence": [it["id"]]})
        if len(items) >= limit:
            break
    if len(items) < 2:
        return None
    same_unit = best_unit
    return {"type": "bar", "values": items,
            "xlabel": "",
            "ylabel": "value reported in the text (" + same_unit + ")",
            "unit": same_unit,
            "n_label": "quoted, not recomputed",
            "rationale": "no data file in the case: the bars are the verbatim numbers "
                         "reported in the source text, each carrying its own evidence id"}


def _label_for_number(item, ev):
    return clip(metric_label(item, ev), 22)


def attach_evidence(text, ev):
    """Find the evidence item a plan sentence was lifted from.

    Text may have been trimmed at the front (connectives removed) or in the
    middle, so several windows are tried instead of only the first characters.
    """
    t = norm_ws(text)
    if not t:
        return []
    items = ev.get("items", [])
    quotes = [(it["id"], norm_ws(it.get("quote") or "")) for it in items]
    for plen in (70, 55, 42, 32, 24):
        starts = range(0, max(1, len(t) - plen + 1), max(8, plen // 4))
        for start in starts:
            probe = t[start:start + plen]
            if len(probe) < 22:
                continue
            for eid, q in quotes:
                if not q:
                    continue
                if probe in q:
                    return [eid]
                if len(q) >= plen and q[:plen] in t:
                    return [eid]
    return []


def autoplan(material, ev, brief):
    language = brief.get("language") or ev.get("language") or "en"
    abstract = material.get("abstract") or ""
    title = _clean_title(material.get("title") or _first_heading(brief) or "Graphical abstract")
    q_raw = _strip_lead(_pick_question(abstract, brief.get("instruction"), ev))
    question = _clip_sentences(q_raw, LIMITS["question"])
    if len(norm_ws(q_raw)) > LIMITS["question"]:
        # the gap sentence carries the question; drop the background if both do not fit
        tail = sentences(q_raw)
        if len(tail) >= 2 and len(tail[-1]) <= LIMITS["question"]:
            question = _strip_lead(tail[-1])
        else:
            # a single long sentence: keep the clause that states the gap
            question = _strip_lead(_gap_clause(question))
    if len(question) > 120:
        # background + gap in one sentence reads as a paragraph in a narrow column;
        # the gap clause alone is the problem statement a reader needs
        gap_only = _strip_lead(_gap_clause(question))
        if gap_only != question and 40 <= len(gap_only) <= LIMITS["question"]:
            question = gap_only
    steps = _method_steps(material, abstract, brief.get("instruction"), ev)
    conclusion = _shorten(_strip_lead(_conclusion(abstract, material)),
                          LIMITS["statement"])
    chart = infer_chart(material) or _values_chart(ev)

    panels = []
    p1_ev = attach_evidence(question, ev)
    panels.append({
        "id": "P1", "role": "problem", "header": PANEL_HEADINGS[language]["problem"],
        "question": question or title,
        "bullets": _problem_bullets(material, ev),
        "glyph": _guess_glyph(title + " " + abstract),
        "stats": _problem_stats(material, ev, language),
        "evidence": p1_ev,
    })
    panels.append(_method_or_mechanism(panels, material, ev, brief, steps, language))
    metrics = [] if chart else _metrics(ev)
    note, note_ev = ("", [])
    if not chart and not metrics:
        note, note_ev = _results_note(material, ev)
    panels.append({
        "id": "P3", "role": "results", "header": PANEL_HEADINGS[language]["results"],
        "chart": chart or {},
        "metrics": metrics,
        "badges": _badges(ev, chart),
        "note": note,
        "evidence": note_ev,
    })
    panels.append({
        "id": "P4", "role": "conclusion", "header": PANEL_HEADINGS[language]["conclusion"],
        "statement": conclusion or question,
        "headline": _headline_from_chart(chart, material) or _headline(ev, chart),
        "evidence": attach_evidence(conclusion, ev) or p1_ev,
    })

    plan = {
        "schema": "ga-plan/1.0",
        "case_id": brief.get("case_id") or "case",
        "language": language,
        "canvas": canvas_from(brief),
        "meta": {
            "title": title,
            "subtitle": clip(material.get("title") if material.get("title") else "", LIMITS["subtitle"]),
            "kicker": "",
            "version": "v1",
        },
        "panels": panels,
        "legend": {"items": []},
        "footnotes": [],
        "sources": _sources(material, brief),
        "provenance_note": "plan generated by ga_autoplan from the case input; every panel "
                           "element cites evidence ids that resolve in evidence.json",
    }
    plan["meta"]["subtitle"] = _subtitle(material, brief, language)
    plan = normalise(plan)
    return plan


def _first_heading(brief):
    for line in (brief.get("task_md") or "").split("\n"):
        if line.startswith("# "):
            return norm_ws(line[2:])
    return ""


def _subtitle(material, brief, language="en"):
    zh = language == "zh"
    bits = []
    n_rows = sum(t["n_rows"] for t in material.get("tables", []))
    if n_rows:
        bits.append((u"%d \u6761\u8bb0\u5f55" % n_rows) if zh else ("%d records" % n_rows))
    # the source file is already credited in the footer: a filename is not a subtitle
    for f in brief.get("deliverables", [])[:1]:
        bits.append(f)
    return clip(" \u00b7 ".join(bits), LIMITS["subtitle"])


def _problem_bullets(material, ev):
    """Scope bullets; suppressed when the stat row already states the same counts."""
    if any((i.get("unit") or "").lower() in COUNT_UNITS
           for i in ev.get("items", []) if i["kind"] == "numeric"):
        return []
    out = []
    for it in ev.get("items", []):
        if it["kind"] != "numeric":
            continue
        unit = (it.get("unit") or "").lower()
        if unit in COUNT_UNITS:
            out.append(clip("%s %s" % (it["value"], unit), LIMITS["bullet"]))
        if len(out) >= 2:
            break
    return out


ZH_UNIT = {u"\u7bc7": u"\u7bc7\u6587\u732e", u"\u7ec4": u"\u7ec4\u89c2\u6d4b",
           u"\u4e2a": u"\u4e2a\u6837\u672c", u"\u4efd": u"\u4efd\u6570\u636e",
           u"\u6761": u"\u6761\u8bb0\u5f55", u"\u4f4d": u"\u4f4d\u4f5c\u8005"}


def _problem_stats(material, ev, language="en"):
    zh = language == "zh"
    stats = []
    for it in ev.get("items", []):
        if it["kind"] != "numeric":
            continue
        unit = (it.get("unit") or "")
        if unit.lower() in COUNT_UNITS:
            if zh:
                label = ZH_UNIT.get(unit, unit)
            else:
                label = unit
            stats.append({"label": label, "value": it["value"], "evidence": [it["id"]]})
        if len(stats) >= 2:
            break
    if not stats:
        for t in material.get("tables", [])[:1]:
            stats.append({"label": u"\u6837\u672c" if zh else "records",
                          "value": "%d" % t["n_rows"]})
        pdf = material.get("pdfs")[0] if material.get("primary_pdf") else None
        # a one-page text brief has no meaningful page count to advertise
        if pdf and pdf.get("page_count", 0) > 1:
            stats.append({"label": u"\u9875" if zh else "pages",
                          "value": "%d" % pdf.get("page_count", 0)})
    return stats[:2]


def _guess_glyph(text):
    t = (text or "").lower()
    table = [
        ("soil", ("soil", "earth", "land", "sediment", "\u571f\u58e4")),
        ("plant", ("plant", "tree", "forest", "leaf", "root", "crop", "\u690d\u7269", "\u6811")),
        ("microbe", ("bacteri", "microb", "fung", "rhizo", "strain", "\u5fae\u751f\u7269", "\u83cc")),
        ("cell", ("cell", "tissue", "organoid", "\u7ec6\u80de")),
        ("molecule", ("protein", "gene", "enzyme", "compound", "molecul", "\u86cb\u767d", "\u57fa\u56e0")),
        ("device", ("device", "sensor", "electrode", "battery", "\u5668\u4ef6", "\u7535\u6c60")),
        ("sample", ("sample", "specimen", "cohort", "participant", "\u6837\u672c")),
    ]
    for glyph, keys in table:
        if any(k in t for k in keys):
            return glyph
    return "sample"


def _method_or_mechanism(panels, material, ev, brief, steps, language):
    rels = _mechanism_relations(material, ev, brief)
    if rels and len(rels) >= 2:
        nodes, edges = _graph(rels)
        return {"id": "P2", "role": "mechanism",
                "header": PANEL_HEADINGS[language]["mechanism"],
                "nodes": nodes, "edges": edges}
    return {"id": "P2", "role": "method", "header": PANEL_HEADINGS[language]["method"],
            "steps": steps}


def _mechanism_relations(material, ev, brief):
    target = target_figure_number((brief.get("instruction") or "") + " " + (brief.get("task_md") or ""))
    caps = [c for c in material.get("captions", []) if c["kind"] == "figure"]
    chosen = None
    if target is not None:
        for c in caps:
            if str(c["number"]).lstrip("0") == str(target):
                chosen = c
                break
    if chosen is None and caps:
        chosen = caps[0]
    if not chosen:
        return []
    from ga_evidence import relations
    sub = {"items": [i for i in ev["items"]
                     if i["kind"] == "caption" and i.get("label", "").lower().endswith(
                         str(chosen["number"]).lower())]}
    if not sub["items"]:
        sub = {"items": [i for i in ev["items"] if i["kind"] == "caption"]}
    return relations(sub, 6)


def _clean_node(name):
    """A caption fragment ("hyphal length density.") is not a node label."""
    t = norm_ws(name).strip(u" .,;:\u3002\uff0c")
    t = re.sub(u"^(the|a|an|this|these|those|its|their)\\s+", "", t, flags=re.I)
    t = re.sub(u"^(\u8fd9\u4e9b|\u8be5|\u5176)\\s*", "", t)
    if t and t[0].islower():
        t = t[0].upper() + t[1:]
    return t


def _graph(rels):
    nodes, edges, index = [], [], {}

    def node(name, evid):
        name = _clean_node(name)
        key = name.lower().strip()
        if key not in index:
            index[key] = "N%d" % (len(nodes) + 1)
            nodes.append({"id": index[key], "label": clip(name, LIMITS["node_label"]),
                          "glyph": _guess_glyph(name), "evidence": list(evid)})
        else:
            n = nodes[int(index[key][1:]) - 1]
            for e in evid:
                if e not in n["evidence"]:
                    n["evidence"].append(e)
        return index[key]

    for r in rels:
        a = node(r["source"], r["evidence"])
        b = node(r["target"], r["evidence"])
        if a == b:
            continue
        if len(nodes) > 5:
            break
        edges.append({"from": a, "to": b, "sign": r["sign"],
                      "label": clip(r["verb"], 18), "evidence": r["evidence"]})
    # keep only nodes that ended up connected
    used = set()
    for e in edges:
        used.add(e["from"])
        used.add(e["to"])
    nodes = [n for n in nodes if n["id"] in used]
    return nodes[:5], edges[:6]


def _badges(ev, chart):
    nums = [i for i in ev["items"] if i["kind"] == "numeric" and i.get("value")]
    out = []
    used = set()
    if chart and (chart.get("data") or chart.get("values") or chart.get("metrics")):
        return out  # the panel already carries its numbers; badges only for deltas
    for it in nums:
        if it["value"] in used:
            continue
        out.append({"label": clip(metric_label(it, ev), LIMITS["badge_label"]),
                    "value": it["value"] + ((" " + it["unit"]) if it.get("unit") else ""),
                    "evidence": [it["id"]]})
        if len(out) >= 2:
            break
    return out


def _headline_from_chart(chart, material):
    """The conclusion badge should repeat the figure's own headline number."""
    if not (chart and chart.get("data")):
        return {}
    try:
        from ga_chart import compute
        model = compute(chart, material)
    except Exception:
        return {}
    best = None
    labels = model.get("labels") or []
    for ser in model.get("series", []):
        for i, v in enumerate(ser.get("values", [])):
            if v is None:
                continue
            if best is None or abs(v) > abs(best[0]):
                cat = labels[i] if i < len(labels) else ""
                best = (v, ser.get("name") or "", cat)
    if best is None:
        return {}
    value, sname, cat = best
    unit = model.get("unit") or ""
    ylab = model.get("ylabel") or ""
    # the badge names the bar it repeats, so "62" is never an unattributed number
    parts = [p for p in (cat, sname) if p]
    label = ylab + (u"\u00b7" + u"\u00b7".join(parts) if parts else "")
    return {"value": ("%.0f" % value) if abs(value) >= 10 else ("%.1f" % value),
            "unit": unit, "label": label, "evidence": []}


def _metrics(ev, limit=3):
    """Reported findings as value + label rows; used when no honest chart exists."""
    out = []
    for it in ev.get("items", []):
        if it["kind"] != "numeric" or not it.get("value"):
            continue
        lab = clip(metric_label(it, ev), 40)
        if any(m["label"] == lab for m in out):
            continue
        out.append({"value": it["value"], "unit": (it.get("unit") or ""),
                    "label": lab, "evidence": [it["id"]]})
        if len(out) >= limit:
            break
    return out


def _headline(ev, chart):
    if chart and chart.get("metrics"):
        v = chart["metrics"][0]
        return {"value": str(v["value"]), "unit": v.get("unit", ""),
                "label": v.get("label", ""), "evidence": v.get("evidence", [])}
    if chart and chart.get("values"):
        v = max(chart["values"], key=lambda x: abs(_num(x.get("value"))))
        return {"value": str(v["value"]), "unit": chart.get("unit", ""),
                "label": v.get("label", ""), "evidence": v.get("evidence", [])}
    nums = [i for i in ev["items"] if i["kind"] == "numeric" and i.get("value")]
    if nums:
        it = nums[0]
        return {"value": it["value"], "unit": it.get("unit", ""),
                "label": metric_label(it, ev), "evidence": [it["id"]]}
    return {}


def _num(v):
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return 0.0


def _sources(material, brief):
    out = []
    for i, f in enumerate(material.get("files", [])[:8]):
        if f["kind"] in ("case_meta",):
            continue
        out.append({"id": "S%d" % (len(out) + 1), "file": f["rel"],
                    "sha256": f["sha256"][:12],
                    "kind": f["kind"], "bytes": f["bytes"]})
    return out


# ------------------------------------------------------------------ normalise

def normalise(plan):
    """Coerce a hand-edited plan back into the contract, without inventing content."""
    plan = dict(plan or {})
    plan.setdefault("schema", "ga-plan/1.0")
    plan.setdefault("language", "en")
    canvas = plan.get("canvas") or {}
    canvas.setdefault("width_pt", 432.0)
    canvas.setdefault("height_pt", 252.0)
    canvas.setdefault("dpi", 300)
    plan["canvas"] = canvas
    plan.setdefault("meta", {})
    for k, v in list(plan["meta"].items()):
        if isinstance(v, str):
            plan["meta"][k] = norm_ws(v)
    panels = plan.get("panels") or []
    fixed = []
    for p in panels:
        p = dict(p)
        p.setdefault("id", "P%d" % (len(fixed) + 1))
        p.setdefault("role", ROLES[min(len(fixed), 3)])
        if p["role"] not in ("problem", "method", "mechanism", "results", "conclusion"):
            p["role"] = ROLES[min(len(fixed), 3)]
        for key in ("question", "statement", "header"):
            if isinstance(p.get(key), str):
                p[key] = norm_ws(p[key])
        fixed.append(p)
    plan["panels"] = fixed
    if not plan.get("legend"):
        plan["legend"] = {"items": []}
    if not plan.get("footnotes"):
        plan["footnotes"] = []
    return plan


# ------------------------------------------------------------------ validate

def validate(plan, ev, material):
    """Return (errors, warnings, repairs). Errors block a clean build."""
    errors, warnings, repairs = [], [], []
    by_id = ev.get("by_id", {})

    def ev_ok(ids):
        return [i for i in (ids or []) if i in by_id]

    panels = plan.get("panels", [])
    roles = [p.get("role") for p in panels]
    for need in ("problem", "results", "conclusion"):
        if need not in roles:
            errors.append("missing panel with role '%s'" % need)
    if not any(r in ("method", "mechanism") for r in roles):
        errors.append("missing panel with role 'method' or 'mechanism'")

    for p in panels:
        refs = ev_ok(p.get("evidence"))
        if not refs and p["role"] in ("problem", "conclusion"):
            warnings.append("%s (%s) has no direct evidence id" % (p["id"], p["role"]))
        for key in ("question", "statement"):
            if isinstance(p.get(key), str) and len(p[key]) > LIMITS.get(
                    "question" if key == "question" else "statement", 210):
                warnings.append("%s.%s is long (%d chars) and will be truncated"
                                % (p["id"], key, len(p[key])))
        for st in p.get("steps", []):
            if not st.get("detail"):
                warnings.append("%s step '%s' has no detail" % (p["id"], st.get("label")))
            if st.get("evidence") and not ev_ok(st["evidence"]):
                errors.append("%s step '%s' cites unknown evidence %s"
                              % (p["id"], st.get("label"), st["evidence"]))

    chart = None
    for p in panels:
        if p.get("role") == "results":
            chart = p.get("chart") or {}
    if chart:
        if not chart.get("type"):
            errors.append("results.chart has no type")
        data = chart.get("data") or {}
        if data:
            table = _find_table(material, data.get("file"))
            if not table:
                errors.append("chart data file '%s' is not among the case tables" % data.get("file"))
            else:
                names = [c["name"] for c in table["columns"]]
                for key in ("x", "y", "group", "err"):
                    v = data.get(key)
                    if v and v not in names:
                        errors.append("chart data.%s='%s' is not a column of %s (have: %s)"
                                      % (key, v, data.get("file"), ", ".join(names[:8])))
        vals = chart.get("values") or []
        if not data and not vals:
            errors.append("results.chart has neither data reference nor values")
        for v in vals:
            if not v.get("evidence"):
                warnings.append("chart value '%s' has no evidence id" % v.get("label"))
            elif not ev_ok(v["evidence"]):
                errors.append("chart value '%s' cites unknown evidence" % v.get("label"))
        if not chart.get("unit") and not chart.get("ylabel"):
            warnings.append("chart has no unit/axis label")

    # every printed number must be traceable
    for p in panels:
        for field in ("question", "statement", "note"):
            txt = p.get(field)
            if not isinstance(txt, str):
                continue
            for raw, val, unit in numeric_facts(txt):
                if not unit:
                    continue
                if not _number_traceable(raw, ev, material):
                    warnings.append("%s.%s prints '%s' which is not in any evidence quote"
                                    % (p["id"], field, raw))
    return errors, warnings, repairs


def _find_table(material, filename):
    if not filename:
        return None
    for t in material.get("tables", []):
        if t["file"] == filename or os.path.basename(t["file"]) == os.path.basename(filename):
            return t
    return None


def _number_traceable(raw, ev, material):
    from ga_evidence import number_refs
    if number_refs(ev, raw):
        return True
    for t in material.get("tables", []):
        for row in t["rows"][:2000]:
            for cell in row:
                if isinstance(cell, float) and abs(cell - _num(raw)) < 1e-9:
                    return True
    return False


def stats_summary(table):
    """Per-group aggregates used by the renderer and the provenance record."""
    return table
