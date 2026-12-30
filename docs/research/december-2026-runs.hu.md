# A 2026. decemberi futtatások: egész környékek és illesztett forgalmi modell

*[English version](december-2026-runs.md)*

Ezek a futtatások állnak a `docs/paper/szuperblokkok-budapest.tex` tanulmány mögött. A terv 2026. december 25-én készült. Minden korábbi terv-, költség- és forgalmi adat helyébe lép, a december 24-iek és a december 25-i reggeli változat (2290 lezárás az augusztus 31-i térképen) helyébe is. A teljes forgalmi eredmény, utcánkénti értékek nélkül, a `runs-2026-12/impact.json` fájlban van.

## Hogyan ismételhető meg?

1. A `backend/scripts/fetch_open_data.py --bbox 18.925,47.350,19.335,47.613 --year 2025` letölti a nyílt rétegeket. A legújabb Overture-kiadást választja (itt: 2026-12-16). A busz- és villamosvonalak a BKK GTFS-adataiból származnak, mert az Overpass-kiszolgáló nem volt elérhető.
2. A `backend/scripts/update_streets.py streets-2026-08-31.json --out data/streets.json --boundary data/boundary.json` egy régebbi Overpass-választ frissít az OpenStreetMap napi változásfájljaival arra az esetre, ha egyetlen Overpass-kiszolgáló sem érhető el. Négy hónapnyi változás nagyjából 20 perc. Az `OVERPASS_CACHE` mutatja meg az eredményt a többi parancsfájlnak.
3. A `backend/scripts/run_budapest.py plan --rounds 40 --workers 4 --out runs/whole.pkl` elkészíti a tervet. Négy magon nagyjából 9 perc.
4. A `backend/scripts/propose_divisions.py runs/whole.pkl --apply docs/research/runs-2026-12/dividing-lines.geojson --out runs/plan.pkl` beírja a jóváhagyott vonalakat a nagyon nagy területekbe.
5. A `backend/scripts/check_plan.py runs/plan.pkl` külön útvonalkereséssel ellenőrzi a tervet. Nagyjából két perc.
6. A `backend/scripts/check_map_data.py runs/plan.pkl --roads data/roads.json --out runs/sites.csv` felsorolja azokat a helyeket, ahol a térkép hibája megváltoztatná a tervet. Nagyjából 10 perc.
7. A `backend/scripts/describe_plan.py runs/plan.pkl --roads data/roads.json --sites runs/sites.csv --out runs/plan-book` kiír minden lezárást az utcájával, a sarkaival, a típusával és a költségével, valamint az építési sorrendet. A `docs/plan-book` ebből rajzolja meg a tervkönyvet és a táblázatot.
8. A `backend/scripts/assess_street_use.py runs/plan.pkl --use data/street_use.json --out runs/street_use.json` a gyaloglást, a kerékpározást, a parkolást és az áruszállítást vizsgálja. Nagyjából 5 perc.
9. A `backend/scripts/magdolna_test.py` lefuttatja a Magdolna-próbát. Nagyjából 12 perc.
10. A `backend/scripts/run_budapest.py simulate --plan runs/plan.pkl --out runs/impact.json --workers 4` a `budapest_counts.json` adataihoz illeszti a forgalmi modellt, és összeveti a mai állapotot a tervvel. Négy magon, 400 méteres körzetekkel nagyjából három óra; a `--settings '{"zone_size_m": 800}'` ennek a harmadát igényli. A `--fitted runs/impact.json` ugyanazzal az illesztéssel ismétli meg az összehasonlítást, a `--settings '{"route_perception_seed": 1}'` pedig más hibákat sorsol az autósoknak.
11. A `backend/scripts/check_queues.py runs/plan.pkl runs/impact.json` a modell torlódásait veti össze a buszmenetrenddel. Nagyjából 2 perc.
12. A `docs/paper/figures.py --plan runs/plan.pkl --divisions runs/plan.geojson` megrajzolja a térképeket, a `--language hu` kapcsolóval magyarul.

A futtatások mögötti módszer, és hogy miért változott, az `evidence-review-2026-12.hu.md` fájlban olvasható.

## A térkép

