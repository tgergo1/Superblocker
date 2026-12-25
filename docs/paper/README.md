# Paper

*[Magyar változat](README.hu.md)*

`superblocks-budapest.tex` is the scientific paper on the Budapest superblock plan: how the tool designs whole neighbourhoods, how the result compares with two schemes that districts have built, and what the traffic model can and cannot say. `superblocks-budapest.pdf` is the compiled copy. `szuperblokkok-budapest.tex` and its PDF are the same paper in Hungarian; change both together.

All numbers come from the December 2026 run described in `../research/december-2026-runs.md`. When the plan is rerun, update the paper from that one run and never mix runs.

- Rebuild with `latexmk -pdf superblocks-budapest.tex szuperblokkok-budapest.tex` (needs TeX Live with the latex-extra and science packages, and lang-european for Hungarian).
- Redraw the maps with `python figures.py --plan <plan.pkl> --divisions <plan.geojson>` (needs matplotlib; `propose_divisions.py --apply` writes both files). `--language hu` draws the Hungarian ones into `figures/hu/`.
- `figures/plan-book-sheet.pdf` is one page of the plan book (`../plan-book`), copied by hand; `figures/hu/plan-book-sheet.pdf` is the same page of the Hungarian book.
