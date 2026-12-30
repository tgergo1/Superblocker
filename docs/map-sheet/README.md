# Map sheet

*[Magyar változat](README.hu.md)*

What the plan does to Budapest and its traffic, on one printed sheet: the city at 1:40 000 with every closure and the change of traffic on the main roads, one neighbourhood of Erzsébetváros at 1:5 000 today and with the plan, today's traffic, the building order, and a table of what gets better, what gets worse and what stays unknown.

- [budapest-map-sheet-en.pdf](budapest-map-sheet-en.pdf), English
- [budapest-terkeplap-hu.pdf](budapest-terkeplap-hu.pdf), Hungarian

Both are A0 (841 × 1189 mm), 15 MB, with the fonts inside. Print at 100%, or the scales are wrong.

## What it does and does not say

- The main map assumes that everyone makes the same trips as today. Red roads get more cars, blue roads fewer. The bands are averages over 200 m of road.
- Side streets have no numbers of their own, and nothing is concluded about air or noise: the traffic model is not good enough for either, see [the notes of the run](../research/december-2026-runs.md).
- All numbers come from the run in `../research/runs-2026-12/`. `check.py` compares them with it, and the two languages with each other.

## Make it again

Run in `backend/`, after steps 1 to 7 of `../research/december-2026-runs.md`. The open data settings must be those of the run; without `GTFS_PATH` and `TURN_RESTRICTIONS_PATH` the shortcuts come out different, and `streets.py` stops.

```bash
pip install pycairo uharfbuzz fonttools pymupdf pyarrow matplotlib
export PYTHONPATH=.:scripts GTFS_PATH=... TURN_RESTRICTIONS_PATH=... \
    POPULATION_PATH=... JOBS_PATH=... FACILITIES_PATH=... AIR_QUALITY_STATIONS_PATH=...

mkdir -p runs/map-sheet/run
cp runs/plan.pkl runs/sites.csv runs/plan-book/book.json data/roads.json runs/map-sheet/run/

for step in fetch fonts street_flows streets base relief flows layers labels; do
    python ../docs/map-sheet/$step.py
done
python ../docs/map-sheet/sheet.py en
python ../docs/map-sheet/sheet.py hu
python ../docs/map-sheet/check.py
```

The PDFs are then in `runs/map-sheet/out/`. `street_flows.py` repeats the traffic run, because the run itself keeps only totals; it takes about 20 minutes on four cores, everything else together about 15. `MAP_SHEET_WORK` names another working folder. `fonts.py` installs the cut fonts in `~/.fonts/map-sheet`.

All words are in `words.py`, in both languages side by side, so change both together. After a change of words only, `sheet.py` and `check.py` are enough.

## Sources

Streets, buildings, water, parks and railways: © OpenStreetMap contributors, partly through Overture Maps. Residents: Meta High Resolution Settlement Layer, CC BY 4.0. Relief: Copernicus DEM GLO-30. Bus routes: BKK timetable. Fonts: Source Sans 3 and Source Serif 4, SIL Open Font License.
