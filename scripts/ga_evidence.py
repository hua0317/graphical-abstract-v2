# -*- coding: utf-8 -*-
"""Evidence store: every later claim must resolve to one of these records.

An evidence item is a verbatim, located fragment (file + page + character span)
of the case input. Nothing is paraphrased into the store, so a reviewer can open
the source at the recorded page and find the quoted string.
"""
from __future__ import print_function

import os
import re

from ga_util import (clip, detect_language, has_cjk, norm_ws, numeric_facts,
                     sentences, sha256_bytes, write_json)

RELATION_VERBS = {
    "increase": "+", "increased": "+", "increases": "+", "enhance": "+",
    "enhanced": "+", "enhances": "+", "promote": "+", "promotes": "+",
    "promoted": "+", "activate": "+", "activates": "+", "activated": "+",
    "induce": "+", "induces": "+", "induced": "+", "upregulate": "+",
    "upregulates": "+", "upregulated": "+", "stimulate": "+", "stimulates": "+",
    "facilitate": "+", "facilitates": "+", "drive": "+", "drives": "+",
    "decrease": "-", "decreased": "-", "decreases": "-", "reduce": "-",
    "reduces": "-", "reduced": "-", "inhibit": "-", "inhibits": "-",
    "inhibited": "-", "suppress": "-", "suppresses": "-", "suppressed": "-",
    "downregulate": "-", "downregulates": "-", "limit": "-", "limits": "-",
    "attenuate": "-", "attenuates": "-", "prevent": "-", "prevents": "-",
    "convert": "->", "converts": "->", "transform": "->", "transforms": "->",
    "produce": "->", "produces": "->", "yield": "->", "yields": "->",
    "transport": "->", "transports": "->", "transfer": "->", "transfers": "->",
    "bind": "->", "binds": "->", "form": "->", "forms": "->",
    "associate": "~", "associated": "~", "correlate": "~", "correlates": "~",
    "correlated": "~", "predict": "~", "predicts": "~", "mediate": "~",
    "mediates": "~", "mediated": "~",
    "protect": "+", "protects": "+", "protected": "+",
    "raise": "+", "raises": "+", "raising": "+", "raised": "+",
    "improve": "+", "improves": "+", "improved": "+",
    "boost": "+", "boosts": "+", "boosted": "+",
    "lower": "-", "lowers": "-", "lowered": "-",
    "mitigate": "-", "mitigates": "-", "mitigated": "-",
    "accumulate": "->", "accumulates": "->", "accumulated": "->",
}
_VERB_RE = re.compile(r"\b(" + "|".join(sorted(RELATION_VERBS, key=len, reverse=True)) + r")\b", re.I)


def _ev(idx, kind, file, page, quote, **extra):
    item = {
        "id": "E%02d" % idx,
        "kind": kind,
        "file": file,
        "locator": ("p.%s" % page) if page else "",
        "page": page,
        "quote": clip(quote, 420),
        "chars": len(quote or ""),
        "sha256": sha256_bytes((quote or "").encode("utf-8"))[:16],
    }
    item.update(extra)
    return item


def build(material, task_text="", case=None, max_items=64):
    items = []
    n = [0]

    def add(kind, file, page, quote, **extra):
        if not quote or not norm_ws(quote):
            return None
        n[0] += 1
        it = _ev(n[0], kind, file, page, quote, **extra)
        items.append(it)
        return it

    primary = material.get("primary_pdf")
    pdf = None
    for p in material.get("pdfs", []):
        if p["file"] == primary:
            pdf = p
    pages = pdf["pages"] if pdf else []

    if material.get("title"):
        add("title", primary or "", 1, material["title"])

    abstract = material.get("abstract") or ""
    if abstract:
        sents = sentences(abstract)
        picked = []
        if sents:
            picked.append(sents[0])
            if len(sents) > 2:
                picked.append(sents[1])
            picked.append(sents[-1])
        # sentences that carry numbers are the ones a results panel may quote
        for s in sents:
            if numeric_facts(s) and s not in picked:
                picked.append(s)
            if len(picked) >= 7:
                break
        for s in picked[:7]:
            add("abstract", primary or "", 1, s)

    for sec in (material.get("sections") or [])[:14]:
        body = ""
        for p in pages:
            if p["n"] >= sec["page"]:
                idx = p["text"].find(sec["title"])
                if idx >= 0:
                    body = p["text"][idx: idx + 700]
                    break
        add("section", primary or "", sec["page"], sec["title"] + ". " + body[:420])

    for cap in (material.get("captions") or [])[:14]:
        add("caption", primary or "", cap["page"], cap["text"],
            label=cap["label"], element=cap["number"], element_kind=cap["kind"])

    # numeric facts are promoted to their own anchors so a badge can cite the number
    seen = set()
    for src in [abstract] + [c["text"] for c in (material.get("captions") or [])[:8]]:
        for raw, val, unit in numeric_facts(src):
            key = (raw, unit)
            if key in seen or not unit:
                continue
            seen.add(key)
            ctx = ""
            for s in sentences(src):
                if raw in s:
                    ctx = s
                    break
            add("numeric", primary or "", 1, ctx or src[:200], value=raw, unit=unit)
            if len([i for i in items if i["kind"] == "numeric"]) >= 14:
                break

    for t in material.get("tables", [])[:6]:
        cols = ", ".join("%s(%s)" % (c["name"], "num" if c["numeric"] else "cat")
                         for c in t["columns"][:14])
        add("table_schema", t["file"], None,
            "%s: %d rows x %d cols; columns: %s" % (t["file"], t["n_rows"], t["n_cols"], cols),
            table=t["file"])

    for tx in material.get("texts", [])[:6]:
        blocks = [b for b in re.split(r"\n\s*\n", tx["text"]) if len(b.strip()) > 120]
        for b in blocks[:3]:
            add("text", tx["file"], None, b, )

    if task_text:
        for s in sentences(task_text):
            if len(s) > 40 and re.search(r"(draw|figure|panel|must|include|require|"
                                         r"\u56fe|\u9762\u677f|\u5fc5\u987b|\u5305\u542b)", s, re.I):
                add("task", "task.md", None, s)

    items = items[:max_items]
    ev = {"items": items,
          "by_id": {i["id"]: i for i in items},
          "language": detect_language(abstract[:1500], task_text[:1500])}
    return ev


