# Superblocker

*[English version](README.md)*

A Superblocker utcahálózat-tervezési prototípus. Betölti egy kiválasztott hely közigazgatási határán belül az OpenStreetMap autós úthálózatát, környéknek veszi a főutak közötti területeket, és lezár minden olyan lakóutcai útvonalat, amelyen két főúti csomópont között gyorsabban lehetne átjutni. Közben egyetlen lakót sem vág el az autós behajtástól.

Minden eredményhez géppel olvasható adat tartozik arról, honnan származnak a bizonyítékok, és mindegyikhez kiadási feltételek tartoznak. Egy modellfuttatás addig nem kaphat `implementation_ready` (megvalósításra kész) jelzést, amíg nem pontos határral, hozzá illesztett mért forgalmi adatokkal, teljes és hiteles behajtási célpontlistával, valamint rögzített közlekedésmérnöki és helyszíni felülvizsgálattal készült.

![A budapesti elemzés áttekintése](docs/screenshots/budapest-overview.png)

## Hogyan működik az elemzés?

1. **Terület kiválasztása.** A keresés az OpenStreetMap Nominatim szolgáltatásától kéri le a találat GeoJSON-alakzatát. Az eszköz ellenőrzi a poligon és multipoligon típusú közigazgatási határokat, és továbbadja őket az elemzésnek. A befoglaló téglalap csak a térkép beállítására szolgál, illetve jelölt tartalék megoldás, ha nincs poligon.
2. **Az úthálózat betöltése.** A háttérrendszer a pontos poligonnal hívja az OSMnx csomagot, és egységes alakra hozza az utak adatait.
3. **Bizonyítékok betöltése.** A felület két dolgot fogad: OSM-útazonosítóhoz (way ID) rendelt mért forgalmi számlálásokat, valamint GeoJSON-pontként megadott behajtási célpontokat címek, telkek, épületek, áruszállítás vagy mentőszolgálatok adataiból.
4. **A határoló utak megkeresése.** Főút minden olyan utca, amelyet az OpenStreetMap harmadrendűnek (tertiary) vagy annál magasabb rendűnek sorol be. Ha vannak hozzájuk illő forgalomszámlálások, akkor a mért forgalom jelöli ki a határoló hálózatot. Számlálás nélkül az eredmény `modeled_topology` jelölést kap, és nem bocsátható megvalósításra.
5. **Egész környékek.** A főutak által közrefogott területek egyben maradnak, a közigazgatási határral elvágva.
6. **Az átmenő útvonalak megkeresése.** Az eszköz minden főúti csomópontpárt megvizsgál. Átmenő útvonal az a lakóutcákon vezető útvonal, amely csúcsidőben legalább 10 másodperccel gyorsabb a főutaknál. A főutak úgy torlódnak, ahogyan a BKK menetrendje mindegyikről külön mutatja (menetrend nélkül 1,5-szeres szorzóval), és minden útvonalon időbe kerül a jelzőlámpa, az elsőbbségadás és a kanyarodás. Az eszköz figyelembe veszi a kanyarodási tilalmakat és az OpenStreetMapben autók elől lezárt utcákat.
7. **A lezárásuk.** Egy egészértékű program kiválasztja a lezárásoknak azt a legolcsóbb halmazát, amely minden ismert átmenő útvonalat megállít. Ezután a keresés megnézi, maradt-e ki útvonal, és a két lépés addig ismétlődik, amíg egy sem marad. Az eredményhez alsó korlát is tartozik: ennél olcsóbb működő terv nem lehet. Az eszköz lehetőleg elkerüli a közösségi közlekedés utcáit, és buszkaput tesz oda, ahol mégis le kell zárni egyet. Ahol egy utca néhány lakó egyetlen bejárata, oda olyan kapu kerül, amely átengedi őket.
8. **Külön állítások külön ellenőrzése.** A hálózati ellenőrzés megadja a megmaradt átmenő útvonalakat és azokat a csomópontokat, amelyeket a lakók már nem érnek el. A megadott behajtási célpontokat az eszköz az úthálózathoz köti, és az odautat és a visszautat is ellenőrzi. Egyik eredmény sem jelenti azt, hogy a terv a valóságban is megfelel.
9. **A kiadási feltételek alkalmazása.** Az `implementation_ready` jelzéshez minden modellellenőrzés, teljes bizonyíték, közlekedésmérnöki igazolás és helyszíni bejárási igazolás kell. Ezek nélkül az API pontosan felsorolja, mi hiányzik.
10. **Megjelenítés és vizsgálat.** A MapLibre az OpenStreetMap rasztercsempéit mutatja, a deck.gl pedig az úthálózatot, a cellák poligonjait, a határoló utakat, a belépési pontokat, a behajtási jeleket és a próbaútvonalakat.

