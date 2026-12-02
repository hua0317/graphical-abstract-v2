# Evidence digest

Inputs (sha256, first 12): c_stock.csv:0197e56e5d64; case.json:85ed23d9e54b; paper.md:c5da7a9e850c; task.md:2523edecec93
Language: en | evidence items: 16

## question/claim
- [E01] paper.md (p.1): Tree species and mycorrhizal association control topsoil carbon storage in temperate forests
- [E02] paper.md (p.1): Tree species selection is a central decision in forest management, yet whether broadleaved stands store more topsoil carbon than coniferous stands across soil depths remains unresolved.
- [E03] paper.md (p.1): We synthesised 48 plots from a temperate forest inventory and quantified how species group and mycorrhizal association affect topsoil carbon stock.
- [E04] paper.md (p.1): The difference persisted when the forest floor was excluded, which indicates a mineral-soil rather than a litter-driven effect.

## structure
- [E05] paper.md (p.1): ABSTRACT. ABSTRACT Tree species selection is a central decision in forest management, yet whether broadleaved stands store more topsoil carbon than coniferous stands across soil depths remains unresolved. We synthesised 48 plots from a temperate forest inventory and quantified how species group and…
- [E06] paper.md (p.1): 1 MATERIALS AND METHODS. 1 MATERIALS AND METHODS We compiled plot-level measurements from 48 inventory plots. We extracted topsoil carbon stock, stand age and mycorrhizal association for each plot. We compared species groups with a linear model that included mycorrhizal association as a grouping…
- [E07] paper.md (p.1): 2 RESULTS. 2 RESULTS Broadleaved stands stored 61.9 units of topsoil carbon on average, against 44.4 units in coniferous stands. Within broadleaved stands, arbuscular mycorrhizal plots stored 61.9 units and ectomycorrhizal plots 53.3 units. 3 CONCLUSION Species selection shifts topsoil carbon…
- [E08] paper.md (p.1): 3 CONCLUSION. 3 CONCLUSION Species selection shifts topsoil carbon storage by roughly one fifth, which is large enough to matter for management but small enough that it cannot substitute for emission reduction.

## numbers with units
- [E09] paper.md (p.1): We synthesised 48 plots from a temperate forest inventory and quantified how species group and mycorrhizal association affect topsoil carbon stock.

## data files
- [E10] c_stock.csv : c_stock.csv: 48 rows x 5 cols; columns: species_group(cat), mycorrhiza(cat), plot_id(cat), c_stock(num), se(num)

## task requirements
- [E11] paper.md : ABSTRACT Tree species selection is a central decision in forest management, yet whether broadleaved stands store more topsoil carbon than coniferous stands across soil depths remains unresolved. We synthesised 48 plots from a temperate forest inventory and quantified how species group and…
- [E12] paper.md : 1 MATERIALS AND METHODS We compiled plot-level measurements from 48 inventory plots. We extracted topsoil carbon stock, stand age and mycorrhizal association for each plot. We compared species groups with a linear model that included mycorrhizal association as a grouping factor.
- [E13] paper.md : 2 RESULTS Broadleaved stands stored 61.9 units of topsoil carbon on average, against 44.4 units in coniferous stands. Within broadleaved stands, arbuscular mycorrhizal plots stored 61.9 units and ectomycorrhizal plots 53.3 units.
- [E14] task.md : Panels: research question, approach, key result chart, conclusion.
- [E15] task.md : Use the supplied c_stock.csv for the results panel; read the manuscript in paper.md. # Graphical abstract workorder Make one page that reads problem -> approach -> key result -> conclusion.
- [E16] task.md : The results panel must be computed from c_stock.csv (do not retype its numbers).

## entity candidates
- Broadleaved(5); Tree(4); Species(2); Within(2); Graphical(1); Make(1); Panels(1); Use(1)

## data columns
- c_stock.csv: 48 rows
    - species_group, cat, levels=Broadleaf/Conifer
    - mycorrhiza, cat, levels=AM/ECM
    - plot_id, cat, levels=P01/P02/P03/P04/P05/P06
    - c_stock, num, mean=49.1
    - se, num, mean=3.18