def find(ev, needle, kind=None):
    """Return ids whose quote contains the needle (case/space insensitive)."""
    needle = norm_ws(needle).lower()
    if not needle:
        return []
    out = []
    for it in ev["items"]:
        if kind and it["kind"] not in kind:
            continue
        if needle in norm_ws(it["quote"]).lower():
            out.append(it["id"])
    return out


def number_refs(ev, raw):
    """Ids that literally contain this printed number."""
    raw = str(raw).strip()
    out = []
    for it in ev["items"]:
        if raw and raw in (it["quote"] or ""):
            out.append(it["id"])
    return out


CHAIN_SPLIT = re.compile(r",\s*|\s+(?:which|that|thereby|thus|then|and|so)\s+", re.I)
_CONNECTIVE = re.compile(r"^(?:which|that|thereby|thus|then|and|but|it|this|these|they|so)$", re.I)
_RELATIVE = re.compile(r"^(?:which|that)$", re.I)


def _chain_relations(sentence, eid, limit=6):
    """A caption is one sentence that describes a chain, not one edge.

    "A increases B, which protects C and reduces D" is four nodes and three
    edges; mining only the first verb throws away the mechanism.
    """
    out, prev, subj = [], None, None
    for part in CHAIN_SPLIT.split(sentence):
        part = part.strip(" ,;:()[]")
        if len(part) < 6:
            continue
        m = _VERB_RE.search(part)
        if not m:
            # a noun phrase can still extend the previous target ("... and erosion")
            continue
        verb = m.group(1)
        left = part[:m.start()].strip(" ,;:()[]")
        right = part[m.end():].strip(" ,;:()[]")
        if left and not _CONNECTIVE.match(left):
            src = _tail_phrase(left)
            subj = src
        elif left and _RELATIVE.match(left) and prev:
            # "B, which protects C": the relative clause takes B as its subject
            src = prev
            subj = prev
        elif prev:
            # "... and reduces D": the second verb keeps the same subject
            src = subj or prev
        else:
            continue
        tgt = _head_phrase(right).strip(u" .,;:。，")
        if len(src) < 3 or len(tgt) < 3 or src.lower() == tgt.lower():
            continue
        out.append({"source": src, "target": tgt, "verb": verb,
                    "sign": RELATION_VERBS.get(verb.lower(), "->"),
                    "evidence": [eid], "sentence": clip(sentence, 240)})
        prev = tgt
        if len(out) >= limit:
            break
    return out


def relations(ev, limit=12):
    """Signed subject-verb-object candidates mined from captions and abstract."""
    out = []
    for it in ev["items"]:
        if it["kind"] not in ("caption", "abstract", "section", "text"):
            continue
        txt = it["quote"]
        for s in sentences(txt):
            if it["kind"] == "caption":
                got = _chain_relations(s, it["id"], limit=limit - len(out))
                out.extend(got)
                if len(out) >= limit:
                    return out[:limit]
                continue
            m = _VERB_RE.search(s)
            if not m:
                continue
            verb = m.group(1)
            left = s[:m.start()].strip(" ,;:()[]")
            right = s[m.end():].strip(" ,;:()[]")
            left = _tail_phrase(left)
            right = _head_phrase(right)
            if len(left) < 3 or len(right) < 3:
                continue
            out.append({
                "source": left, "target": right, "verb": verb,
                "sign": RELATION_VERBS[verb.lower()],
                "evidence": [it["id"]],
                "sentence": clip(s, 240),
            })
            if len(out) >= limit:
                return out
    return out


