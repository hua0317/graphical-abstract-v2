# Design rules

The renderer owns geometry; the plan owns words. This file is the contract between them.

## 1. Panel grammar

Four panels, fixed reading order, fixed roles. Width ratios are `[0.205, 0.252, 0.325, 0.218]` of the
content width: the problem is a narrow column of prose, the result panel is the widest because it holds
the chart, the conclusion is narrow because it is one sentence plus one number.

| role | carries | does not carry |
| --- | --- | --- |
| `problem` | a glyph, one gap/question statement, ≤2 scope bullets, ≤2 scope stats | methods, results |
| `method` | 1–4 numbered steps, each with a short label and ≤140 characters of detail | citations |
| `mechanism` | ≤5 nodes and ≤6 signed edges (activation `→`, inhibition `⊣`) read from a pathway caption | invented pathways |
| `results` | a chart computed from the case data (or value/label rows when no honest chart exists) | prose |
| `conclusion` | one statement, plus one headline number tied to the figure's own chart | recommendations the paper did not make |

A `mechanism` panel replaces `method` when the source carries a pathway figure caption with extractable
relations; otherwise the panel is `method`. Never both.

## 2. Typography ladder

| element | size (pt) | weight |
| --- | --- | --- |
| figure title | 13.6 → floor 9.6, max 2 lines | bold |
| subtitle | 6.1 | regular, muted |
| panel header | 6.1 caps | bold |
| problem statement | ≤9.2, filled to panel height | regular |
| step label | 7.2 → 6.0 | bold |
| step detail | 6.2 → 5.0 | regular, muted |
| chart tick / axis | 5.0 | regular |
| footnote | 4.9 | regular, muted |

Rules:

- **5 pt is a hard floor** at the delivered canvas (432 × 252 pt for a 1800 × 1050 px / 300 dpi figure).
  `min_font_size` fails the build if anything goes below 4.95 pt.
- The title is always the largest type on the page. Body type is capped at `min(9.2, panel_width/9)`.
- Fill, don't float: a panel with little text sets it larger (`_fit_block` walks a size ladder) instead
  of leaving a small block in white space.
- Shrink before truncate. The ladder steps down to the floor, re-wraps at the floor so the measured and
  drawn text agree, and only then truncates — recording `{panel, text, reason}` in `result.json`.
- CJK wraps per character, Latin per word. A closing mark (`。，、；：！？`) is hung into the margin
  rather than orphaned onto its own line.

## 3. Colour

Okabe–Ito series colours, at most 7, assigned in order: `#0072B2 #E69F00 #009E73 #D55E00 #CC79A7
#56B4E9 #999999`. Role accents: problem `#0072B2`, method/mechanism `#009E73`, results `#D55E00`,
conclusion `#7A4E9E`. Ink `#1B1B1B`, muted `#5C6B73`, rule `#CBD5DB`.

Two machine checks guard the palette: minimum CIE76 distance ≥ 20 under normal vision and under
simulated deuteranopia/protanopia, and minimum greyscale luminance distance ≥ 5. Colour is never the
only carrier of meaning: series are also labelled in a legend row drawn inside the results panel, and
every export ships `figure_gray.png`.

## 4. Charts

Allowed only when the case supplies a data table with a categorical column (2–10 levels) and a numeric
column (≥3 values). Then:

- `mean` per group by default; `sd`/`se`/`ci95` whiskers when a group holds ≥2 rows (replicates);
- a second categorical column with ≤4 levels turns it into a grouped bar with a legend;
- the exact formula, the column names, the rows used and the extracted values are recorded under
  `figure.chart.provenance` and again in `provenance.json`.

Refusals, in order:

1. units that do not match across series → no chart (value/label rows instead);
2. counts (observations, articles, sites) mixed with effect sizes → counts are moved to the scope line,
   not put on the same axis;
3. numbers only found in prose → bars are allowed but the panel prints *quoted, not recomputed* and each
   bar carries its evidence id.

Bar-top labels print the aggregate itself. The whisker is drawn separately, so `mean + SE` can never be
misread as the mean.

## 5. Spacing and alignment

- Canvas margins `max(7, W*0.023)`; panel gutter 4.2 pt; panel padding 4.4 pt left/right, 3.0 pt bottom.
- Title block, panel frames, footer share one left margin. The footer carries sources with sha256 and
  the export fingerprint (`WxH px @ dpi · plan vN`).
- Nothing is centered by eye: the layout table is computed once, written to `work/layout.json`, and
  every element is registered with its bbox so the checks can prove it sits inside its panel.

## 6. What a reviewer may safely change

`plan.json` is editable. Text can be rewritten, steps added or removed, chart columns swapped, the
canvas resized. Re-running `build --plan plan.json` re-derives the geometry; if the new text no longer
fits, the result says so instead of overlapping. Coordinates are never hand-edited — that is what makes
the figure reproducible.
