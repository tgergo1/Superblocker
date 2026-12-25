# Paper

`superblocks-budapest.tex` is the scientific paper on the Budapest superblock plan: how the tool designs whole neighbourhoods, how the result compares with two schemes that districts have built, and what the traffic model can and cannot say. `superblocks-budapest.pdf` is the compiled copy.

All numbers come from the December 2026 run described in `../research/december-2026-runs.md`. When the plan is rerun, update the paper from that one run and never mix runs.

- Rebuild with `latexmk -pdf superblocks-budapest.tex` (needs TeX Live with the latex-extra and science packages).
- Redraw the maps with `python figures.py --plan <plan.pkl> --divisions <plan.geojson>` (needs matplotlib; `propose_divisions.py --apply` writes both files).
- `figures/plan-book-sheet.pdf` is one page of the plan book (`../plan-book`), copied by hand.
