# -*- coding: utf-8 -*-
"""Deterministic renderer: plan in, layered SVG + vector PDF + 300 dpi PNG out.

The renderer owns every coordinate. Text is measured on the real canvas and is
then wrapped, shrunk (down to a floor) or trimmed until it fits the space the
layout allocated, so a hand-edited plan cannot silently overflow the page. Every
drawn object is registered with a stable id, its evidence ids and its measured
bounding box; the checker and provenance files read that registry.
"""
from __future__ import print_function

import math
import os
import re

from ga_util import (CLOSE_PUNCT, FULLWIDTH_CLOSE, ensure_dir, has_cjk, norm_ws,
                     wrap)
from ga_chart import compute as compute_chart

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.patches import (Circle, Ellipse, FancyArrowPatch, FancyBboxPatch,
                                    Polygon, Rectangle)
    from matplotlib.text import Text
    HAVE_MPL = True
except Exception:  # pragma: no cover - reported in env.json
    HAVE_MPL = False

MIN_TEXT_PT = 5.0


class Theme(object):
    def __init__(self, palette):
        self.ink = palette.get("ink", "#1B1B1B")
        self.muted = palette.get("muted", "#5C6B73")
        self.rule = palette.get("rule", "#CBD5DB")
        self.panel_edge = palette.get("panel_edge", "#AEBCC4")
        self.panel_bg = palette.get("panel_bg", "#FFFFFF")
        self.page_bg = palette.get("page_bg", "#FFFFFF")
        self.tint = palette.get("tint", "#F4F7F9")
        self.series = palette.get("series") or ["#0072B2", "#E69F00", "#009E73",
                                                "#D55E00", "#CC79A7", "#56B4E9", "#999999"]
        self.accent = palette.get("accent") or {
            "problem": "#0072B2", "method": "#009E73", "mechanism": "#009E73",
            "results": "#D55E00", "conclusion": "#7A4E9E"}


class Registry(object):
    def __init__(self):
        self.items = []
        self._n = 0

    def add(self, kind, artist, panel=None, text=None, evidence=None, extra=None):
        self._n += 1
        eid = "%s_%02d" % (kind, self._n)
        if artist is not None:
            try:
                artist.set_gid(eid)
            except Exception:
                pass
        item = {"id": eid, "kind": kind, "panel": panel, "text": text,
                "evidence": list(evidence or []), "artist": artist}
        if extra:
            item.update(extra)
        self.items.append(item)
        return eid

    def measure(self, fig):
        rend = fig.canvas.get_renderer()
        for it in self.items:
            a = it.get("artist")
            bbox = None
            if a is not None:
                try:
                    bb = a.get_window_extent(renderer=rend)
                    k = 72.0 / fig.dpi
                    bbox = [round(bb.x0 * k, 2), round(self._flip(bb.y0, bb.height, fig), 2),
                            round(bb.width * k, 2), round(bb.height * k, 2)]
                except Exception:
                    bbox = None
            it["bbox"] = bbox
            it.pop("artist", None)
        return self.items

    @staticmethod
    def _flip(y0, h, fig):
        # display y grows upwards, the canvas grows downwards: report top-down boxes
        return (fig.get_size_inches()[1] * fig.dpi - (y0 + h)) * 72.0 / fig.dpi