Két régebbi tervezési mód továbbra is elérhető (`planning_mode`): a `superblocks` 6–20 hektáros cellákra vágja a területeket, mindegyiket négy belépési oldallal, a `circulation_sectors` pedig városrész méretű szektorokat tart meg.

Minden beavatkozás ugyanazt a jelet használja a térkép jelmagyarázatában, az egérre megjelenő leírásban, a kiválasztott cella részleteinél és a megvalósítási listában:

| Jel | Jelentés |
| --- | --- |
| Kék vonal | A cellák közötti forgalmat viselő határoló út |
| Színes pont / `E N W S` | Belépési pont és a kötelező visszatérési oldal (kelet, észak, nyugat, dél) |
| Piros `X` | Forgalomszűrő; az átmenő autóforgalom nem jut át |
| Kék `>` | Egyirányúsítás a mutatott irányba |
| Türkiz `<>` | Kétirányúsítás a helyi behajtás helyreállítására |
| Borostyán `!` | Kanyarodási korlátozás |
| Lila `=` | Teljes lezárás az autóforgalom elől / utcaátvágás |

A pontszerű jelek városi léptékben rejtve maradnak, és utcaszintű nagyításnál jelennek meg, hogy ne takarják el az úthálózatot. A javasolt munkák listája először 50 beavatkozást mutat, és további adagokat tölt be, így nem jön létre egyszerre több ezer DOM-elem.

![Utcaszintű beavatkozások Budapesten](docs/screenshots/budapest-street-actions.png)

## Hová kerül a forgalom?

Minden tervhez tartozik egy előzetes forgalmi hatásbecslés, amelyhez nem kell honnan–hová (OD) mátrix. A Superblocker minden szuperblokknál, minden különböző oldalon fekvő belépésipont-pár között kétszer keres útvonalat a helyi hálózaton (a belső utcákon és a határoló gyűrűn): egyszer a mai utcákon, egyszer a terv szűrőivel, egyirányúsításaival és átvágásaival. Ha a mai útvonal a belső utcákon vág át, az átmenő út, és a tervezett útvonala mutatja meg, merre megy helyette.

- A belső forgalom az importált számlálásokból származik, ha vannak ilyenek, különben az európai városi utcák osztályonkénti csúcsórai alapértékeiből.
- Az átmenő útvonalat viselő utcák belső forgalmának alapértelmezés szerint a fele számít átmenő forgalomnak (`traffic_impact_settings.through_traffic_share`).
- Három forgalomeltűnési forgatókönyv fogja közre a bizonyítékokat: nulla (minden út átterelődik), középső (15%) és londoni jellegű (40%). Az utóbbi a londoni csökkentett forgalmú lakónegyedek vizsgálatain alapul, ahol a belső forgalom 47%-kal csökkent, a határoló utaké pedig 1%-nál kevesebbel nőtt.
- Az eredmény határoló utanként felsorolja a csúcsórában hozzáadódó járműveket, a százalékos növekedést és a forgalom és a kapacitás arányát, szuperblokkonként pedig a belső forgalom csökkenését és az átlagos kerülőt. Figyelmeztet, ha kisebb utcák viselik az átterelt forgalmat.

Az alkalmazásban a **Where does the traffic go?** (Hová kerül a forgalom?) panel váltja a forgatókönyveket, rangsorolja a leginkább érintett főutakat, és a várható növekedés szerint színezi a térképet.

![A budapesti forgalmi hatás](docs/screenshots/budapest-traffic-impact.png)

## Utcatervezési rétegek

Minden futtatás egyetlen, gyorsítótárazott Overpass-lekérdezéssel betölti az OpenStreetMap busz-, trolibusz- és villamosvonalait, a tűzoltó- és mentőállomásokat, az iskolákat és az óvodákat, és ezek alapján alakítja a tervet:

