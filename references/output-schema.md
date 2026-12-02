# Output schema

Two files describe the work: `plan.json` (what to draw) and `result.json` (what happened).
Schemas: `ga-plan/1.0`, `graphical-abstract-result/1.2`.

## plan.json

```jsonc
{
  "schema": "ga-plan/1.0",
  "case_id": "demo-csv-001",
  "language": "en",                  // "en" | "zh" — drives headings, labels, font choice
  "canvas": {"width_pt": 432.0, "height_pt": 252.0, "dpi": 300},
  "meta": {"title": "...", "subtitle": "...", "kicker": "", "version": "v1"},
  "panels": [
    {"id": "P1", "role": "problem", "header": "PROBLEM",
     "question": "...", "bullets": ["..."], "glyph": "soil",
     "stats": [{"label": "observations", "value": "850", "evidence": ["E02"]}],
     "evidence": ["E01"]},

    {"id": "P2", "role": "method", "header": "APPROACH",
     "steps": [{"label": "Extracted studies", "detail": "...", "evidence": ["E07"]}]},

    // alternative for P2 when a pathway caption is available
    {"id": "P2", "role": "mechanism", "header": "MECHANISM",
     "nodes": [{"id": "N1", "label": "...", "glyph": "microbe", "evidence": ["E11"]}],
     "edges": [{"from": "N1", "to": "N2", "sign": "+", "label": "increases",
                "evidence": ["E11"]}]},

    {"id": "P3", "role": "results", "header": "KEY RESULT",
     "chart": {"type": "grouped_bar",
               "data": {"file": "c_stock.csv", "x": "species", "y": "c_stock",
                        "group": "mycorrhiza", "agg": "mean", "err": null},
               "xlabel": "Species group", "ylabel": "C stock", "unit": "",
               "rationale": "categorical comparison computed from c_stock.csv"},
     "metrics": [], "badges": [], "note": ""},

    {"id": "P4", "role": "conclusion", "header": "CONCLUSION",
     "statement": "...",
     "headline": {"value": "61", "unit": "", "label": "C stock·Broadleaf·AM",
                  "evidence": []},
     "evidence": ["E05"]}
  ],
  "legend": {"items": []},
  "footnotes": [],
  "sources": [{"id": "S1", "file": "paper.pdf", "sha256": "4f2a…", "kind": "pdf"}],
  "provenance_note": "...",
  "input_fingerprint": "…"           // guards against reusing a plan for another input
}
```

Rules: no coordinates anywhere. `role` must be one of `problem | method | mechanism | results |
conclusion`, and `problem`, `results`, `conclusion` are mandatory. Evidence ids in `evidence`,
`stats[].evidence`, `steps[].evidence`, `nodes/edges[].evidence` and `chart.values[].evidence` must
resolve in `evidence.json`, otherwise the plan is rejected.

Chart `type`: `bar` (from `data`), `grouped_bar`, `line`, or `values` (explicit `values` array of
`{label, value, evidence}` quoted from prose). Aggregates: `mean | sum | median | count | min | max`.

## result.json

| field | content |
| --- | --- |
| `schema` | `graphical-abstract-result/1.2` |
| `case_id` | echoed from `case.json` (or `case` when absent) |
| `status` | `OK` — every check passed, nothing trimmed<br>`PARTIAL` — delivered, but something was trimmed/assumed or a check warned<br>`UNDETERMINABLE` — the input carries no readable text; the skill refuses to invent<br>`FAILED` — an exception; `status_reason` holds the error |
| `status_reason` | human sentence explaining a non-`OK` status |
| `summary` | title, panel count, role order |
| `figure` | `title`, `subtitle`, `language`, `canvas`, `reading_order`, and `chart` (`type`, `labels`, `series`, `unit`, `provenance`) |
| `artifacts` | each delivered file with `bytes` and `sha256` |
| `editable_source` | `format`, `layer_note`, per-layer `first_element_id`, `text_is_live_text`, `element_count` |
| `exports` | PDF (page size in pt, `vector: true`), PNG (`dpi`, `pixels`), greyscale preview |
| `sources` | input files with their sha256 |
| `element_sources` | element id → evidence id → file, locator, page, verbatim quote, bbox in pt |
| `checks` | `summary {total, passed, failed, warned, ready}` and `items[]` with measured `detail` |
| `uncertainty` | `ambiguities`, `missing`, `assumptions`, `gaps`, `human_review` |
| `change_log` | ordered list of automatic decisions that changed the source text |
| `reproducibility` | `runs`, `sha256` per format for each run, `identical{}`, `structure_stable` |
| `contract_compliance` | `declared` (did the case ship an `output_contract`?) and the note explaining which contract was used |
| `reviewer_guide` | the four steps a human should follow to accept or reject the figure |
| `skill` | `{name, version}` |

### chart provenance (inside `figure.chart.provenance`)

```jsonc
{"mode": "computed", "file": "c_stock.csv", "file_sha256": "d1dc…",
 "rows_used": 40, "rows_total": 40,
 "x": "species", "y": "c_stock", "group": "mycorrhiza",
 "agg": "mean", "error": "se",
 "formula": "mean of 'c_stock' per 'species' grouped by 'mycorrhiza'",
 "extracted": [{"label": "Broadleaf", "series": ["AM", "ECM"], "values": [61.91, 53.27]}]}
```

`mode` is `computed` when the numbers came from the data file, `reported_values` when they were quoted
from prose (the panel then prints *quoted, not recomputed*).

## result.md

The same content in one readable page: status, what the figure says panel by panel, the chart's
provenance, the uncertainty list, and where each artefact is. This is the file a reviewer reads first.