Az utcák a 2026. december 25-i állapotot mutatják: egy augusztus 31-i válasz és 116 napi változásfájl eredménye. A városban és környékén 526 útszakasz került fel, 112 tűnt el, nagyjából 5170 módosult, és 2806 sarokpont mozdult el. A változásfájlok kihagyják azokat a sarokpontokat, amelyek maguk nem változtak, ezért az új és módosított utcák 165 sarokpontját a heti teljes bolygófájlból kerestük ki (`planet_nodes.py`). Mindkettő az OpenStreetMap AWS-tárhelyéről származik.

## A terv

| Eredmény | Érték |
| --- | ---: |
| Területek a főutak között | 566, ebből 8 nagyobb 1000 hektárnál |
| Környékek, miután ezt a 8-at felosztottuk | 582, és 12 olyan terület, ahol alig van utca |
| Már ma sincs bennük átmenő útvonal | 208 |
| Talált, majd megmaradt átmenő útvonalak | 27 445, majd 0 |
| Lezárások | 2284: 2051 poller, 198 buszkapu, 35 célforgalmi kapu |
| Lezárások egy lezárásra szoruló környéken | medián 5, legfeljebb 30; 141 környéknek 1–3 kell |
| A lezárásra szoruló környékek mérete | medián 53 ha, a legnagyobb 997 ha |
| Lezárást tartalmazó utcatömbök, ebből bizonyítottan a legolcsóbb | 606, 598 |
| Költség a megoldó súlyaival, alsó korlát | 6134, 6006 (eltérés 2,1%) |
| Saját menetrendi késleltetéssel rendelkező főúthossz | 63,5%; a többi az átlagot kapja, 36 s/km |
| Külön ellenőrzés: főúti csomópontpárok megmaradt átmenő útvonallal | 19 075-ből 0 |
| Ugyanez, ha az autósok a lakóutcákban figyelmen kívül hagyják a kanyarodási tilalmakat | 19 191-ből 44 |
| Csomópontok, amelyek elvesztik minden szabályos be- vagy kihajtásukat | 24 496-ból 0 |
| Ugyanez az engedéllyel nem rendelkezőknek | 24 375-ből 0 |
| Csomópontok, amelyeket a lakók csak kapun át érnek el | 341 |
| A lakókat átengedő kapuk | 51: a 35 célforgalmi kapu és 16 buszkapu |
| Átmenő útvonalak, amelyek megnyílnak, ha az autósok figyelmen kívül hagyják a mai táblákat | 1200 |
| A környékek lakossága | 1 802 150 |
| A próba költsége, a végleges változat költsége | 14,4 M €, 25,7 M € |
| A tíz legjobbra rangsorolt mintaterület próbájának költsége | 707 500 € |

### Lezárások utcaszinten

A `runs-2026-12/plan/` mappában minden lezárás és minden környék megvan táblázatként és térképrétegként. Az utcánkénti kiírás két hibát mutatott meg, mindkettőt kijavítottuk:

- Ha ugyanazt a két csomópontot két külön utca köti össze, például egy tér két oldala, azok egyetlen lezárásként szerepeltek. Az augusztusi térképen készült tervben 8 ilyen hely volt. A mai tervben 2 van, mindkét utcán egy-egy lezárással.
- Egy lezárás helye a két csomópontot összekötő egyenes közepe volt. A 2290-ből 120 lezárás 15 méternél messzebb esett az utcától, a legrosszabb 260 méterre. Most az utca mentén mért felezőpont.

### Építési sorrend

| Ütem | Környékek | Lezárások | Ebből kamerás | Próba | Végleges | Mentesülő lakosok | Összesen eddig |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1. Mintaterületek számlálással | 5 | 65 | 7 | 425 000 € | 744 000 € | 41 505 | 5% |
| 2. A legjobb ár-érték arány, a lakosok feléig | 149 | 808 | 15 | 2 582 500 € | 6 944 000 € | 396 439 | 50% |
| 3. A legjobb ár-érték arány, a lakosok 80%-áig | 91 | 732 | 72 | 4 530 000 € | 8 160 000 € | 281 123 | 82% |
| 4. A többi | 129 | 679 | 139 | 6 910 000 € | 9 880 000 € | 153 245 | 100% |

