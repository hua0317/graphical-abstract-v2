---
name: graphical-abstract
description: Build a publication-quality graphical abstract (graphical summary / TOC figure) from a paper PDF, a manuscript draft, and/or the paper's own data table, and deliver an editable SVG + vector PDF + 300 dpi PNG. Use when asked to draw or design a graphical abstract, table-of-contents figure, visual abstract, 图文摘要, 图形摘要, or to turn a paper into a four-panel summary figure, especially when every number in the figure must be traceable to the source and the artwork must stay editable.
---

# Graphical Abstract

Turn one paper into one four-panel graphical abstract: **problem → approach → key result → conclusion**.
Everything drawn comes from the supplied material, every number is either recomputed from the case's own
data file or quoted with an evidence id, and the deliverable is an editable vector figure rather than a
picture of one.

## When to use this skill

Use it when the task is "draw the graphical abstract / TOC figure / visual abstract for this paper", or
when a figure must be produced from a manuscript plus its data and stay editable. Typical inputs:

- a published paper or preprint as PDF (text layer, not a scan),
- a manuscript draft as PDF / DOCX / TXT / Markdown,
- the paper's data table as CSV / TSV / XLSX,
- an optional `case.json` / `task.md` brief with the canvas size, language, and stated requirements.

Do **not** use it to redraw a specific published figure (that is figure reproduction), to draw a
schematic that is not backed by the supplied text, or on scanned PDFs with no text layer (see
`references/anomaly-matrix.md` — the skill reports `UNDETERMINABLE` instead of inventing content).

## Run it

```bash
python scripts/ga.py run --input <case_dir> --work <work_dir> --out <out_dir>
```

The command is the whole workflow: probe environment → extract material → build evidence store →
compose plan → render → verify by re-rendering → run export checks → write provenance and result.

Typical call inside the grading harness:

```bash
python /skills/weekly-skill/scripts/ga.py run --input /input --work /app/work --out /app/output
```

Useful sub-commands:

| command | what it does |
| --- | --- |
| `run` | full pipeline, writes the deliverable set (see below) |
| `extract` | only ingest + evidence store, prints what was read |
| `plan` | only compose and lint the plan, no rendering |
| `build --plan FILE` | render a hand-edited plan (the reviewer's edit path) |
| `verify` | re-render from the saved plan and print a byte-hash comparison |
| `inspect` | print the layout table, panel boxes and text fits |
| `env` | print the environment probe (tools, fonts, capabilities) |
| `demo` | run the bundled example end to end |

## What it writes

Into `--out`:

| file | purpose |
| --- | --- |
| `figure.svg` | editable, layered, live text (`svg.fonttype=none`), stable element ids |
| `figure.pdf` | vector, TrueType embedded (`pdf.fonttype=42`), text selectable |
| `figure.png` | 300 dpi raster at the requested canvas |
| `figure_gray.png` | greyscale preview (print / colour-blind sanity check) |
| `plan.json` | the declarative layout: text, roles, evidence ids, chart spec — no coordinates |
| `evidence.json` | the evidence store every claim resolves to (`E01…`, file + page + verbatim quote) |
| `provenance.json` | element → evidence → file/locator/quote/bbox, plus the chart's row range and formula |
| `checks.json` | machine checks and their measured values |
| `digest.md` | the bounded briefing the plan was composed from |
| `change_log.md` | every automatic decision that altered the source text |
| `result.json` | the machine-readable result, including `case_id` and the output contract |
| `result.md` | the same result for a human reviewer |

Into `--work`: `env.json`, `material.json`, `pages/*.txt` (the exact text that was read), `plan.json`,
`evidence.json`, `checks.json`, `_repro_base/` (the first render kept for the determinism comparison).

## The design rules it enforces

1. **Four panels, one reading order.** Problem, approach (or mechanism), key result, conclusion. The
   plan declares roles, not positions; the renderer owns geometry.
2. **Evidence or nothing.** Every sentence in a panel carries an evidence id that resolves to
   `file + page + verbatim quote`. Text with no anchor is dropped rather than plausified.
3. **Numbers are computed, not retyped.** If the case ships a data table, bar heights are recomputed
   from it (`mean` per group, `SE` when replicates exist) and the formula, row range and row count are
   recorded. Numbers quoted from prose are labelled *quoted, not recomputed*.
4. **Editable is a hard requirement.** SVG text stays `<text>`, no text is converted to paths, no
   raster is embedded, every element carries a stable id (`P3_bar_0_1`, `P1_question`, …).
5. **Legibility floor.** No text below 5 pt at the delivered canvas; the typesetter shrinks, re-wraps
   and only then truncates — and every truncation is recorded in `result.json`.
6. **Colour-blind and greyscale safe.** Okabe–Ito series colours, never more than the palette's
   distance threshold apart, plus a greyscale preview and a deuteranopia/protanopia simulation.
7. **Fonts are embedded, CJK never becomes tofu.** The probe picks a CJK family that ships a real bold
   face; if no CJK font exists the labels fall back to English and the substitution is recorded.

## Contract

`result.json` follows `graphical-abstract-result/1.2` and always contains `case_id`, `status`
(`OK` / `PARTIAL` / `UNDETERMINABLE` / `FAILED`), `status_reason`, `artifacts` (with sha256), `figure`,
`checks`, `uncertainty`, `change_log`, `reproducibility` and `contract_compliance`.
Field-by-field reference: `references/output-schema.md`.

## Honesty rules

- `status` is `PARTIAL` whenever anything was trimmed, replaced or assumed; the reason string names it.
- `uncertainty` separates *ambiguities* (the source is unclear), *missing* (the case lacks an input),
  *assumptions* (what the skill decided on its own) and *gaps* (what the figure does not cover).
- `change_log.md` lists each automatic edit: title shortened at a clause boundary, connective removed,
  step detail clipped, font substituted, language fallen back.
- A figure is never "improved" by inventing a comparison the paper did not make. When the data cannot
  support a chart, the panel shows value/label rows instead.

## Reading order for a human reviewer

1. `result.md` — the one-page summary: status, what the figure says, what was uncertain.
2. `figure.png` — the artefact itself.
3. `figure.svg` — open it in Illustrator/Inkscape/Figma; text is editable and grouped by panel.
4. `plan.json` — change wording, re-run `build --plan`, get a new figure with the same geometry.
5. `checks.json` — the measured numbers behind every "passed".

## References

| file | content |
| --- | --- |
| `references/design-rules.md` | panel grammar, typography ladder, palette, spacing |
| `references/output-schema.md` | every field of `result.json` and `plan.json` |
| `references/anomaly-matrix.md` | input defect → detected signal → behaviour → what the result says |
| `references/qa-protocol.md` | the 23 export checks, thresholds, and how to re-run them by hand |

## Environment

Python 3.9+ (3.11 tested) with `matplotlib`, `numpy`, `pymupdf`/`pypdf`, `Pillow`, `openpyxl`
(optional), and `poppler-utils` (`pdftotext`, `pdffonts`, `pdfinfo`) for the PDF round-trip check.
Missing optional pieces degrade the *checks*, never the figure. See `environment/resources.yaml`.