- **Buszkapuk.** A közösségi közlekedés útvonalára eső szűrőből kamerával ellenőrzött buszkapu lesz, amelyen a buszok és a megkülönböztetett járművek átmehetnek. A többi szűrő a mentők és a tűzoltók által nyitható poller lesz.
- **Vészhelyzeti elérés.** A legközelebbi állomástól az egyes szuperblokkok legtávolabbi belső csomópontjáig mért idő a terv előtt és után, a mentességekkel és azok nélkül.
- **Iskolautcák.** Ha az iskola szuperblokkon belül van, az utcáját a reggeli érkezés és a délutáni hazamenetel idejére lezárják; a lakók és a megkülönböztetett járművek mentesülnek. Ha az iskola határoló úton áll, átkelőhelyet és 30 km/h-s korlátozást kap, mert annak az útnak a lezárása a szuperblokkba terelné a forgalmát.
- **Visszanyert terület.** A megnyugtatott utcák hossza, a közterületté alakítható útfelület, valamint lehetséges terekként azok a csomópontok, amelyeknek minden ága megnyugtatott utca.

Mind a négy előzetes becslés: segítik a tervet, de nem számítanak bele a megvalósítási feltételekbe.

## Hol érdemes kezdeni?

Azok a városok, amelyek jól építettek szuperblokkokat, kicsiben kezdték: visszafordítható próbával, növényládákkal, kivehető pollerekkel és táblákkal, majd végleges építéssel ott, ahol a próba bevált. A **Where to start** (Hol érdemes kezdeni?) panel minden szuperblokkot rangsorol egy ilyen próbához, és számozott jelvényeket tesz a térképre. Egy sorra kattintva a térkép az adott szuperblokkra ugrik.

- A beavatkozások próba- és építési ütemre oszlanak, közép-európai tájékoztató egységárakkal. Ha van részletes mérnöki becslés, az lép ezek helyébe.
- A belső sérülési kockázat tartományként szerepel. A 113 londoni csökkentett forgalmú lakónegyedben mért értéket (35%-kal kevesebb sérülés, 95%-os intervallum: 29–40%, mintegy 47%-kal kisebb forgalom mellett) arányosítja az eltávolított átmenő forgalomhoz.
- A rangsor percentilisek szerint súlyoz:
  - a belső forgalom csökkenése: 25%;
  - az eltávolított átmenő forgalom: 15%;
  - a visszanyerhető terület: 15%;
  - az utcasűrűség, mint a lakosság helyének közelítése: 15%;
  - iskolautcák: 15%;
  - biztonság: 15%.
- Hátrébb kerülnek a hosszú kerülővel járó szuperblokkok, és azok is, amelyeknek a vészhelyzeti elérése egy percnél többet lassul.

Budapesten (2026. decemberi futtatás) a tíz legjobb mintaterület próbája nagyjából 707 500 €-ba kerül. A városban az összes lezárás próbaváltozata nagyjából 14,4 millió €, a végleges változata nagyjából 25,7 millió € az eszköz tájékoztató egységárai szerint.

![A budapesti mintaterületek rangsora](docs/screenshots/budapest-pilot-ranking.png)

## Zaj és levegőminőség

Minden terv előzetes becslést ad arról, hogyan hat a zajra és a NO2-re a változás két oldalán:

- **A szuperblokkokon belül** a zaj az eltávolított átmenő forgalommal csökken: feleakkora forgalom körülbelül 3 dB-lel csendesebb. A 30 km/h-s korlátozás további 1–3 dB-t vesz le azokon az utcákon, ahol ma 30 km/h fölötti a megengedett sebesség. A NO2 annyival csökken, amennyi a forgalom csökkenésének és a helyi forgalom feltételezett részarányának a szorzata (az utcaszintű NO2 30–60%-a).
- **A főutakon** az átterelt forgalom növeli a zajt. A legalább 3 dB-lel hangosabb utak, vagyis ahol a forgalom nagyjából megduplázódik, érezhetően hangosabbnak számítanak.