A mintaterületek: VI-07, VII-07, VIII-16, XIII-09 és XIX-14. A 4. ütem 13 környékén 50-nél kevesebben laknak átmenő útvonal menti utcában. 19 környéken van olyan átmenő útvonal, amelyet csak egy másik környék lezárása állít meg; annak előbb vagy ugyanakkor kell megépülnie (`build_after_or_with` oszlop).

A december 24-i terv (2277 lezárás) két hibáját december 25-én reggel javítottuk ki:

- Figyelmen kívül maradt nagyjából 245 olyan poller, betontömb és kapu, amelyet az OpenStreetMap az utca közepén jelöl, ezért az autósok már ma is lezárt utcákat kaptak útvonalnak.
- A lakók behajtását az eszköz kanyarodási tilalmak nélkül ellenőrizte. A javított akadályokkal készült tervben 37 csomópontnak csak tiltott be- vagy kihajtása maradt, például a nagybani piacnál. A megoldó most csak a szabályos kanyarodásokat számítja, a mellékutcákban engedélyezett megfordulással.

A külön ellenőrzés először egyetlen csomópontpárnál jelzett 13 másodperces átmenő útvonalat (a 497093135-ös csomóponttól a 281414802-esig). A nyereség ma 9,8 másodperc. Az ellenőrzés a főúti útvonal végét a tervezett utcákon mérte, ahol egy új lezárás elvette a könnyű továbbhaladást. Most mindkét keresés a mai utcákon méri az útvonalak végét.

Az augusztusi térképen készült terv első változata 97 belvárosi csomóponthoz csak olyan utcákon hagyott bejutást, amelyekhez ma engedély kell, például a sétálóövezetekben. A megoldó most minden olyan csomópontot engedély nélkül is elérhetőnek tart meg, amely ma az. Ez 15 lezárást helyezett át, és 0,8%-kal drágább lett; a lezárások száma nem változott.

A december előtti kis cellás tervben 2293 cella és 7434 lezárás volt (121 M € próbaként, 165 M € véglegesen), és 435 csomópontpár nyitva maradt.

## Mennyire függ a terv a feltételezett időktől?

40 helyett 6 keresési körrel megoldva, ezért az összegek kicsit a tervé fölött vannak.

| Főúti sorok | Átmenő útvonalak | Lezárások | Ebből célforgalmi kapu | Bizonyított utcatömbök |
| --- | ---: | ---: | ---: | ---: |
| menetrend (a terv szabályai) | 27 445 | 2287 | 36 | 606-ból 587 |
| menetrend × 0,5 | 22 005 | 2069 | 34 | 590-ből 575 |
| menetrend × 1,5 | 32 105 | 2484 | 40 | 625-ből 603 |
| nincsenek | 16 930 | 1869 | 34 | 564-ből 551 |
| menetrend, csomóponti késleltetés nélkül | 24 773 | 2103 | 36 | 586-ból 570 |

Egy korábbi változat szabályaival (minden főúton a szabad áramlás idejének 1,5-szerese, csomóponti késleltetés nélkül) a legforgalmasabb utca lezárásával kezdő módszernek 2578, az egzakt módszernek 2071 lezárás kellett.

## Hol tévedhet a térkép?

A `check_map_data.py` mindig egyféle módon rontja el a térképet, megtartja a lezárásokat, és újra keres. A teljes lista a `runs-2026-12/sites-to-check.csv` fájlban van, minden helynél a megválaszolandó kérdéssel, a koordinátákkal és egy térképhivatkozással, a helytől függő átmenő útvonalak száma szerint rendezve.

| Bizonytalanság | Helyszín | Megnyíló átmenő útvonal | Fölösleges lezárás |
| --- | ---: | ---: | ---: |
| Udvarok, parkolók és átjárók, ahol talán át lehet hajtani | 281 | 1467 | 0 |
| Legfeljebb 30 méteres hézag két utca között | 78 | 465 | 0 |
| Csak a TomTom térképén szereplő utak | 8 | 22 | 0 |
| Átmenő útvonalnak túl rossz burkolatú utcák, 15 km/h-val járva | 14 | 0 | 16 |
| Esetleg zárva tartott kapuk | 1 | 0 | 1 |
| Kanyarodási tilalmak abban a 7 csomópontban, ahol minden továbbhaladást megtiltanak | 0 | 0 | 0 |

