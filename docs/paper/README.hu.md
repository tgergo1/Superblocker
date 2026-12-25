# Tanulmány

*[English version](README.md)*

A `szuperblokkok-budapest.tex` a budapesti szuperblokktervről szóló tudományos tanulmány: hogyan tervez az eszköz egész környékeket, hogyan viszonyul az eredmény két olyan beavatkozáshoz, amelyet kerületek már megépítettek, és mit mondhat meg a forgalmi modell, és mit nem. A `szuperblokkok-budapest.pdf` a lefordított példány. A `superblocks-budapest.tex` és a PDF-je ugyanez a tanulmány angolul; a kettőt együtt kell módosítani.

Minden szám a 2026. decemberi futtatásból származik, amelyet a `../research/december-2026-runs.hu.md` ír le. Ha a terv újra elkészül, a tanulmányt abból az egy futtatásból kell frissíteni, és futtatásokat sohasem szabad keverni.

- Újrafordítás: `latexmk -pdf superblocks-budapest.tex szuperblokkok-budapest.tex` (TeX Live kell hozzá a latex-extra és a science csomaggal, a magyarhoz a lang-european csomaggal).
- A térképek újrarajzolása: `python figures.py --plan <plan.pkl> --divisions <plan.geojson> --language hu` (matplotlib kell hozzá; mindkét fájlt a `propose_divisions.py --apply` írja). A magyar térképek a `figures/hu/` mappába kerülnek.
- A `figures/hu/plan-book-sheet.pdf` a tervkönyv (`../plan-book`) egyik oldala, kézzel átmásolva.
