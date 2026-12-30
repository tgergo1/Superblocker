# Tervkönyv

*[English version](README.md)*

A teljes terv utcaszinten: tervlap minden lezárásra szoruló környéknek, térképpel, az egyes lezárások közeli képével és egy táblázattal, amely megadja a lezárandó utcát, a két sarkot, amelyek között a lezárás van, a típust, a költséget és azt, hogy mit állít meg. Kerületenként egy fejezet sorolja fel a környékeket, a nyugodtakat is. Elöl a kerületenkénti összesítés és az egész városra szóló építési sorrend áll, hátul utcanévmutató.

- [budapest-tervkonyv.pdf](budapest-tervkonyv.pdf), 763 oldal, magyarul
- [budapest-plan-book.pdf](budapest-plan-book.pdf), 763 oldal, angolul
- Minden lezárás és környék táblázatban: [magyarul](budapest-lezarasok.xlsx), [angolul](budapest-plan-closures.xlsx)

A PDF-ek egyenként 19 MB-osak; ha a GitHub nem jeleníti meg őket, le kell tölteni. A lezárások és a környékek a `../research/runs-2026-12/plan/` mappában is megvannak, CSV-táblázatként és térképrétegként.

## Hogyan készíthető el újra?

A `backend/` mappában kell futtatni, a `../research/december-2026-runs.hu.md` 1–6. lépése után:

```bash
pip install reportlab pyarrow openpyxl
python scripts/fetch_open_data.py --bbox 18.925,47.350,19.335,47.613 --out data/budapest \
    --buildings --skip population,places,turns,roads,use,gtfs,no2
python scripts/describe_plan.py runs/plan.pkl --roads data/budapest/roads.json \
    --sites runs/sites.csv --out runs/plan-book
python ../docs/plan-book/make_book.py runs/plan-book/book.json \
    --buildings data/budapest/buildings.parquet --out runs/plan-book/budapest-tervkonyv.pdf \
    --map-date 2026-12-25 --language hu
python ../docs/plan-book/make_workbook.py runs/plan-book --out runs/plan-book/budapest-lezarasok.xlsx \
    --map-date 2026-12-25 --language hu
```

A `--language hu` nélkül mindkettő angolul készül el. Minden szöveg az `english.py` és a `hungarian.py` fájlban van, amelyek ugyanazokat a neveket határozzák meg, ezért egy új mondatnak mindkettőbe be kell kerülnie. A táblázatot egyszer érdemes megnyitni és elmenteni LibreOffice-ban vagy Excelben, hogy az összegek a képleteket nem számoló nézegetőkben is látszódjanak.

A `--only VIII-14,XIII-09` csak néhány tervlapot rajzol. A Lato betűkészlet a `fonts-lato` csomagból jön; a `--fonts` más mappát ad meg.

## Hogyan készül az építési sorrend?

1. Öt mintaterület: az eszköz mintaterület-rangsorának legjobbjai, kerületenként egy, és mindegyik önmagában is megáll.
2. A többi környék aszerint, hogy a próba egy eurójára hány mentesülő lakos jut. Ahol egy környék átmenő útvonalát csak egy másikban állítja meg lezárás, ott a kettő együtt mozog.
3. Új ütem kezdődik, amikor az átmenő útvonal menti utcákban élő lakosok fele, majd 80%-a mentesült.

Ezt a `backend/scripts/describe_plan.py` fájlban a `PILOTS` és a `STAGE_SHARES` változtatja meg.