A 2026. augusztusi, kis cellás terv szerint (azóta nem futtattuk újra) a szuperblokkok belseje átlagosan körülbelül 1–2 dB-lel lesz csendesebb, 4–7%-kal kevesebb NO2-vel. Sok belső utcában már ma is 30 km/h a korlátozás, ezért a sebesség változása ott keveset tesz hozzá. Egyetlen főút sem lesz 3 dB-lel hangosabb (a legnagyobb növekedés 2,7 dB). Alapértelmezés szerint a forgalmas lakóutcák szűrőkkel a szuperblokkokon belül maradnak, és a nagy cellákat kettéosztó csendes utcák is kapnak szűrőt, így szinte egyetlen lakóutca sem visel átterelt forgalmat (a forgalmi becslés felsorolja, amelyik mégis). A „Keep busy residential streets inside superblocks” (A forgalmas lakóutcák maradjanak a szuperblokkokon belül) beállítás kikapcsolásával a régebbi működés állítható vissza. Ezek viszonylagos változások, nem zajtérkép és nem terjedési modell; mielőtt bárki számot idézne belőlük, vesse össze a NO2-részarányt az OKIR mérőállomásaival.

## Budapesti eredmények

A 2026. december 25-i futtatás alapbeállításokkal, a pontos közigazgatási poligonon ([részletes jegyzetek](docs/research/december-2026-runs.hu.md), [tanulmány](docs/paper/szuperblokkok-budapest.pdf)):

| Eredmény | Érték |
| --- | ---: |
| Környékek a főutak között | 582, a nyolc legnagyobb terület felosztása után |
| Már ma sincs bennük átmenő útvonal | 208 |
| Lezárások | 2284 (2051 poller, 198 buszkapu, 35 célforgalmi kapu), mindegyik az utcájával és a sarkaival együtt [egy táblázatban](docs/research/runs-2026-12/plan/closures.csv) |
| Lezárások egy lezárásra szoruló környéken, medián | 5 |
| Utcatömbök, amelyeknek a lezárásai bizonyítottan a legolcsóbbak | 606-ból 598 |
| Talált, majd megmaradt átmenő útvonalak | 27 445, majd 0 |
| Külön ellenőrzésben megmaradt átmenő útvonal | 19 075 csomópontpárból 0 |
| Csomópontok, amelyek elvesztik minden szabályos autós be- vagy kihajtásukat | 24 496-ból 0 |
| Helyek, ahol a térkép hibája megváltoztatná a tervet | 382, [felsorolva](docs/research/runs-2026-12/sites-to-check.csv), a legfontosabbal az elején |
| Kiadási állapot | `model_only`; nincs forgalomszámlálás és címadatbázis |
| Futási idő | 9 perc a `--rounds 40` beállítással; az alapértelmezett 12 kör gyorsabb, de kevesebb utcatömbre ad bizonyítást |

A teljes terv utcáról utcára, minden környéknek külön tervlappal, a [tervkönyvben](docs/plan-book/README.hu.md) található, a hatása pedig egyetlen nyomtatható [térképlapon](docs/map-sheet/README.hu.md).

## Bizonyítékok megadása

A forgalmi CSV-ben az `osm_id,volume_vph,source,observed_at` oszlopoknak kell szerepelniük. A JSON ugyanezt objektumok tömbjeként tartalmazhatja. A `volume_vph` a megfigyelési időszakban mért óránkénti járműszám.

A mért adatoknak a fizikai úthossz legalább 80%-ára kell illeszkedniük, hogy teljesítsék a megvalósítás feltételét. A ritkább megfigyelések is vezérlik a mért forgalmon alapuló főútmódot, de az eredményhez csatolt hiánylista megadja a tényleges lefedettség hiányát.

A Telraam lakossági számlálásai (CC BY 4.0) pótolhatják a hatósági számlálásokat, ahol azok hiányoznak. A `POST /api/v1/evidence/import/telraam` (admin kulccsal) a Telraam API órás jelentését fogadja, és forgalmi megfigyeléseket ad vissza: szakaszonként egyet, az autók és a nehéz járművek legforgalmasabb órájára. A Telraam már korrigálja a számlálást az érzékelő kieséseivel; az 50%-nál kisebb rendelkezésre állású órák kimaradnak, és ha egy útra több szakasz is esik, a legforgalmasabb marad meg. A szakaszokat egy `segment_id,osm_id` CSV köti az OSM-utakhoz, vagy az eszköz a Telraam-szakaszok GeoJSON-fájlja és egy befoglaló téglalap alapján a legközelebbi, 25 méteren belüli utcához illeszti őket. Ahol az eredmények megjelennek, fel kell tüntetni a Telraamot forrásként.

