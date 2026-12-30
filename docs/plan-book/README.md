# Plan book

*[Magyar változat](README.hu.md)*

The whole plan at street level: a sheet for every neighbourhood that needs closures, with a map, a close-up of each closure, and a table that gives its street, the two corners it lies between, type, cost and what it stops. A chapter per district lists its neighbourhoods, also the calm ones. In front stand the totals by district and a building order for the whole city, at the back an index of streets.

- [budapest-plan-book.pdf](budapest-plan-book.pdf), 763 pages, English
- [budapest-tervkonyv.pdf](budapest-tervkonyv.pdf), 763 pages, Hungarian
- Every closure and neighbourhood as a spreadsheet: [English](budapest-plan-closures.xlsx), [Hungarian](budapest-lezarasok.xlsx)

Each PDF is 19 MB; if GitHub does not show it, download it. The closures and neighbourhoods are also in `../research/runs-2026-12/plan/`, as CSV tables and map layers.

## Make it again

Run in `backend/`, after steps 1 to 6 of `../research/december-2026-runs.md`:

```bash
pip install reportlab pyarrow openpyxl
python scripts/fetch_open_data.py --bbox 18.925,47.350,19.335,47.613 --out data/budapest \
    --buildings --skip population,places,turns,roads,use,gtfs,no2
python scripts/describe_plan.py runs/plan.pkl --roads data/budapest/roads.json \
    --sites runs/sites.csv --out runs/plan-book
python ../docs/plan-book/make_book.py runs/plan-book/book.json \
    --buildings data/budapest/buildings.parquet --out runs/plan-book/budapest-plan-book.pdf \
    --map-date 2026-12-25
python ../docs/plan-book/make_workbook.py runs/plan-book --out runs/plan-book/budapest-plan-closures.xlsx \
    --map-date 2026-12-25
```

`--language hu` makes either of them in Hungarian. All words are in `english.py` and `hungarian.py`, which define the same names, so a new sentence goes into both. Open the spreadsheet once in LibreOffice or Excel and save it, so that viewers which do not calculate show the totals too.

`--only VIII-14,XIII-09` draws a few sheets. The Lato fonts come from the package `fonts-lato`; `--fonts` names another folder.

## How the building order is made

1. Five pilots: the best areas of the tool's pilot ranking, one per district, each able to stand alone.
2. The other neighbourhoods by residents relieved per euro of trial cost. Where a shortcut through one neighbourhood is stopped only in another, the two move as one.
3. A new stage starts when half and when 80% of all residents on a shortcut street are relieved.

`PILOTS` and `STAGE_SHARES` in `backend/scripts/describe_plan.py` change this.