def _tail_phrase(s):
    s = re.sub(r"^(the|a|an|in|on|of|by|with|and|that|which|these|those|our|we)\s+", "",
               s.strip(), flags=re.I)
    toks = s.split()
    return " ".join(toks[-5:]) if len(toks) > 5 else s


def _head_phrase(s):
    toks = s.split()
    keep = []
    for t in toks:
        if re.match(r"^(and|which|that|while|whereas|but|because|when|in|on|at|to|for|by|with)\b",
                    t, re.I):
            break
        keep.append(t)
        if len(keep) >= 6:
            break
    return " ".join(keep)


def entities(ev, limit=14):
    """Candidate scientific entities with the evidence that mentions them."""
    counts = {}
    for it in ev["items"]:
        txt = it["quote"] or ""
        for m in re.finditer(r"\b([A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,}){0,3})\b", txt):
            name = m.group(1).strip()
            if name.lower() in ("the", "this", "these", "figure", "table", "however",
                                "moreover", "although", "therefore", "results"):
                continue
            counts.setdefault(name, {"name": name, "n": 0, "evidence": []})
            counts[name]["n"] += 1
            if it["id"] not in counts[name]["evidence"] and len(counts[name]["evidence"]) < 3:
                counts[name]["evidence"].append(it["id"])
    ranked = sorted(counts.values(), key=lambda x: (-x["n"], x["name"]))
    return ranked[:limit]


def data_summary(material, max_tables=3):
    """Column-level statistics a chart plan can be built from."""
    out = []
    for t in material.get("tables", [])[:max_tables]:
        cols = []
        for c in t["columns"]:
            entry = {"name": c["name"], "numeric": c["numeric"],
                     "n_unique": c["n_unique"], "min": c["min"], "max": c["max"]}
            nums = [r[c["index"]] for r in t["rows"] if isinstance(r[c["index"]], float)]
            if nums:
                nums_sorted = sorted(nums)
                entry["mean"] = round(sum(nums) / len(nums), 4)
                entry["n"] = len(nums)
                entry["median"] = round(nums_sorted[len(nums_sorted) // 2], 4)
            if c["categories"]:
                entry["categories"] = c["categories"][:12]
            cols.append(entry)
        out.append({"file": t["file"], "n_rows": t["n_rows"], "columns": cols})
    return out


def digest(ev, material, budget=5600):
    """A bounded markdown briefing for the language model. Newest facts first."""
    lines = ["# Evidence digest", ""]
    lines.append("Inputs (sha256, first 12): " + "; ".join(
        "%s:%s" % (f["rel"], f["sha256"][:12]) for f in material.get("files", [])[:6]))
    lines.append("Language: %s | evidence items: %d" % (ev.get("language"), len(ev["items"])))
    lines.append("")
    groups = [("question/claim", ("title", "abstract")),
              ("structure", ("section",)),
              ("figures & tables", ("caption",)),
              ("numbers with units", ("numeric",)),
              ("data files", ("table_schema",)),
              ("task requirements", ("task", "text"))]
    used = 0
    for title, kinds in groups:
        sel = [i for i in ev["items"] if i["kind"] in kinds]
        if not sel:
            continue
        block = ["## %s" % title]
        for it in sel[:10]:
            line = "- [%s] %s %s: %s" % (
                it["id"],
                (it["file"] or "-"),
                ("(%s)" % it["locator"]) if it.get("locator") else "",
                clip(it["quote"], 300))
            if used + len(line) > budget:
                break
            block.append(line)
            used += len(line) + 1
        if len(block) > 1:
            lines.extend(block + [""])

    rels = relations(ev, 6)
    if rels:
        lines.append("## relation candidates (subject -> verb -> object)")
        for r in rels:
            lines.append("- %s %s %s  [%s]" % (r["source"], r["verb"], r["target"],
                                               ",".join(r["evidence"])))
        lines.append("")

    ents = entities(ev, 8)
    if ents:
        lines.append("## entity candidates")
        lines.append("- " + "; ".join("%s(%d)" % (e["name"], e["n"]) for e in ents))
        lines.append("")

    ds = data_summary(material)
    if ds:
        lines.append("## data columns")
        for t in ds:
            lines.append("- %s: %d rows" % (t["file"], t["n_rows"]))
            for c in t["columns"][:10]:
                bits = [c["name"], "num" if c["numeric"] else "cat"]
                if c.get("mean") is not None:
                    bits.append("mean=%.3g" % c["mean"])
                if c.get("categories"):
                    bits.append("levels=" + "/".join(c["categories"][:6]))
                lines.append("    - " + ", ".join(bits))
        lines.append("")
    return "\n".join(lines)


def save(ev, material, workdir):
    write_json(os.path.join(workdir, "evidence.json"), ev)
    text = digest(ev, material)
    path = os.path.join(workdir, "digest.md")
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return path, text