class Renderer(object):
    def __init__(self, plan, material, ev, theme, font_family, cfg=None):
        self.plan = plan
        self.material = material
        self.ev = ev
        self.theme = theme
        self.family = font_family
        self.cfg = cfg or {}
        self.reg = Registry()
        self.W = float(plan["canvas"]["width_pt"])
        self.H = float(plan["canvas"]["height_pt"])
        self.dpi = int(plan["canvas"]["dpi"])
        self.fig = None
        self.ax = None
        self.layout = None
        self.warnings = []
        self.truncations = []
        self._probe = None
        # CJK lines break per character, so a closing mark can land alone; one em
        # of the wrap width is reserved so hanging it never crosses the panel rule
        self.hang = bool(re.search(u"[\u4e00-\u9fff]", str(plan.get("meta", {}).get("subtitle", "")) +
                                   str(plan.get("meta", {}).get("title", "")))) or             str(plan.get("language", "")).lower().startswith("zh")

    # ------------------------------------------------------------ text engine
    def _measure(self, txt, size, weight="normal"):
        if self._probe is None:
            p = Text(0, 0, "", fontsize=size, family=self.family)
            p.set_figure(self.fig)
            self._probe = p
        self._probe.set_text(txt)
        self._probe.set_fontsize(size)
        self._probe.set_weight(weight)
        try:
            bb = self._probe.get_window_extent(renderer=self.fig.canvas.get_renderer())
            return bb.width * 72.0 / self.fig.dpi
        except Exception:
            return len(txt) * size * 0.55

    def _fit(self, s, width_pt, size, max_lines, weight="normal", min_size=MIN_TEXT_PT):
        cur = size
        lines, cut = [s], False
        while cur >= min_size:
            hang = cur if self.hang else 0.0
            lines, cut = wrap(s, width_pt - hang,
                              lambda t: self._measure(t, cur, weight),
                              max_lines=max_lines, em=hang)
            if not cut and all(self._measure(l, cur, weight) <=
                               width_pt + 0.4 + self._hang_slack(l, cur, weight)
                               for l in lines):
                return lines, cur, False
            cur -= 0.25
        # final pass at the floor: what is measured here is exactly what is drawn
        hang = min_size if self.hang else 0.0
        lines, cut = wrap(s, width_pt - hang,
                          lambda t: self._measure(t, min_size, weight),
                          max_lines=max_lines, em=hang)
        return lines, min_size, True

    def _hang_slack(self, line, size, weight="normal"):
        """A line ending in hanging punctuation may extend one mark into the margin."""
        if not line or line[-1] not in CLOSE_PUNCT:
            return 0.0
        if line[-1] in FULLWIDTH_CLOSE:
            return size + 0.2      # a full-width mark is exactly one em
        return (self._measure(line[-1], size, weight) or size * 0.3) + 0.2

    def _block_h(self, lines, size, lh=1.25):
        # slightly looser than the 1.22 used when drawing: the estimate must be
        # the pessimistic side or the last line lands on the panel rule
        return len(lines) * size * lh

    def _fit_block(self, s, width_pt, max_h, sizes, max_lines=14, weight="normal"):
        """Largest type size whose wrapped block still fits max_h.

        A panel with little content should carry bigger type, not a small block
        floating in white space; a crowded panel steps down the ladder instead.
        """
        for size in sizes:
            hang = size if self.hang else 0.0
            lines, cut = wrap(s, width_pt - hang,
                              lambda t, z=size: self._measure(t, z, weight),
                              max_lines=max_lines, em=hang)
            if cut:
                continue
            if self._block_h(lines, size) <= max_h + 0.6:
                return lines, size, False
        return self._fit(s, width_pt, sizes[-1], max_lines, weight)

    def _para_fill(self, x, y, w, s, panel, sizes, max_h, max_lines=14, color=None,
                   weight="normal", lh=1.22, kind="para", evidence=None):
        lines, size, cut = self._fit_block(s, w, max_h, sizes, max_lines, weight)
        if cut:
            self.truncations.append({"panel": panel, "text": norm_ws(s)[:60],
                                     "reason": "did not fit the panel at >= %.1f pt"
                                               % MIN_TEXT_PT})
        for i, line in enumerate(lines):
            self._txt(x, y + i * size * lh + size * 0.9, line, size, color=color,
                      weight=weight, panel=panel,
                      kind=kind if i == 0 else kind + "_cont", evidence=evidence)
        return self._block_h(lines, size, lh)

    def _txt(self, x, y, s, size, color=None, weight="normal", ha="left", va="baseline",
             panel=None, kind="text", evidence=None, zorder=6, style="normal"):
        if s is None or (isinstance(s, str) and not s.strip()):
            return None
        t = Text(x, y, s, fontsize=size, color=color or self.theme.ink,
                 family=self.family, weight=weight, ha=ha, va=va, zorder=zorder,
                 style=style)
        t.set_clip_on(False)
        self.ax.add_artist(t)
        self.reg.add(kind, t, panel=panel, text=s, evidence=evidence,
                     extra={"font_size": size})
        return t

    def _para(self, x, y, w, s, size, panel, max_lines=6, color=None, weight="normal",
              lh=1.22, kind="para", evidence=None, min_size=MIN_TEXT_PT):
        lines, used, cut = self._fit(s, w, size, max_lines, weight, min_size)
        if cut:
            self.truncations.append({"panel": panel, "text": norm_ws(s)[:60],
                                     "reason": "did not fit %d line(s) at >= %.1f pt"
                                               % (max_lines, min_size)})
        for i, line in enumerate(lines):
            self._txt(x, y + i * used * lh + used * 0.9, line, used, color=color,
                      weight=weight, panel=panel,
                      kind=kind if i == 0 else kind + "_cont", evidence=evidence)
        return self._block_h(lines, used, lh)

    # ------------------------------------------------------------ primitives
    def _rect(self, x, y, w, h, fc, ec=None, lw=0.6, radius=2.2, zorder=1, panel=None,
              kind="shape", alpha=1.0):
        p = FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=%s" % radius,
                           linewidth=lw, edgecolor=ec if ec else "none", facecolor=fc,
                           zorder=zorder, alpha=alpha)
        self.ax.add_patch(p)
        self.reg.add(kind, p, panel=panel)
        return p

    def _line(self, x1, y1, x2, y2, color=None, lw=0.7, ls="-", zorder=4, panel=None):
        ln = Line2D([x1, x2], [y1, y2], color=color or self.theme.rule, lw=lw,
                    linestyle=ls, zorder=zorder, solid_capstyle="round")
        self.ax.add_line(ln)
        self.reg.add("line", ln, panel=panel)
        return ln

    def _arrow(self, x1, y1, x2, y2, color=None, lw=0.9, sign="+", zorder=5,
               panel=None, label=None, ls="-"):
        col = color or self.theme.muted
        a = FancyArrowPatch((x1, y1), (x2, y2), arrowstyle="-|>" if sign != "-" else "-",
                            mutation_scale=5.0, linewidth=lw, color=col, zorder=zorder,
                            linestyle=ls, shrinkA=0, shrinkB=0)
        self.ax.add_patch(a)
        self.reg.add("arrow", a, panel=panel, text=label)
        if sign == "-":
            dx, dy = x2 - x1, y2 - y1
            L = math.hypot(dx, dy) or 1.0
            nx, ny = -dy / L, dx / L
            self._line(x2 - nx * 2.4, y2 - ny * 2.4, x2 + nx * 2.4, y2 + ny * 2.4,
                       color=col, lw=lw + 0.3, zorder=zorder, panel=panel)
        if label:
            # the label rides beside the shaft, pulled back inside its own panel; when
            # even that does not fit, the arrow is left unlabelled rather than spilled
            px, pw = 0.0, self.W
            for pp in (self.layout or {}).get("panels", []):
                if panel and pp.get("id") == panel:
                    px, pw = pp["x"], pp["w"]
                    break
            lw_txt = self._measure(label, 5.0)
            lx = min((x1 + x2) / 2 + 2.2, px + pw - lw_txt - 1.0)
            if lx > px + 1.0:
                self._txt(lx, (y1 + y2) / 2, label, 5.0, color=col,
                          panel=panel, kind="arrow_label")
        return a

    # ------------------------------------------------------------ layout
    def _title_block(self):
        meta = self.plan.get("meta", {})
        W = self.W
        m = max(7.0, W * 0.023)
        kick = (meta.get("kicker") or "").strip()
        y = 11.0
        if kick:
            y += 4.6
        title = meta.get("title") or "Graphical abstract"
        lines, size, cut = self._fit(title, (W - 2 * m) * 0.97, 13.6, 2,
                                     weight="bold", min_size=9.6)
        if cut:
            self.truncations.append({"panel": "title", "text": title,
                                     "reason": "title exceeds two lines at legible size"})
        bottom = y + len(lines) * size * 1.12
        sub = (meta.get("subtitle") or "").strip()
        if sub:
            bottom += 4.6
        return {"kicker": kick, "kick_y": 9.6, "lines": lines, "size": size,
                "first_baseline": y, "bottom": bottom, "subtitle": sub, "cut": cut,
                "margin": m}

    def _layout(self, tb):
        W, H = self.W, self.H
        m = tb["margin"]
        gap = 3.4
        widths = self.cfg.get("panel_widths") or [0.205, 0.252, 0.325, 0.218]
        avail = W - 2 * m - gap * 3
        top = tb["bottom"] + 5.4
        bottom = H - 15.0
        x = m
        rects = []
        for p, frac in zip(self.plan["panels"], widths):
            w = avail * frac
            rects.append({"id": p["id"], "role": p["role"], "x": x, "y": top,
                          "w": w, "h": bottom - top})
            x += w + gap
        return {"m": m, "panels": rects, "top": top, "bottom": bottom,
                "header_rule": tb["bottom"] + 2.0, "footer1": bottom + 3.6,
                "footer2": bottom + 8.2}

    # ------------------------------------------------------------ chrome
    def _chrome(self, tb):
        th = self.theme
        W, H = self.W, self.H
        L = self.layout
        self._rect(0, 0, W, H, th.page_bg, radius=0, zorder=0)
        if tb["kicker"]:
            self._txt(L["m"], tb["kick_y"], tb["kicker"].upper(), 5.4, color=th.muted,
                      kind="kicker")
        for i, line in enumerate(tb["lines"]):
            self._txt(L["m"], tb["first_baseline"] + i * tb["size"] * 1.12 + tb["size"] * 0.8,
                      line, tb["size"], weight="bold", kind="title")
        if tb["subtitle"]:
            self._txt(L["m"], tb["bottom"] - 0.6, tb["subtitle"][:170], 6.1,
                      color=th.muted, kind="subtitle")
        self._line(L["m"], L["header_rule"], W - L["m"], L["header_rule"],
                   color=th.ink, lw=0.9)

    def _panel_frame(self, pr, accent):
        th = self.theme
        self._rect(pr["x"], pr["y"], pr["w"], pr["h"], th.panel_bg, ec=th.panel_edge,
                   lw=0.55, radius=2.4, panel=pr["id"], kind="panel_frame")
        self._rect(pr["x"] + 0.3, pr["y"] + 0.3, pr["w"] - 0.6, 1.2, accent,
                   radius=0.5, zorder=2, panel=pr["id"], kind="panel_accent")

    def _panel_header(self, pr, accent, order, p):
        cx, cy = pr["x"] + 7.0, pr["y"] + 7.4
        c = Circle((cx, cy), 3.1, facecolor=accent, edgecolor="none", zorder=4)
        self.ax.add_patch(c)
        self.reg.add("panel_badge", c, panel=pr["id"])
        self._txt(cx, cy, str(order), 5.4, color="#FFFFFF", ha="center", va="center",
                  weight="bold", panel=pr["id"], kind="panel_num")
        self._txt(cx + 5.0, cy, (p.get("header") or "").upper(), 6.1, weight="bold",
                  va="center", panel=pr["id"], kind="panel_header")
        self._line(pr["x"] + 2.6, pr["y"] + 12.6, pr["x"] + pr["w"] - 2.6,
                   pr["y"] + 12.6, color=self.theme.rule, lw=0.5, panel=pr["id"])
        return pr["y"] + 15.2

    # ------------------------------------------------------------ panels
    def _content_problem(self, pr, p, accent, y0):
        th = self.theme
        x = pr["x"] + 4.4
        w = pr["w"] - 8.8
        glyph = p.get("glyph") or "sample"
        gs = min(w * 0.56, 34.0)
        stats = (p.get("stats") or [])[:2]
        bullets = [b for b in (p.get("bullets") or []) if b][:2]
        bot = pr["y"] + pr["h"] - 3.0
        stats_h = 15.0 if stats else 0.0
        top = y0 + gs + 3.8
        avail = max(12.0, bot - stats_h - top)
        bullet_reserve = 0.0
        for b in bullets:
            bullet_reserve += 2 * 6.2 * 1.22 + 1.4
        q = p.get("question") or ""
        cap = min(12.2, max(6.6, w / 7.2))
        ladder = [round(cap - 0.55 * k, 2) for k in range(11)]
        q_h = self._para_fill(x, top, w, q, pr["id"], ladder,
                              max(avail * 0.55, avail - bullet_reserve), max_lines=16,
                              evidence=p.get("evidence"))
        self._glyph(glyph, x + gs * 0.36, y0 + gs / 2 + 1.0, gs, accent, pr["id"])
        yy = top + q_h + 2.8
        for b in bullets:
            if yy > bot - stats_h - 6.0:
                break
            self._line(x, yy + 1.6, x + 2.0, yy + 1.6, color=accent, lw=1.1, panel=pr["id"])
            hh = self._para(x + 3.4, yy, w - 3.4, b, 6.2, pr["id"], max_lines=3,
                            color=th.muted)
            yy += hh + 1.4
        if stats:
            # stat row closes the panel: values sit on the panel floor, not mid-air
            sy = pr["y"] + pr["h"] - 5.0
            per = w / max(1, len(stats))
            for i, st in enumerate(stats):
                sx = x + i * per
                self._txt(sx, sy - 8.8, str(st.get("value", ""))[:10], 7.6,
                          weight="bold", color=accent, panel=pr["id"],
                          kind="stat_value", evidence=st.get("evidence"))
                self._txt(sx, sy - 0.8, str(st.get("label", ""))[:14], 5.2,
                          color=th.muted, panel=pr["id"], kind="stat_label")

    def _content_method(self, pr, p, accent, y0):
        th = self.theme
        x = pr["x"] + 4.4
        w = pr["w"] - 8.8
        steps = list(p.get("steps") or [])
        if not steps:
            self._para(x, y0, w, "(no method steps were found in the source)", 6.0,
                       pr["id"], max_lines=3, color=th.muted)
            return
        avail = pr["y"] + pr["h"] - y0 - 5.0
        gap_min, gap_max = 4.4, 11.0

        def build(det_size, lab_size, max_det):
            """Card heights that hug their own text: no stretched empty boxes."""
            # the step number and the label share the first line; the label must
            # start clear of the numeral at whatever size the ladder picked
            lx = 3.2 + self._measure("8", lab_size, "bold") + 2.0
            tw = w - lx - 0.8
            cards = []
            for st in steps:
                lab, lsz, _ = self._fit(st.get("label") or "", tw, lab_size, 2, "bold")
                lines, dsz, cut = [], det_size, False
                if st.get("detail"):
                    lines, dsz, cut = self._fit(st["detail"], tw, det_size, max_det)
                h = self._block_h(lab, lsz) + 4.6
                if lines:
                    h += 1.2 + self._block_h(lines, dsz)
                cards.append({"lab": lab, "lsz": lsz, "lx": lx, "lines": lines,
                              "dsz": dsz, "h": h, "cut": cut, "tw": tw})
            return cards

        # Type ladder: take the largest size at which every card keeps its text.
        # Only when even the smallest step overflows do we start clipping lines.
        ladder = ((8.0, 9.0), (7.6, 8.6), (7.2, 8.2), (6.8, 7.8), (6.4, 7.4),
                  (6.2, 7.2), (5.9, 6.9), (5.6, 6.6), (5.3, 6.3), (5.0, 6.0))
        cards, total = None, 0.0
        for det_size, lab_size in ladder:
            cards = build(det_size, lab_size, 40)
            total = sum(c["h"] for c in cards) + gap_min * (len(cards) - 1)
            if total <= avail and not any(c["cut"] for c in cards):
                break
        if total > avail or any(c["cut"] for c in cards):
            det_size, lab_size = ladder[-1]
            for max_det in (10, 8, 6, 5, 4, 3, 2):
                trial = build(det_size, lab_size, max_det)
                tt = sum(c["h"] for c in trial) + gap_min * (len(trial) - 1)
                if tt <= avail:
                    cards, total = trial, tt
                    break
            else:
                cards = trial
                total = tt

        if total > avail and total > 0:
            # even the smallest ladder does not fit: shrink proportionally and let
            # each card keep only the lines its final height can hold
            scale = avail / total
            for c in cards:
                c["h"] *= scale
            total = avail
        extra = max(0.0, avail - total)
        gap = gap_min
        if len(cards) > 1:
            gap = gap_min + min(extra / (len(cards) - 1), gap_max - gap_min)
            extra -= (gap - gap_min) * (len(cards) - 1)
        top = y0 + max(0.0, min(extra * 0.34, 10.0))
        for i, (st, c) in enumerate(zip(steps, cards)):
            cell = c["h"]
            self._rect(x, top, w, cell, th.tint, ec="#E1E8EC", lw=0.4, radius=1.6,
                       zorder=2, panel=pr["id"], kind="step_box")
            self._rect(x, top, 1.1, cell, accent, radius=0.4, zorder=3, panel=pr["id"])
            self._txt(x + 3.2, top + 4.4, str(i + 1), max(MIN_TEXT_PT, c["lsz"] - 0.3),
                      weight="bold",
                      color=accent, panel=pr["id"], kind="step_num")
            ly = top + 1.2
            for k, line in enumerate(c["lab"]):
                self._txt(x + c["lx"], ly + k * c["lsz"] * 1.2 + c["lsz"] * 0.9, line,
                          c["lsz"], weight="bold", panel=pr["id"],
                          kind="step_label" if k == 0 else "step_label_cont")
            ly += len(c["lab"]) * c["lsz"] * 1.2 + 1.2
            room = cell - (ly - top) - 1.8
            keep = max(0, int(room / (c["dsz"] * 1.22)))
            lines = c["lines"][:keep]
            if keep < len(c["lines"]):
                self.truncations.append({
                    "panel": pr["id"], "text": (st.get("detail") or "")[:50],
                    "reason": "step detail cut to %d of %d line(s) by panel height"
                              % (keep, len(c["lines"]))})
            for k, line in enumerate(lines):
                self._txt(x + c["lx"], ly + k * c["dsz"] * 1.22 + c["dsz"] * 0.9, line,
                          c["dsz"], color=th.muted, panel=pr["id"],
                          kind="step_detail" if k == 0 else "step_detail_cont",
                          evidence=st.get("evidence"))
            if i < len(steps) - 1:
                self._arrow(x + w / 2, top + cell - 0.1, x + w / 2, top + cell + gap - 0.5,
                            color=accent, lw=0.8, panel=pr["id"])
            top += cell + gap

    def _content_mechanism(self, pr, p, accent, y0):
        th = self.theme
        x = pr["x"] + 4.4
        w = pr["w"] - 8.8
        nodes = list(p.get("nodes") or [])
        edges = p.get("edges") or []
        if not nodes:
            return
        avail = pr["y"] + pr["h"] - y0 - 2.0
        order = {nd["id"]: i for i, nd in enumerate(nodes)}
        # an edge that skips a row gets its own return lane on the left, so a long
        # relation never cuts through the cards in between
        long_edges = [e for e in edges
                      if e.get("from") in order and e.get("to") in order
                      and abs(order[e["to"]] - order[e["from"]]) > 1]
        lane = 7.5 if long_edges else 0.0
        while len(nodes) > 2 and avail / len(nodes) < 30.0:
            nodes.pop()
        gsz = 5.6
        bx0 = x + 2.0 + lane
        bw = w - 4.0 - lane
        tx = bx0 + gsz + 5.4
        tw = bw - (gsz + 5.4)
        gap_min = 13.0

        # the card is sized from the lines it really holds: a two-line label in a
        # one-line box is what pushes the next arrow onto the text
        placed = []
        for size0 in (6.6, 6.3, 6.0, 5.7, 5.4, 5.2, 5.0):
            placed = []
            for nd in nodes:
                lines, size, _ = self._fit(nd.get("label") or "", tw, size0, 2)
                bh = max(gsz + 7.0, len(lines) * size * 1.30 + 5.2)
                placed.append({"nd": nd, "lines": lines, "size": size, "h": bh})
            total = sum(pl["h"] for pl in placed) + gap_min * (len(placed) - 1)
            if total <= avail or len(placed) <= 2:
                break
        gap = gap_min
        extra = max(0.0, avail - total)
        if len(placed) > 1 and extra > 0:
            add = min(extra / (len(placed) - 1), 9.0)
            gap += add
            extra -= add * (len(placed) - 1)
        top = y0 + max(0.0, min(extra * 0.3, 6.0))
        pos = {}
        for pl in placed:
            bh = pl["h"]
            self._rect(bx0, top, bw, bh, th.tint, ec=accent, lw=0.5, radius=1.8,
                       zorder=2, panel=pr["id"], kind="node")
            # one symbol for every node: a colour chip, never a mini illustration
            # at 5 pt, which reads as a smudge rather than an icon
            dot = Circle((bx0 + 2.2 + gsz / 2, top + bh / 2), gsz * 0.32,
                         facecolor=accent, edgecolor="none", zorder=4)
            self.ax.add_patch(dot)
            self.reg.add("node_dot", dot, panel=pr["id"])
            htext = len(pl["lines"]) * pl["size"] * 1.30
            ty = top + max(1.4, (bh - htext) / 2.0)
            for k, line in enumerate(pl["lines"]):
                self._txt(tx, ty + k * pl["size"] * 1.30 + pl["size"] * 0.92, line,
                          pl["size"], panel=pr["id"],
                          kind="node_label" if k == 0 else "node_label_cont",
                          evidence=pl["nd"].get("evidence"))
            pos[pl["nd"]["id"]] = (bx0, top, top + bh, bx0 + bw)
            top += bh + gap
        lane_x = x + 2.0 + lane / 2.0
        cx = bx0 + bw / 2.0
        for e in edges:
            if e["from"] not in pos or e["to"] not in pos:
                continue
            a, b = pos[e["from"]], pos[e["to"]]
            sign = e.get("sign", "+")
            adjacent = order[e["to"]] == order[e["from"]] + 1
            if adjacent and b[1] >= a[2] - 0.5:
                # straight down the centre line, label in the gap beside the shaft
                self._arrow(cx, a[2] - 0.2, cx, b[1] + 0.2, color=th.muted, sign=sign,
                            panel=pr["id"], label=e.get("label"))
            elif lane and b[1] >= a[2] - 0.5:
                # a skip edge never cuts through the cards in between: it leaves
                # the source on the left lane and re-enters at the target row
                y1, y2 = (a[1] + a[2]) / 2.0, (b[1] + b[2]) / 2.0
                self._line(a[0], y1, lane_x, y1, color=th.muted, lw=0.8, panel=pr["id"])
                self._line(lane_x, y1, lane_x, y2, color=th.muted, lw=0.8, panel=pr["id"])
                self._arrow(lane_x, y2, b[0] + 0.2, y2, color=th.muted, sign=sign,
                            panel=pr["id"])
            elif b[2] <= a[1] + 0.5:
                y1 = (a[1] + a[2]) / 2.0
                y2 = (b[1] + b[2]) / 2.0
                if lane:
                    # orthogonal route: out of the card, along the lane, back in
                    self._line(a[0], y1, lane_x, y1, color=th.muted, lw=0.8,
                               panel=pr["id"])
                    self._line(lane_x, y1, lane_x, y2, color=th.muted, lw=0.8,
                               panel=pr["id"])
                    self._arrow(lane_x, y2, b[0] + 0.2, y2, color=th.muted,
                                sign=sign, panel=pr["id"])
                else:
                    self._arrow(a[3] - 9.0, a[1] + 0.5, b[3] - 9.0, b[2] - 0.5,
                                color=th.muted, sign=sign, panel=pr["id"],
                                label=e.get("label"))

    def _content_results(self, pr, p, accent, y0):
        th = self.theme
        x = pr["x"] + 4.4
        w = pr["w"] - 8.8
        chart = p.get("chart") or {}
        metrics = [m for m in (p.get("metrics") or []) if m.get("value")][:3]
        # a badge and a metric row usually carry the same number; showing both
        # would print it twice and stack two texts in one cell
        badges = [] if metrics else [b for b in (p.get("badges") or []) if b.get("value")][:2]
        badge_h = 11.0 if badges else 0.0
        if badges:
            bw = (w - 2.4 * (len(badges) - 1)) / len(badges)
            for i, b in enumerate(badges):
                bx = x + i * (bw + 2.4)
                self._rect(bx, y0, bw, badge_h - 1.0, th.tint, ec="none", radius=1.4,
                           zorder=2, panel=pr["id"], kind="badge")
                val = str(b.get("value", ""))[:10]
                self._txt(bx + 2.0, y0 + 5.4, val, 6.8, weight="bold", color=accent,
                          panel=pr["id"], kind="badge_value", evidence=b.get("evidence"))
                vw = self._measure(val, 6.8, "bold")
                self._txt(bx + 2.0 + vw + 1.8, y0 + 5.2, str(b.get("label", ""))[:24],
                          5.0, color=th.muted, panel=pr["id"], kind="badge_label")
        y_chart = y0 + (badge_h + 2.0 if badges else 0.0)
        chart_h = pr["y"] + pr["h"] - y_chart - 2.0
        box = {"x": x, "y": y_chart, "w": w, "h": max(chart_h, 26)}
        model = compute_chart(chart, self.material)
        p["_chart_model"] = model
        if not model.get("labels") and metrics:
            self._metrics(pr, metrics, accent, y_chart, th)
        elif not model.get("labels") and p.get("note"):
            # no table, no numbers: the finding itself is the panel, set to fill it
            cap = min(11.4, max(6.8, w / 7.6))
            ladder = [round(cap - 0.5 * k, 2) for k in range(10)]
            self._para_fill(x, y0 + 2.0, w, p["note"], pr["id"], ladder,
                            max(12.0, pr["y"] + pr["h"] - y0 - 6.0),
                            max_lines=12, evidence=p.get("evidence"))
        elif not model.get("labels"):
            self._para(x, y0 + 3, w, "no plottable data was found in this case", 6.0,
                       pr["id"], max_lines=2, color=th.muted)
        else:
            self._chart(box, model, pr, accent)

    def _metrics(self, pr, metrics, accent, y0, th):
        """Numbers reported in the text, presented as values - never as a fake chart.

        One number on a tall panel is set large and sits in the optical centre;
        three numbers keep a compact stack. Neither is stretched to the panel
        floor, which would read as a chart with missing bars.
        """
        x = pr["x"] + 4.4
        w = pr["w"] - 8.8
        avail = pr["y"] + pr["h"] - y0 - 2.0
        n = max(1, len(metrics))
        vs = 18.0 if n == 1 else (14.0 if n == 2 else 12.0)
        block = min(avail, n * (vs * 2.6 + 8.0))
        top0 = y0 + max(0.0, (avail - block) * (0.34 if n == 1 else 0.0))
        cell = block / n
        for i, m in enumerate(metrics):
            top = top0 + i * cell
            if i:
                self._line(x, top, x + w, top, color=th.rule, lw=0.4, panel=pr["id"])
            val = str(m.get("value", ""))[:8]
            self._txt(x, top + vs * 0.78, val, vs, weight="bold",
                      color=accent, panel=pr["id"], kind="metric_value",
                      evidence=m.get("evidence"))
            unit = str(m.get("unit") or "")
            if unit:
                self._txt(x + self._measure(val, vs, "bold") + 1.8,
                          top + vs * 0.74, unit[:8], 6.0, color=accent, panel=pr["id"],
                          kind="metric_unit")
            self._para(x, top + vs * 0.9, w, str(m.get("label", ""))[:40], 6.0, pr["id"],
                       max_lines=2, color=th.muted)

    def _legend_row(self, x, y, w, names):
        """A hand-placed legend: chips and labels stay inside the panel and editable."""
        th = self.theme
        cx = x + 0.5
        size = 5.0
        for i, name in enumerate(names[:4]):
            chip_w = 4.2
            if cx + chip_w + 2.0 + self._measure(name, size) > x + w:
                break
            self._rect(cx, y + 1.6, chip_w, 2.6, th.series[i % len(th.series)],
                       radius=0.5, zorder=4, panel=None, kind="legend_chip")
            self._txt(cx + chip_w + 1.6, y + 4.6, name[:18], size, color=th.muted,
                      panel=None, kind="legend_label")
            cx += chip_w + 3.0 + self._measure(name[:18], size)

    def _chart(self, box, model, pr, accent):
        th = self.theme
        x0, y0, w, h = box["x"], box["y"], box["w"], box["h"]
        labels = list(model["labels"])
        series = model["series"]
        errs = model.get("errors") or []
        multi = len(series) > 1 and bool(series[0].get("name"))
        ylab = model.get("ylabel") or ""
        xlab = model.get("xlabel") or ""
        tick_size = 5.0
        slot = (w - ((11.2 if ylab else 1.2) + 1.0) - 1.2) / (len(labels) + 0.2)
        need_rot = any(self._measure(l, tick_size) > slot * 0.94 for l in labels)
        tick_lines = self._tick_labels(labels, slot * 0.94, tick_size, rotate=need_rot)
        n_tick_lines = max([len(t) for t in tick_lines] or [1])
        pad_l = (11.2 if ylab else 1.2) + 1.0
        if need_rot:
            widest = max([self._measure(l, tick_size) for l in labels] or [0])
            pad_b = (5.0 if xlab else 0.4) + 2.0 + min(26.0, widest * 0.5 + 2.0)
        else:
            pad_b = (5.0 if xlab else 0.4) + 2.6 + n_tick_lines * (tick_size * 1.24)
        pad_t = 4.4 + (5.4 if (model.get("n_label") or "") and not multi else 0.0)
        pad_r = 1.2
        legend_h = 6.2 if multi else 0.0
        if multi:
            self._legend_row(x0, y0 - 0.2, w, [s["name"] for s in series])
            y0 = y0 + legend_h
        ax_x, ax_w = x0 + pad_l, w - pad_l - pad_r
        ax_y, ax_h = y0 + pad_t, h - pad_t - pad_b - legend_h
        if ax_h < 14 or ax_w < 16:
            self.warnings.append("chart area too small in %s" % pr["id"])
            return
        cax = self.fig.add_axes([ax_x / self.W, 1.0 - (ax_y + ax_h) / self.H,
                                 ax_w / self.W, ax_h / self.H])
        cax.set_facecolor("none")
        try:
            cax.set_gid("%s_chart" % pr["id"])
        except Exception:
            pass
        self.reg.add("chart_axes", cax, panel=pr["id"], text="; ".join(labels))

        vals = [v for s in series for v in s["values"] if v is not None]
        vmin = min(vals) if vals else 0.0
        vmax = max(vals) if vals else 1.0
        lo = 0.0 if vmin >= 0 else vmin * 1.1
        hi = vmax * 1.18 if vmax > 0 else 1.0
        if hi <= lo:
            hi = lo + 1.0
        cax.set_ylim(lo, hi)
        cax.set_xlim(-0.55, len(labels) - 0.45)

        n_series = max(1, len(series))
        total_w = 0.68 if n_series > 1 else 0.56
        bw = total_w / n_series
        for si, s in enumerate(series):
            col = th.series[si % len(th.series)]
            xs, ys, es = [], [], []
            for i, v in enumerate(s["values"]):
                if v is None:
                    continue
                xs.append(i - total_w / 2 + bw * (si + 0.5))
                ys.append(v)
                e = errs[si][i] if si < len(errs) and i < len(errs[si]) else None
                es.append(e or 0.0)
            if not xs:
                continue
            bars = cax.bar(xs, ys, width=bw * 0.84, color=col, edgecolor="none",
                           zorder=3, label=(s.get("name") or None),
                           yerr=(es if any(es) else None),
                           error_kw={"elinewidth": 0.55, "capsize": 1.2,
                                     "capthick": 0.55, "ecolor": th.ink})
            for k, b in enumerate(bars):
                try:
                    b.set_gid("%s_bar_%d_%d" % (pr["id"], si, k))
                except Exception:
                    pass
            if len(xs) <= 7:
                for xx, yy, ee in zip(xs, ys, es):
                    top = yy + (ee or 0.0)
                    # the printed number is the aggregate itself; the whisker is
                    # drawn separately, so a reader never mistakes mean+SE for the mean
                    cax.text(xx, top + (hi - lo) * 0.015, self._num_fmt(yy),
                             ha="center", va="bottom", fontsize=5.0, color=th.ink,
                             family=self.family, zorder=6)

        for sp in ("top", "right"):
            cax.spines[sp].set_visible(False)
        for sp in ("left", "bottom"):
            cax.spines[sp].set_linewidth(0.5)
            cax.spines[sp].set_color(th.ink)
        cax.tick_params(axis="both", labelsize=tick_size, width=0.45, length=1.5,
                        colors=th.ink, pad=1.0)
        cax.set_xticks(range(len(labels)))
        cax.set_xticklabels([u"\n".join(t) for t in tick_lines],
                            rotation=(30 if need_rot else 0),
                            ha=("right" if need_rot else "center"), va="top",
                            rotation_mode="anchor", fontsize=tick_size,
                            family=self.family, linespacing=1.05)
        from matplotlib.ticker import FuncFormatter, MaxNLocator
        cax.yaxis.set_major_locator(MaxNLocator(nbins=4))
        cax.yaxis.set_major_formatter(FuncFormatter(self._num_fmt))
        cax.grid(axis="y", color=th.rule, lw=0.35, alpha=0.8, zorder=0)
        cax.set_axisbelow(True)

        if xlab:
            self._txt(ax_x + ax_w / 2, ax_y + ax_h + pad_b - 1.2,
                      xlab[:44], 5.0, ha="center", panel=pr["id"], kind="axis_xlabel")
        if ylab:
            t = self._txt(x0 + 0.4, ax_y + ax_h / 2, ylab[:46], 5.0, ha="center",
                          va="center", panel=pr["id"], kind="axis_ylabel")
            try:
                t.set_rotation(90)
                t.set_rotation_mode("anchor")
            except Exception:
                pass

        nlab = model.get("n_label") or ""
        if nlab:
            # sits in the top margin of the plot area: below the axis it would land
            # on the rotated tick labels and read as part of the axis
            self._txt(ax_x + ax_w, ax_y - 1.4, nlab[:30], 5.0, color=th.muted,
                      ha="right", va="bottom", panel=pr["id"], kind="n_label")


    @staticmethod
    def _num_fmt(v, pos=None):
        try:
            v = float(v)
        except (TypeError, ValueError):
            return ""
        if abs(v) >= 1000:
            return "%d" % int(round(v))
        if abs(v) >= 10:
            return ("%.0f" % v)
        if abs(v) >= 1:
            return ("%.1f" % v).rstrip("0").rstrip(".")
        return ("%.2f" % v).rstrip("0").rstrip(".")

    def _short(self, s, n):
        s = norm_ws(s)
        return s if len(s) <= n else s[:n - 1] + u"\u2026"

    def _tick_labels(self, labels, width_pt, size, rotate=False):
        """Wrap tick text to <=2 lines inside one slot, measured, so ticks never collide."""
        out = []
        if rotate:
            for lab in labels:
                sub = lab if len(lab) <= 22 else lab[:21] + u"\u2026"
                out.append([sub])
            return out
        for lab in labels:
            best = None
            for chars in (28, 18, 12, 8):
                sub = lab if len(lab) <= chars else lab[:chars - 1] + u"\u2026"
                lines, _ = wrap(sub, width_pt, lambda t: self._measure(t, size), em=size,
                                max_lines=2)
                if len(lines) <= 2 and all(self._measure(l, size) <= width_pt for l in lines):
                    best = lines
                    break
            out.append(best or [self._short(lab, 6)])
        return out

    def _content_conclusion(self, pr, p, accent, y0):
        th = self.theme
        x = pr["x"] + 4.4
        w = pr["w"] - 8.8
        st = p.get("statement") or ""
        bot = pr["y"] + pr["h"] - 3.0
        hl = p.get("headline") or {}
        hl_h = 21.0 if hl.get("value") else 0.0
        room = max(10.0, bot - hl_h - y0 - 3.0)
        # a short conclusion on a tall panel should read large, not float small
        cap = min(12.0, max(7.4, w / 7.0))
        ladder = [round(cap - 0.55 * k, 2) for k in range(11)]
        self._para_fill(x, y0, w, st, pr["id"], ladder,
                        room, max_lines=14, evidence=p.get("evidence"))
        if hl.get("value"):
            box_y = bot - hl_h
            self._rect(x, box_y, w, hl_h - 1.0, accent, ec="none", radius=2.0,
                       zorder=2, panel=pr["id"], kind="headline_box")
            self._txt(x + 2.6, box_y + 9.0, str(hl.get("value"))[:10], 11.0,
                      weight="bold", color="#FFFFFF", panel=pr["id"],
                      kind="headline_value", evidence=hl.get("evidence"))
            lab = str(hl.get("label") or "")
            unit = str(hl.get("unit") or "")
            tail = (lab + ((" (" + unit + ")") if unit and unit not in lab else "")) if lab else unit
            if tail:
                self._txt(x + 2.6, box_y + 15.0, tail[:26], 5.2, color="#FFFFFF",
                          panel=pr["id"], kind="headline_label")

    # ------------------------------------------------------------ glyphs
    def _glyph(self, kind, cx, cy, size, color, panel):
        r = size / 2.0
        col = color
        light = self._tint(col, 0.84)
        try:
            if kind == "soil":
                # a soil column read as a column: three horizons in a cut face,
                # with a seedling on top. At 34 pt the bands still separate.
                top = cy + r * 0.62
                bot = cy - r * 0.86
                self._rect(cx - r * 0.72, bot, size * 0.72, top - bot, "#EFE3CE",
                           ec="#B99C74", lw=0.55, radius=0.7, zorder=3,
                           panel=panel, kind="glyph_part")
                bands = [(0.10, 0.62, "#6E5138"), (-0.28, 0.10, "#A9825A"),
                         (-0.86, -0.28, "#D3BB95")]
                for ylo, yhi, col in bands:
                    self._rect(cx - r * 0.66, cy + r * ylo, r * 1.33, r * (yhi - ylo),
                               col, ec="none", radius=0.25, zorder=4,
                               panel=panel, kind="glyph_part")
                # seedling: one stem, two leaves clear of the soil surface
                stem_top = top + r * 0.56
                self._line(cx, top, cx, stem_top, color="#4F7A34", lw=1.0,
                           zorder=5, panel=panel)
                self._leaf(cx, stem_top - r * 0.10, -r * 0.44, r * 0.26,
                           "#6FA044", panel)
                self._leaf(cx, stem_top - r * 0.02, r * 0.44, r * 0.26,
                           "#7FAF50", panel)
            elif kind == "plant":
                self._line(cx, cy + r * 0.95, cx, cy - r * 0.75, color="#4F7A34",
                           lw=1.4, panel=panel)
                for sgn in (-1, 1):
                    self._leaf(cx, cy + r * 0.15, sgn * r * 0.85, r * 0.5, "#6FA044", panel)
                self._line(cx, cy + r * 0.9, cx, cy - r * 0.95, color="#8A7350", lw=0.5,
                           ls=":", panel=panel)
            elif kind == "microbe":
                for dx, dy, a in [(-0.32, 0.12, 22), (0.26, -0.08, -18), (0.02, 0.38, 55)]:
                    e = Ellipse((cx + dx * size, cy + dy * size), size * 0.4, size * 0.18,
                                angle=a, facecolor=light, edgecolor=col, lw=0.55, zorder=4)
                    self.ax.add_patch(e)
                    self.reg.add("glyph_part", e, panel=panel)
                self._flagella(cx, cy, size, col, panel)
            elif kind == "cell":
                e = Ellipse((cx, cy), size * 0.94, size * 0.72, facecolor=light,
                            edgecolor=col, lw=0.7, zorder=4)
                self.ax.add_patch(e)
                self.reg.add("glyph_part", e, panel=panel)
                c = Circle((cx + r * 0.12, cy + r * 0.06), r * 0.26, facecolor=col,
                           edgecolor="none", alpha=0.85, zorder=5)
                self.ax.add_patch(c)
                self.reg.add("glyph_part", c, panel=panel)
            elif kind == "molecule":
                pts = [(cx + r * math.cos(a), cy + r * math.sin(a))
                       for a in [math.pi / 6 + i * math.pi / 3 for i in range(6)]]
                poly = Polygon(pts, closed=True, facecolor=light, edgecolor=col, lw=0.6,
                               zorder=4)
                self.ax.add_patch(poly)
                self.reg.add("glyph_part", poly, panel=panel)
                for a in (math.pi / 6, math.pi * 5 / 6):
                    c = Circle((cx + r * 0.5 * math.cos(a), cy + r * 0.5 * math.sin(a)),
                               r * 0.15, facecolor=col, edgecolor="none", zorder=5)
                    self.ax.add_patch(c)
                    self.reg.add("glyph_part", c, panel=panel)
            elif kind == "device":
                self._rect(cx - r, cy - r * 0.3, size, size * 0.6, light, ec=col,
                           lw=0.6, radius=0.9, panel=panel, kind="glyph_part")
                for i in range(3):
                    self._line(cx - r * 0.5 + i * r * 0.5, cy - r * 0.3,
                               cx - r * 0.5 + i * r * 0.5, cy - r * 0.55,
                               color=col, lw=0.7, panel=panel)
            else:
                self._rect(cx - r * 0.34, cy - r * 0.85, r * 0.68, size * 0.7, light,
                           ec=col, lw=0.6, radius=2.2, panel=panel, kind="glyph_part")
                self._rect(cx - r * 0.29, cy - r * 0.1, r * 0.58, size * 0.4,
                           self._tint(col, 0.5), ec="none", radius=1.4, panel=panel,
                           kind="glyph_part")
        except Exception:
            self._rect(cx - r, cy - r, size, size, light, ec=col, lw=0.6, radius=1.0,
                       panel=panel, kind="glyph_part")

    def _leaf(self, x, y, dx, dy, color, panel):
        pts = [(x, y), (x + dx * 0.55, y + dy * 0.9), (x + dx, y + dy * 0.1),
               (x + dx * 0.45, y - dy * 0.55)]
        p = Polygon(pts, closed=True, facecolor=color, edgecolor="none", alpha=0.92,
                    zorder=4)
        self.ax.add_patch(p)
        self.reg.add("glyph_part", p, panel=panel)

    def _flagella(self, cx, cy, size, color, panel):
        xs, ys = [], []
        for i in range(12):
            t = i / 11.0
            xs.append(cx - size * 0.12 + t * size * 0.5)
            ys.append(cy - size * 0.22 + math.sin(t * 6.2) * size * 0.045)
        ln = Line2D(xs, ys, color=color, lw=0.45, zorder=4)
        self.ax.add_artist(ln)
        self.reg.add("glyph_part", ln, panel=panel)

    def _tint(self, hex_color, amount):
        h = (hex_color or "#0072B2").lstrip("#")
        if len(h) != 6:
            return "#E8F0F4"
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        r = int(r + (255 - r) * amount)
        g = int(g + (255 - g) * amount)
        b = int(b + (255 - b) * amount)
        return "#%02X%02X%02X" % (r, g, b)

    # ------------------------------------------------------------ footer
    def _footer(self):
        th = self.theme
        L = self.layout
        srcs = self.plan.get("sources") or []
        bits = ["[%s] %s" % (s.get("id"), s.get("file")) for s in srcs[:4]]
        if bits:
            self._txt(L["m"], L["footer1"], ("Sources: " + "  \u00b7  ".join(bits))[:150],
                      5.0, color=th.muted, kind="source_line")
        dpi = self.dpi
        note = u"Editable vector source: figure.svg (named, text stays text) \u00b7 %d\u00d7%d px @ %d dpi \u00b7 plan v%s" % (
            int(round(self.W * dpi / 72.0)), int(round(self.H * dpi / 72.0)), dpi,
            self.plan.get("meta", {}).get("version", "1"))
        self._txt(L["m"], L["footer2"], note, 5.0, color=th.muted, kind="export_note")

    # ------------------------------------------------------------ run
    def build(self, outdir):
        if not HAVE_MPL:
            raise RuntimeError("matplotlib is not available in this environment")
        ensure_dir(outdir)
        self.fig = plt.figure(figsize=(self.W / 72.0, self.H / 72.0), dpi=self.dpi)
        self.fig.patch.set_facecolor(self.theme.page_bg)
        self.ax = self.fig.add_axes([0, 0, 1, 1])
        self.ax.set_xlim(0, self.W)
        self.ax.set_ylim(self.H, 0)
        self.ax.axis("off")
        tb = self._title_block()
        self.layout = self._layout(tb)
        self._chrome(tb)
        for i, (pr, p) in enumerate(zip(self.layout["panels"], self.plan["panels"])):
            accent = self.theme.accent.get(p["role"], self.theme.ink)
            self._panel_frame(pr, accent)
            y0 = self._panel_header(pr, accent, i + 1, p)
            role = p["role"]
            if role == "problem":
                self._content_problem(pr, p, accent, y0)
            elif role == "method":
                self._content_method(pr, p, accent, y0)
            elif role == "mechanism":
                self._content_mechanism(pr, p, accent, y0)
            elif role == "results":
                self._content_results(pr, p, accent, y0)
            elif role == "conclusion":
                self._content_conclusion(pr, p, accent, y0)
        self._footer()
        return self.fig

    def save(self, outdir, stem="figure"):
        paths = {}
        # every timestamp is pinned to None: a PDF that carries "now" can never be
        # reproduced byte for byte, and reproducibility is part of the contract
        meta = {"Date": None, "CreationDate": None, "ModDate": None,
                "Creator": "graphical-abstract-skill", "Producer": "matplotlib",
                "Title": (self.plan.get("meta", {}).get("title") or "")[:120]}
        svg_path = os.path.join(outdir, stem + ".svg")
        pdf_path = os.path.join(outdir, stem + ".pdf")
        png_path = os.path.join(outdir, stem + ".png")
        rc = matplotlib.rcParams
        old = {k: rc.get(k) for k in ("svg.fonttype", "pdf.fonttype", "ps.fonttype",
                                      "svg.hashsalt", "pdf.compression")}
        try:
            rc["svg.fonttype"] = "none"   # text stays <text>, not outlines
            rc["pdf.fonttype"] = 42       # embed TrueType, text stays editable/selectable
            rc["ps.fonttype"] = 42
            rc["svg.hashsalt"] = "graphical-abstract"
            rc["pdf.compression"] = 6
            # each writer accepts a different metadata vocabulary
            self.fig.savefig(svg_path, format="svg",
                             metadata={"Date": None,
                                       "Creator": meta["Creator"],
                                       "Title": meta["Title"]},
                             facecolor=self.theme.page_bg)
            self.fig.savefig(pdf_path, format="pdf", metadata=meta,
                             facecolor=self.theme.page_bg)
            self.fig.savefig(png_path, format="png", dpi=self.dpi,
                             facecolor=self.theme.page_bg)
        finally:
            for k, v in old.items():
                if v is not None:
                    rc[k] = v
        paths["svg"] = svg_path
        paths["pdf"] = pdf_path
        paths["png"] = png_path
        return paths

    def elements(self):
        return self.reg.measure(self.fig)

    def close(self):
        try:
            plt.close(self.fig)
        except Exception:
            pass


