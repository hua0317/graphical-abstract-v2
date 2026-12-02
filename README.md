# graphical-abstract

A deterministic, evidence-first builder for graphical abstracts. Input: a paper (PDF/DOCX/TXT/MD)
and/or its data table. Output: an editable four-panel figure as SVG + vector PDF + 300 dpi PNG,
with every claim traceable to a file, a page and a verbatim quote.

```
problem  →  approach / mechanism  →  key result  →  conclusion
```

## Why it exists

Most "AI figure" pipelines paint a picture. A painted figure cannot be corrected, cannot be re-used at
another size, and cannot be audited. This skill inverts the flow:

1. read the source into an **evidence store** (id, file, page, quote, sha256);
2. compose a **declarative plan** (roles, text, evidence ids, chart spec — no coordinates);
3. render it with a **deterministic typesetter** that measures every string;
4. **verify** by rendering twice and comparing hashes, then run 23 export checks;
5. ship `result.json` that says what was assumed, trimmed and left out.

The reviewer edits `plan.json` and re-runs `build`; the geometry follows the words.

## Install

```bash
pip install -r requirements.txt        # matplotlib numpy pymupdf pypdf pillow openpyxl
# optional but recommended (PDF text round-trip, font embedding proof):
#   poppler-utils: pdftotext pdffonts pdfinfo
```

Nothing else is required. The skill degrades: a missing `openpyxl` only disables XLSX input, a missing
`pdftotext` only disables one check.

## Run

```bash
python scripts/ga.py run --input examples/case_demo --work /tmp/ga_work --out /tmp/ga_out
```

```bash
python scripts/ga.py run --input /input --work /app/work --out /app/output   # harness form
```

Outputs (in `--out`): `figure.svg`, `figure.pdf`, `figure.png`, `figure_gray.png`, `plan.json`,
`evidence.json`, `provenance.json`, `checks.json`, `digest.md`, `change_log.md`, `result.json`,
`result.md`.

## Layout of the repository

```
SKILL.md                     entry point: when to use, contract, honesty rules
README.md                    this file
scripts/ga.py                CLI and pipeline (run/build/inspect/extract/plan/env/demo/verify)
scripts/ga_env.py            environment probe: tools, python modules, font choice
scripts/ga_ingest.py         file inventory, PDF/table/text ingestion, title/abstract/section/caption
scripts/ga_evidence.py       evidence store, relations, bounded digest
scripts/ga_plan.py           declarative plan composition, lint, repair
scripts/ga_chart.py          chart computation with provenance (mean/sum/median + sd/se/ci95)
scripts/ga_render.py         deterministic typesetter and renderer (theme, fit, glyphs, panels)
scripts/ga_checks.py         23 export checks with measured values
scripts/ga_result.py         result.json / result.md assembly
scripts/ga_util.py           text utilities: normalise, de-hyphenate, wrap, sentences, numbers
resources/palette.json       Okabe–Ito series colours and role accents
references/                  design rules, output schema, anomaly matrix, QA protocol
examples/case_demo/          a runnable example input
examples/expected/           the artefacts that input produces (compare against your run)
environment/resources.yaml   runtime requirements
```

## Verify a delivered figure

```bash
python scripts/ga.py verify --work <work>        # --input is recovered from work/material.json
# -> {"identical": {"svg": true, "pdf": true, "png": true}, "stable": true}
```

## Determinism

Two runs on the same input produce byte-identical `figure.svg` / `figure.pdf` / `figure.png`.
`svg.hashsalt` and document metadata (`Date: None`) are pinned, ids are assigned in draw order, and no
random sampling is used. `run` renders twice (once into `work/_repro_base`) and compares sha256; the
outcome is recorded in `result.json` under `reproducibility`.

## Design decisions worth knowing

- **Plan, not canvas.** `plan.json` has no coordinates. The renderer derives them, so a longer sentence
  reflows the panel instead of overlapping its neighbour.
- **Measure, then draw.** Every string is measured with the same font and DPI used for export; the
  typesetter shrinks to a 5 pt floor, re-wraps at the floor, and only then truncates — the truncation is
  written into `result.json` rather than left invisible.
- **No fake charts.** Chart bars come from the case's data file. Numbers found in prose are drawn as
  value/label rows, or as a bar chart explicitly labelled *quoted, not recomputed*. Mixing units on one
  axis is refused.
- **CJK first-class.** The probe prefers a CJK family with a genuine bold face; wrap is per-character
  for CJK, per-word for Latin; line-leading punctuation is hung into the margin instead of orphaned.

## Licence of the example

`examples/case_demo` is synthetic (generated for this repository) and may be reused freely.