Mintafájlok: [`examples/traffic-observations.csv`](examples/traffic-observations.csv) és [`examples/access-targets.geojson`](examples/access-targets.geojson).

A behajtási adatok `Point` elemekből álló GeoJSON `FeatureCollection` formában adhatók meg. Minden elemnek lehet `id`, `kind` és `label` mezője; a `kind` értéke `address`, `parcel`, `building`, `emergency` vagy `delivery`. Az üzemeltetőnek meg kell neveznie a forrást, és kifejezetten igazolnia kell, hogy a feltöltött lista teljes, mielőtt az teljesítheti a hiteles behajtási adatok feltételét.

![A pontos budapesti határ és a bizonyítékok megadása](docs/screenshots/budapest-evidence-inputs.png)

A terv elkészülte után az API egy SHA-256 `plan_id` azonosítót rendel a terv megváltoztathatatlan tartalmához. A `POST /partition/review` a `transport_engineering` és a `site_inspection` igazolásait fogadja, és elutasítja azokat a felülvizsgálatokat, amelyeknek a `plan_id` értéke nem egyezik a beküldött felosztáséval. Minden igazolás rögzíti a felülvizsgálót, a szervezetet, a felülvizsgálat dátumát és a hivatkozást. Az igazolás megléte ellenőrizhető adateredet; a szoftver nem talál ki, nem következtet ki és nem hitelesít szakmai jogosultságot.

A városléptékű geometriai műveletek futtatásonként egyetlen területtartó vetületi átalakítót, a cellák besorolásához Shapely élindexet, a cellák szomszédságához térbeli indexet használnak. A nagy, topológián alapuló tartalék futtatások legfeljebb 128 csomóponttal közelítik a központiságot; a mért forgalmon alapuló futtatások teljesen kihagyják a központiság számítását.

## Felület

A jobb oldali tervező egyetlen munkafolyamatot futtat: **Analyze entire city** (Az egész város elemzése). Az eredmények:

- a modell állapota, a bizonyítékok eredete, a kiadást gátló hiányok és a közigazgatási határ lefedettsége;
- a cellák közötti forgalomnak fenntartott határoló úthálózat;
- a behajtást érintő változások száma típusonként;
- utcánkénti beavatkozási lista utcanévvel és koordinátákkal;
- figyelmeztetés, ha egy megadott cím, telek vagy szolgáltatás elveszti az odautat vagy a visszautat;
- kapcsolók a belépési irányok és az utcai beavatkozások megjelenítéséhez;
- útvonalpróba, amely a cellák közötti utakat a határoló utakra küldi.

Az alaptérkép alapértelmezés szerint az OpenStreetMap kulcs nélküli raszterszolgáltatása. A `VITE_OSM_TILE_URL` más, OSM-mel kompatibilis raszteres csempeszolgáltatást állít be, a `VITE_BASEMAP_STYLE_URL` pedig vektoros stílust, például az OpenFreeMap kulcs nélküli `https://tiles.openfreemap.org/styles/positron` stílusát.

## Felépítés

### Háttérrendszer

- Python 3.12 és FastAPI
- OSMnx, NetworkX, GeoPandas, Shapely és PyProj
- szerver által küldött események (SSE) az előrehaladás jelzésére
- korlátozott méretű elemző munkáskészlet és ügyfelenkénti kéréskorlát
- atomi fájlírás a gyorsítótárba és korlátozott memóriabeli gyorsítótár a felosztásoknak

### Felhasználói felület

- React 19, TypeScript és Vite
- MapLibre az OpenStreetMap rasztercsempéihez
- deck.gl az út-, poligon-, jel- és útvonalrétegekhez
- azonos eredetű `/api` proxy fejlesztéskor és az éles nginx-változatban

## Helyi fejlesztés

Szükséges: Python 3.12, Node.js 22 és npm.

Háttérrendszer:

```bash
cd backend
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
cp .env.example .env
uvicorn app.main:app --reload
```

Felület, egy második terminálban:

```bash
cd frontend
npm ci
cp .env.example .env
npm run dev
```

Ezután nyissa meg a `http://localhost:5173` címet. Az API dokumentációja a `http://localhost:8000/docs` címen érhető el.