Az 1954 átmenő útvonalból 573 az első 10, 1182 pedig az első 50 helyen múlik. A több helyen is áthaladó átmenő útvonal egyszer számít. További 47 hatást nem lehetett helyhez kötni. Három hely esik a tíz legjobbra rangsorolt mintaterületre: egy 3 méteres hézag a Templom térnél (XIX.), egy átjáró a Béke utca közelében (XIII.) és egy másik az Andrássy útról nyílva (VI.).

Ugyanez az ellenőrzés az augusztusi térképen 397 helyet talált. Ezek közül 17 olyan utca volt, amelyet azóta felvettek, megnyitottak az autók előtt vagy más szabályokkal láttak el, és csak ezek 91 átmenő útvonalat nyitottak volna meg. Ezért készült újra a terv a mai térképen. Mielőtt egy terület tervezése elkezdődik, az utcákat ismét frissíteni kell.

## A nyolc legnagyobb terület felosztása

A vonalak a `runs-2026-12/dividing-lines.geojson` fájlban vannak. A `propose_divisions.py` a hivatalos városrészek határa, a Duna közepe és a beépített terület széle mentén javasolta őket, és december 24-én a javasolt formában kaptak jóváhagyást. 24 környéket és 12 olyan területet adnak, ahol alig van utca. Mai átmenő útvonal egyetlen vonalat sem keresztez. 64 utca igen, ezek nyitva maradnak a lakóknak.

## Gyaloglás, kerékpározás, parkolás és áruszállítás

Az `assess_street_use.py` eredményei; minden érték a `runs-2026-12/street-use.json` fájlban van.

| | Ma | A tervvel |
| --- | ---: | ---: |
| Lakosok olyan mellékutcában, amelyen átmenő útvonal vezet | 48,4% | 0% |
| Lakosok főúton | 21,0% | ugyanannyi |
| Legfeljebb 5 km-es kerékpárutak, amelyek legfeljebb negyedével hosszabb úton végig nyugodt utcákon megtehetők | 0,6% | 20,3% |
| Ugyanez, ha a széles főutakon vannak biztonságos átkelők | | 23,7% |
| Átmenő forgalom mellett megtett kerékpáros távolság, ha ott minden méter kétszeresen számít | 42,9% | 9,2% |
| Áruszállító oda-vissza útja mellékutcai üzlethez | 55,5 perc | átlag +1,65, medián +0,75, 5 percnél több 6,4%-nál |
| Áruszállító oda-vissza útja főúti üzlethez | 55,2 perc | átlag +0,48, medián 0,00 |

- A saját környékén, nagyjából 800 méteres sétán belül a lakosok 80,5%-ának van élelmiszerboltja, 67,0%-ának iskolája és 57,4%-ának óvodája.
- A lakóházakkal szegélyezett 1069,1 km főút 42,5%-a 100 méternél messzebb van a térképen szereplő legközelebbi kijelölt gyalogátkelőhelytől vagy jelzőlámpától.
- Az OpenStreetMap a 3604 km lakóutca 6,7%-án írja le a járdaszegélyt, ezért a parkolóhelyek nem számolhatók meg. A 2284 lezárás legfeljebb 9136 helyet foglal el, egyenként négyet.
- A 23 264 üzlet és étterem közül 455 már a mai térképen sem érhető el szabályosan áruszállítóval. A terv a többi közül egyet sem vág el. 25 csak egy másik környék mellékutcáin át, 1717 pedig csak olyan kapun át érhető el, amely a lakókat átengedi. 2106 olyan utcában áll, amely pollert kap, 229 buszkapunál, 20 pedig célforgalmi kapunál.
- Az áruszállító 24 véletlenszerű, egymással összekötött főúti pontról indul (a térkép szélén elvágott autópályák kimaradnak), és a főutakon marad, amíg el nem éri az üzlet környékét. A kerékpárutak 500 véletlenszerűen kiválasztott lakostól vezetnek 5 km-en belül az összes többihez. Nincs nyílt adat arról, hol kerékpároznak és hová szállítanak valójában.
- A bérleti díjak és az üzletek bevételei kimaradnak. Ezekhez egy mintaterület előtti és utáni adatok kellenek.

## Két beavatkozás, amelyet kerületek építettek

