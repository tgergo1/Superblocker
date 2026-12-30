# Térképlap

*[English version](README.md)*

Mit tesz a terv Budapesttel és a forgalmával, egyetlen nyomtatott lapon: a város 1:40 000 méretarányban minden lezárással és a főutak forgalmának változásával, Erzsébetváros egyik környéke 1:5 000 méretarányban ma és a tervvel, a mai forgalom, az építési sorrend és egy táblázat arról, hogy mi lesz jobb, mi lesz rosszabb, és mit nem tudunk.

- [budapest-terkeplap-hu.pdf](budapest-terkeplap-hu.pdf), magyarul
- [budapest-map-sheet-en.pdf](budapest-map-sheet-en.pdf), angolul

Mindkettő A0-s (841 × 1189 mm), 15 MB, a betűkészletekkel együtt. 100%-on kell nyomtatni, különben a méretarányok nem érvényesek.

## Mit mond és mit nem mond a lap?

- A nagy térkép azt feltételezi, hogy mindenki ugyanannyit autózik, mint ma. A piros utakra több autó jut, a kékekre kevesebb. A sávok 200 méterre átlagolt értékek.
- Az egyes mellékutcáknak nincs saját számuk, és a lap a levegőről és a zajról sem von le következtetést: a forgalmi modell egyikhez sem elég jó, lásd [a futtatás jegyzeteit](../research/december-2026-runs.hu.md).
- Minden szám a `../research/runs-2026-12/` mappában lévő futtatásból származik. A `check.py` ezzel veti össze őket, és a két nyelvet is egymással.

## Hogyan készíthető el újra?

A `backend/` mappában kell futtatni, a `../research/december-2026-runs.hu.md` 1–7. lépése után. A nyílt adatok beállításai legyenek ugyanazok, mint a futtatásban; `GTFS_PATH` és `TURN_RESTRICTIONS_PATH` nélkül mások lesznek az átmenő útvonalak, és a `streets.py` leáll.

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

A PDF-ek ezután a `runs/map-sheet/out/` mappában vannak. A `street_flows.py` megismétli a forgalmi futtatást, mert az csak az összesítést menti el; ez négy magon körülbelül 20 perc, minden más együtt körülbelül 15. A `MAP_SHEET_WORK` más munkamappát ad meg. A `fonts.py` a kivágott betűkészleteket a `~/.fonts/map-sheet` mappába telepíti.

Minden szöveg a `words.py` fájlban van, a két nyelv egymás mellett, ezért a kettőt együtt kell módosítani. Ha csak a szöveg változik, elég a `sheet.py` és a `check.py`.

## Források

Utcák, épületek, vizek, parkok és vasutak: © az OpenStreetMap közreműködői, részben az Overture Mapsen keresztül. Lakosok: Meta High Resolution Settlement Layer, CC BY 4.0. Domborzat: Copernicus DEM GLO-30. Autóbuszjáratok: a BKK menetrendje. Betűkészletek: Source Sans 3 és Source Serif 4, SIL Open Font License.