## Docker Compose

```bash
docker compose up --build
```

Ezután nyissa meg a `http://localhost:5173` címet. A felület nginx-konténere továbbítja az API- és SSE-forgalmat a nem root felhasználóval futó háttérkonténernek. A háttérrendszer portja szándékosan nem érhető el a gazdagépről.

## Beállítások

Másolja le a [`backend/.env.example`](backend/.env.example) és a [`frontend/.env.example`](frontend/.env.example) fájlt.

| Változó | Alapérték | Szerepe |
| --- | --- | --- |
| `VITE_API_URL` | `/api/v1` | A háttérrendszer API-jának alapcíme |
| `VITE_OSM_TILE_URL` | `https://tile.openstreetmap.org/{z}/{x}/{y}.png` | A raszteres alaptérkép címsablonja |
| `VITE_BASEMAP_STYLE_URL` | nincs beállítva | Vektoros alaptérképstílus, például az OpenFreeMap `https://tiles.openfreemap.org/styles/positron` stílusa; ha nem töltődik be, a raszteres alaptérkép lép a helyébe |
| `NOMINATIM_USER_AGENT` | a projekt azonosítója | Azonosítja a címkeresési kéréseket |
| `NOMINATIM_MIN_INTERVAL_SECONDS` | `1.0` | A címkeresések összesített időköze |
| `MAX_BBOX_SPAN_DEGREES` | `0.5` | A legnagyobb szélességi/hosszúsági kiterjedés |
| `MAX_BBOX_AREA_KM2` | `2500` | A befoglaló téglalap legnagyobb közelítő területe |
| `ANALYSIS_MAX_WORKERS` | `2` | A hálózatelemző munkafolyamatok száma |
| `ANALYSIS_MAX_CONCURRENT_REQUESTS` | `2` | Egyidejű, számításigényes kérések |
| `ANALYSIS_RATE_LIMIT_PER_MINUTE` | `6` | A számításigényes kérések ügyfelenkénti korlátja |
| `PARTITION_CACHE_MAX_ENTRIES` | `8` | A felosztások memóriabeli gyorsítótárának mérete |
| `PARTITION_CACHE_TTL_SECONDS` | `3600` | A felosztások gyorsítótárának élettartama |
| `ADMIN_API_KEY` | nincs beállítva | Engedélyezi a gyorsítótár hitelesített karbantartását |
| `OSM_EXTRACT_PATH` | nincs beállítva | Helyi `.osm.pbf`, `.osm` vagy `.osm.bz2` kivonat; az autós hálózat ebből töltődik be az Overpass helyett |


### Utcaadatok internet nélkül