**Magdolna negyed (VIII. kerület, 2023. október).** A negyeden átvezető átmenő útvonalak a régi hálózaton, a korábbi egyirányú utcákról tett három feltevéssel, valamint ma:

| Utca | Előtte | Ma | Számlálás előtte | Számlálás utána |
| --- | ---: | ---: | ---: | ---: |
| Az egész negyed | 58 / 63 / 71 | 39 | | |
| Dankó utca | 19 / 28 / 32 | 16 | 5000 | 2000 alatt |
| Lujza utca | 11 / 12 / 14 | 13 | 3500 | 2000 alatt |
| Magdolna utca | 32 / 35 / 43 | 23 | 1200 | 600 |
| Karácsony Sándor utca | 17 / 14 / 16 | 11 | | hosszabb csúcs |

A Lujza utca tévedés: a számlált forgalom csökkent, az útvonalkeresés viszont nem mutat változást. A régi hálózaton a megoldónak négy, három, illetve öt szűrő kell. Minden feltevés mellett lezárja a Teleki László teret, ahol a Karácsony Sándor utca véget ér. A városi tervben ma egy buszkapu van a Karácsony Sándor utcában. A számlálások forrása: [Józsefváros, 2023. december](https://jozsefvaros.hu/otthon/hirdetotabla/hirek/2023/12/hogyan-alakul-a-magdolna-negyed-forgalomcsillapitasa/).

**Belső-Erzsébetváros (VII. kerület, 2023 és 2025).** A megépült beavatkozással együtt is 46 átmenő útvonal marad az adatokban. A terv kilenc lezárást tesz hozzá: Akácfa, Dob, Dohány (buszkapu), Kertész, Nyár, Paulay Ede, Síp, Székely Mihály és Wesselényi utca (buszkapu). A Síp utcában [a Levegő Munkacsoport napi 500–800-zal több autót számolt](https://telex.hu/belfold/2025/08/29/budapest-bulinegyed-setaloutca-dob-utca-autoforgalom-levego-munkacsoport) a sétálóövezet megnyitása után.

## Forgalmi modell

A modellt az augusztus 31-i utcatérképen illesztettük. A fő futtatás megtartja az illesztett értékeket (`--fitted`), és a december 25-i térképen veti össze a mai állapotot az új tervvel. A más sorsolásokkal és más feltevésekkel végzett próbák az augusztusi térképen, annak 2290 lezárásos tervével készültek, és ezt mindenhol jelöljük.

A várost 2461, nagyjából 400 méteres körzetre osztjuk (az augusztusi térképen 2465-re). December 24-ig 800 méteresek voltak (758 körzet). A finomabb körzeteket azelőtt választottuk, hogy láttuk volna az eredményüket az alábbi számlálásokon, mert több utcára osztják szét az utazásokat, és az autósok több csoportja alkothat saját képet az útvonalakról. A végén szereplő tartományok futtatásai 800 métert használnak, ami harmadannyi idő.

Illesztett értékek: 100 348 csúcsórai autós utazás, 41%-uk városon kívülről vagy kívülre, BPR alfa 5,3 2-es kitevővel, 19 belépési pont. Az átlagos utazás a fő futtatásban 10,0 km, 29,1 perc, 20,5 km/h (TomTom reggeli csúcs: 18,1 km/h).

| Híd, csúcsóra | Számlálás | Csak az összes forgalom illesztve (augusztus) | Fő futtatás, hidanként egy késleltetéssel | Késleltetés |
| --- | ---: | ---: | ---: | ---: |
| Árpád híd | 7105 | 5677 | 6944 | 0 s |
| Margit híd | 3599 | 4454 | 3678 | 269 s |
| Erzsébet híd | 4925 | 4095 | 5071 | 88 s |
| Szabadság híd | 612 | 2384 | 622 | 586 s |
| Petőfi híd | 4352 | 4636 | 4417 | 236 s |
| Rákóczi híd | 5936 | 5283 | 5699 | 124 s |

**Próba a BKK menetrendjén** (`backend/scripts/check_queues.py`), 1249 km főúton, amelyet az illesztéshez nem használtunk: a modellben az autók csúcsidőben 31,5 s/km-t veszítenek, a buszok 36,3-et kapnak. Az egyes utcák körüli 1 km-es átlag rangkorrelációja 0,28, nagyjából ugyanannyi, mint 800 méteres körzetekkel. A 20 legrosszabb utcára jut az összes torlódás 15%-a.

**Próba a számlálásokon.** Az Újlipótvárosba vezető utcák, amelyeket a XIII. kerület 2024. október 9-én számolt meg, és amelyeket az illesztéshez nem használtunk. Az autósok véletlen hibákkal ítélik meg az útvonalakat, és e hibák másik sorsolása utcánként megváltoztatja az eredményt, ezért az augusztusi térképen négy sorsolással ismételtük meg a próbát:

| Körzetek és sorsolás | A megszámolt forgalom hányada | Korreláció | Átlagos hiba, autó/óra | A GEH mediánja |
| --- | ---: | ---: | ---: | ---: |
| 800 m, 2026-os sorsolás | 67% | 0,32 | 169 | 11,4 |
| 800 m, 1-es sorsolás | 71% | 0,15 | 186 | 10,2 |
| 800 m, 2-es sorsolás | 73% | 0,32 | 165 | 11,0 |
| 800 m, 3-as sorsolás | 70% | 0,39 | 164 | 9,5 |
| 400 m, 2026-os sorsolás | 77% | 0,44 | 151 | 8,3 |
| 400 m, 1-es sorsolás | 78% | 0,40 | 159 | 8,8 |
| 400 m, 2-es sorsolás | 78% | 0,23 | 165 | 7,6 |
| 400 m, 3-as sorsolás | 75% | 0,24 | 168 | 9,2 |
| **Fő futtatás: 400 m, 2026-os sorsolás, december 25-i térkép** | 77% | 0,34 | 164 | 10,3 |

A kisebb körzetek valamennyit segítenek: a forgalom hányada minden sorsolásban nagyobb. Más biztosan nem javul. A korreláció gyenge marad, és a sorsolások között nagyobb a különbség, mint a körzetméretek között. A GEH mediánja mind a négy sorsolásban alacsonyabb volt 400 méteres körzetekkel, de ugyanaz a sorsolás a decemberi térképen ismét 10,3-at ad, vagyis a térkép módosításai az egyes utcákon ugyanannyit változtatnak az eredményen, mint a kisebb körzetek. Messze az általában elvárt 5 fölött van. A december 24-i jegyzetek egyetlen, 800 méteres körzetekkel végzett sorsolásból 0,56-os korrelációt közöltek. A javított térképen négy sorsolás 0,15–0,39-et ad, tehát annak az értéknek jó része véletlen volt. A számlálásokat már ismertük, miközben a modellt javítottuk, de egyetlen értéket sem hangoltunk hozzájuk, és a 400 métert az eredménye ismerete előtt választottuk.

| Utca | Hol | Számlálás | Fő futtatás |
| --- | --- | ---: | ---: |
| Visegrádi utca | Szent István körút | 48 | 180 |
| Hegedűs Gyula utca | Szent István körút | 312 | 355 |
| Pannónia utca | Szent István körút | 466 | 279 |
| Tátra utca | Szent István körút | 55 | 178 |
| Katona József utca | Újpesti rakpart | 115 | 207 |
| Radnóti Miklós utca | Újpesti rakpart | 212 | 177 |
| Ipoly utca | Újpesti rakpart | 112 | 146 |
| Gogol utca | Újpesti rakpart | 508 | 51 |
| Kárpát utca | Dráva utca | 824 | 380 |
| Pannónia utca | Dráva utca | 345 | 171 |
| Hegedűs Gyula utca | Dráva utca | 260 | 72 |
| Visegrádi utca | Dráva utca | 91 | 341 |
| Gogol utca | Váci út | 345 | 413 |
| Victor Hugo utca | Váci út | 332 | 245 |
| Csanády utca | Váci út | 500 | 234 |
| Radnóti Miklós utca | Váci út | 62 | 99 |

A modellt nem szabad egyes lakóutcákra használni.

## Az összes lezárás egyszerre

| Csúcsóra | Ma | Változatlan utazások | Kevesebb utazás (rugalmasság: -0,5) |
| --- | ---: | ---: | ---: |
| Autós utazások | 100 348 | 100 348 | 95 797 |
| Átlagos utazás, perc | 29,1 | 33,6 (+15,3%) | 32,3 (+10,8%) |
| Járműkilométer | 1 000 290 | +1,6% | -3,1% |
| Járműkilométer a főutakon, az autópályákkal együtt | 755 801 | +20,6% | +15,3% |
| Járműkilométer a lakóutcákon | 244 486 | -57,1% | -60,0% |
| 10%-nál többel forgalmasabb főutak, km | | 698 | 634 |
| NO2 az otthonoknál, µg/m³ | 21,9 | 22,5 | 22,1 |

A NO2-modell a tíz állomás közötti eltérések 64%-át magyarázza meg, és egy számára ismeretlen állomáson 4,8 µg/m³ a hibája (négyzetes középérték), ezért a NO2-különbségek semmit sem jelentenek. Ugyanez igaz a zajra, amely az egyes utcáktól függ.

**Javítva december 29-én.** A `run_budapest.py` addig a környékeket határoló utak alapján választotta el a főutakat a lakóutcáktól. Ezek közül kimarad 137 km autópálya és autóút a lehajtóikkal együtt, így a lakóutcáknál megadott 312 539 járműkilométerből 68 000 ezekre esett. A jegyzet a főutakra +22,3% / +17,0%, a lakóutcákra -44,0% / -47,3% változást adott meg. A parancsfájl mostantól az utcák osztályát nézi. A futtatást az illesztett értékeivel megismételtük, hogy minden utca forgalma meglegyen; minden más számot újra ugyanúgy adott vissza, és az új összegek az `impact.json` fájl `link_summary` részében vannak.

**Tartományok.** A terv okozta változás változatlan, illetve kevesebb utazással. Az augusztusi térképen készült futtatások a régi számolás szerintiek, mert az utcánkénti forgalmuk nem maradt meg:

| Futtatás | Utazások ma | Utazási idő | Forgalom a főutakon | Forgalom a lakóutcákon |
| --- | ---: | ---: | ---: | ---: |
| **Fő futtatás: 400 m-es körzetek, december 25-i térkép és terv** | 100 348 | +15,3% / +10,8% | +21% / +15% | -57% / -60% |
| A fő futtatás a régi számolással | 100 348 | +15,3% / +10,8% | +22% / +17% | -44% / -47% |
| 400 m-es körzetek, augusztusi térkép (mint alább mindegyik) | 100 348 | +14,9% / +10,6% | +22% / +17% | -44% / -47% |
| 800 m-es körzetek | 106 092 | +14,2% / +9,6% | +21% / +17% | -43% / -47% |
| 800 m, 1-es sorsolás | 106 092 | +14,0% / +9,6% | +22% / +17% | -43% / -46% |
| 800 m, 2-es sorsolás | 106 092 | +14,1% / +9,7% | +22% / +17% | -44% / -47% |
| 800 m, 3-as sorsolás | 106 092 | +14,3% / +9,9% | +21% / +16% | -43% / -46% |
| 800 m, késleltetés nélkül minden hídon | 105 958 | +14,3% / +9,8% | +21% / +17% | -44% / -46% |
| 800 m, a nap 6%-a a csúcsórában | 90 937 | +14,2% / +9,8% | +21% / +16% | -43% / -46% |
| 800 m, a nap 9%-a a csúcsórában | 136 404 | +14,2% / +9,6% | +21% / +17% | -43% / -47% |

A változások alig mozdulnak, mert a más csúcsórai részesedéssel vagy hídkésleltetés nélkül készült futtatásokat újra ugyanahhoz a mért torlódáshoz illesztettük. A tartományok semmit sem mondanak arról, mi történik, ha maga a torlódási adat vagy a modell szerkezete hibás.

## Fenntartások

- A 7%-os csúcsórai részesedés, az autónkénti 1,3 ember, a gravitációs kereslet és a rugalmasság feltevés.
- A hidankénti késleltetés a mai állapotot hozza egyezésbe. Nem tudjuk, érvényes marad-e, ha a hálózat megváltozik.
- A tervet csak térképen próbáltuk ki. Egyetlen lakó vagy mérnök sem véleményezte.
- Az elválasztó vonalakról nem egyeztettünk a kerületekkel.