def grayscale_copy(png_path, out_path):
    try:
        from PIL import Image
        with Image.open(png_path) as im:
            im.convert("L").save(out_path)
        return True
    except Exception:
        return False


def luminance(hex_color):
    h = (hex_color or "#000000").lstrip("#")
    if len(h) != 6:
        return 0.0
    r, g, b = (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))

    def f(c):
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def simulate(hex_color, kind="deuteranopia"):
    h = (hex_color or "#000000").lstrip("#")
    if len(h) != 6:
        return hex_color
    r, g, b = (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    if kind == "deuteranopia":
        r2, g2, b2 = 0.625 * r + 0.375 * g, 0.700 * r + 0.300 * g, 0.300 * g + 0.700 * b
    elif kind == "protanopia":
        r2, g2, b2 = 0.567 * r + 0.433 * g, 0.558 * r + 0.442 * g, 0.242 * g + 0.758 * b
    else:
        r2, g2, b2 = r, g, b
    return "#%02X%02X%02X" % tuple(max(0, min(255, int(round(c * 255))))
                                   for c in (r2, g2, b2))


def color_distance(hex_a, hex_b):
    def lab(hh):
        hh = (hh or "#000000").lstrip("#")
        r, g, b = (int(hh[i:i + 2], 16) / 255.0 for i in (0, 2, 4))

        def inv(c):
            return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
        r, g, b = inv(r), inv(g), inv(b)
        x = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047
        y = 0.2126 * r + 0.7152 * g + 0.0722 * b
        z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883

        def f(t):
            return t ** (1 / 3.0) if t > 0.008856 else 7.787 * t + 16 / 116.0
        fx, fy, fz = f(x), f(y), f(z)
        return (116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz))
    l1, l2 = lab(hex_a), lab(hex_b)
    return math.sqrt(sum((a - b) ** 2 for a, b in zip(l1, l2)))