A városléptékű futtatások a nyilvános Overpass API-val lassúak és korlátozottak. Állítsa az `OSM_EXTRACT_PATH` változót egy ingyenes OpenStreetMap-kivonatra, és az úthálózat abból a fájlból töltődik be. Jó forrás a Geofabrik [magyarországi kivonata](https://download.geofabrik.de/europe/hungary.html) vagy a kisebb [BBBike Budapest](https://download.bbbike.org/osm/bbbike/Budapest/) kivágat. A betöltő ugyanazokat az utakat tartja meg a kért területen, mint az OSMnx `drive` szűrője, így a tervek egyeznek az Overpass-letöltésből készültekkel. A kiegészítő rétegek (iskolák, állomások, közösségi közlekedési vonalak) továbbra is az Overpassból jönnek. Docker Compose esetén csatolja a fájlt a háttérkonténerhez, és a változót az ottani útvonalra állítsa.

### Lakosok szuperblokkonként

Ha a `POPULATION_PATH` egy népességrácsra mutat, minden terv megszámolja az egyes szuperblokkok lakóit, a szuperblokkokban élők arányát a terület lakói között, és azt, hányan élnek közösségi közlekedéssel rosszul ellátott szuperblokkban. A mintaterületek rangsora ilyenkor az utcasűrűség helyett a hektáronkénti lakosszámot használja, így a sűrűn lakott környékek kerülnek előre. Az Európai Bizottság ingyenes [GHS-POP](https://human-settlement.emergency.copernicus.eu/download.php?ds=pop) rácsa (CC BY 4.0, 100 méteres cellák) egyetlen csempével lefedi Budapestet; a GeoTIFF bármelyik vetületben letölthető. A `lon,lat,population` oszlopokból álló CSV is megfelel.

### Nyílt adatok a forgalomhoz, a levegőhöz és a zajhoz

A `backend/scripts/fetch_open_data.py` letölti azokat a rétegeket, amelyek egy Overpass-letöltésből hiányoznak. Regisztráció nélkül elérhető nyilvános forrásokat használ, és olyan fájlokat ír, amelyekre a beállítások mutatnak: a lakosokat a Meta 30 méteres HRSL-rácsából (`POPULATION_PATH`), az Overture Maps helyeiből és épületeiből becsült munkahelyeket (`JOBS_PATH`), a tűzoltó- és mentőállomásokat és az iskolákat (`FACILITIES_PATH`), az OpenStreetMap kanyarodási korlátozásait az Overture-ön keresztül (`TURN_RESTRICTIONS_PATH`), a szolgáltató GTFS-adatait (`GTFS_PATH`; ennek útvonalrajzai megadják azt is, mely utcákon járnak buszok, trolibuszok és villamosok, a menetrendje pedig azt, mennyire lassul le az egyes főutak forgalma csúcsidőben), a levegőminőség-mérő állomások éves NO2-értékeit az OpenAQ archívumából (`AIR_QUALITY_STATIONS_PATH`), valamint két fájlt a lenti ellenőrzésekhez: `roads.json` (újabb utcatérkép, szervizutak, TomTom-utak, városrészhatárok) és `street_use.json` (gyalogutak, átkelők, üzletek). Ezekkel a tervek akkor is nyitva tartják a buszútvonalakat és ellenőrzik az intézményeket, ha az Overpass nem érhető el, a forgalmi szimulátor pedig lakóhelyekből és munkahelyekből állítja elő az utazásokat.

A forgalmi szimulátor (`POST /api/v1/simulation/capacity`) kanyarodásonként keres útvonalat: érvényesek az OSM kanyarodási korlátozásai, megfordulni csak zsákutca végén lehet, és minden kanyarodás a csomópontjára jellemző késleltetéssel jár (irány szerinti jelzőlámpa, elsőbbségadás az alárendelt útról). A kamerás célforgalmi kapuk nyitva maradnak a lakóknak, így az átmenő forgalom elkerüli őket, de senki sincs elvágva. Az utazások ott is belépnek és kilépnek, ahol főutak metszik a városhatárt. Ha vannak közzétett számlálások (`settings.traffic_counts`), a szimulátor ezekhez illeszti az utazások számát, a torlódási görbét és megszámolt utcánként egy-egy késleltetést; a budapesti hidak számlálásai a `backend/scripts/budapest_counts.json` fájlban vannak. Az illesztés túl durva az egyes lakóutcákhoz. Az utazások száma rugalmasan követi a terv okozta menetidő-változást (az alapérték -0,5), így az eredmény a változatlan kereslet legrosszabb esetét és azt is mutatja, amikor néhány utazás elmarad. A választható behajtási díj (`settings.entry_charge`: egy díjövezet poligonja és egy ár) három további esetet ad: csak a díjat, a díjat a tervvel együtt, és mindkettőt újra a rugalmassági tartomány alsó és felső végén. Az útvonalak időként veszik figyelembe a díjat, az idő pénzértéke alapján, így az átmenő forgalom megkerülheti az övezetet, a behajtó utazások száma pedig olyan rugalmassággal csökken az általánosított költségükkel, amelyet London, Stockholm, Göteborg, Milánó és New York adataihoz illesztettünk (`docs/research/congestion-charging.md`, angolul). Az övezet lakói és a mentesített járművek egy része nem fizet. Az alkalmazás felkínálja a budapesti Hungária körúti övezetet, ha a terv odáig ér. Az `app/services/impact/environment.py` a szimulált forgalomból és sebességekből NO2-t (az út menti és a városi szintű kibocsátást az állomások mért éves átlagaihoz illesztve) és csúcsórai zajt (CNOSSOS-EU) számol, és megszámolja a lakosokat az otthonuknál mért szintek szerint.

### Miben tévedhet a térkép, és mi mást változtat meg a terv?

Négy parancsfájl olvassa be a `backend/scripts/run_budapest.py plan` által elmentett tervet:

- A `check_map_data.py` elrontja a térképet mindazokkal a hibákkal, amelyek előfordulhatnak benne (hiányzó átjárók, néhány méteres hézagok, zárt kapuk, lehetetlen kanyarodási tilalmak és más hibák), a terv lezárásaival újra keres, és CSV-be írja azokat a helyeket, ahol az eredmény megváltozik, a legsúlyosabbal az elején. Ezeket építés előtt fel kell keresni.
- A `propose_divisions.py` vonalakat javasol a nagyon nagy területek felosztására a városrészek határa, a folyók és a beépített terület széle mentén, de sohasem átmenő útvonalon keresztül. Az `--apply` a jóváhagyott vonalakat beírja a tervbe.
- Az `assess_street_use.py` megadja, mit jelent a terv a gyaloglásnak, a kerékpározásnak, a parkolásnak és az áruszállításnak.
- A `describe_plan.py` minden lezárást kiír az utcájával, a sarkaival, a típusával és a költségével, és építési sorrendbe állítja a környékeket. A [`docs/plan-book`](docs/plan-book/README.hu.md) ebből készít könyvet, környékenként egy-egy tervlappal, valamint táblázatot, magyarul és angolul. A [`docs/map-sheet`](docs/map-sheet/README.hu.md) egyetlen nyomtatott A0-s lapon mutatja meg, mit tesz a terv a várossal és a forgalmával.

Az `update_streets.py` az OpenStreetMap napi változásfájljaiból frissít egy elmentett Overpass-választ arra az esetre, ha egyetlen Overpass-kiszolgáló sem érhető el.

### Gyaloglás a közösségi közlekedésig

Minden terv megadja, mennyit gyalogolnak a lakók az egyes szuperblokkok utcáitól egy busz-, villamos-, metró- vagy vasúti megállóig, 400 méteres küszöbbel. Az a szuperblokk, amelynek a belső utcahosszából kevesebb mint a fele esik ezen belülre, rosszul ellátott jelölést kap, mert az autók kiszorítása a határoló utakra csak ott működik, ahol az emberek helyette közösségi közlekedéssel járhatnak. A megállók alapértelmezés szerint az OpenStreetMapből jönnek. Ha a `GTFS_PATH` egy GTFS-adatállományra mutat (a zipre vagy a benne lévő `stops.txt` fájlra), például a BKK ingyenes [budapesti állományára](https://go.bkk.hu/api/static/v1/public-gtfs/budapest_gtfs.zip), akkor az eszköz a szolgáltató teljes peron- és metróbejárat-listáját használja.

## API

Az alkalmazás minden végpontja az `/api/v1` alatt van:

| Metódus | Végpont | Szerepe |
| --- | --- | --- |
| `GET` | `/search` | Helykeresés a Nominatimmal |
| `GET` | `/search/reverse` | Fordított címkeresés |
| `POST` | `/network` | Úthálózat letöltése és besorolása |
| `POST` | `/analyze` | A régi jelöltelemzés kompatibilitási végpontja |
| `POST` | `/analyze/stream` | A régi jelöltelemzés SSE-előrehaladással |
| `POST` | `/partition` | Felosztás és úthálózat készítése |
| `POST` | `/partition/stream` | Felosztás készítése SSE-előrehaladással |
| `POST` | `/partition/review` | A két utólagos felülvizsgálati igazolás alkalmazása egy pontos tervazonosítóra |
| `POST` | `/route` | Útvonalkeresés, választhatóan megadott felosztással |
| `GET` | `/optimize/size` | Célméret ajánlása |
| `GET` | `/cache/stats` | A gyorsítótár nem érzékeny statisztikái |
| `DELETE` | `/cache` | A gyorsítótár ürítése; `X-Admin-Key` kell hozzá |
| `POST` | `/cache/cleanup` | A lejárt bejegyzések törlése; `X-Admin-Key` kell hozzá |

A `GET /health` a hitelesítés nélküli állapotellenőrzés.

## Minőségellenőrzés

```bash
cd backend
.venv/bin/ruff check app tests
.venv/bin/ruff format --check app tests
.venv/bin/pytest
.venv/bin/pip-audit -r requirements.txt

cd ../frontend
npm test -- --run
npm run lint
npm run build
npm audit
```

## Licenc

GPL-3.0. Lásd: [LICENSE](LICENSE).
