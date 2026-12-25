# A bizonyítékok áttekintése, 2026. december

*[English version](evidence-review-2026-12.md)*

Mit mond a friss kutatás a módszer egyes részeiről, és mi változott meg emiatt az eszközben. Az olvasás napja 2026. december 24., a hangsúly a 2024 és 2026 közötti munkákon van. Az új futtatások eredményei a `december-2026-runs.hu.md` fájlban vannak.

## Mi változott?

| Rész | Korábban | Most | Miért |
| --- | --- | --- | --- |
| A lezárások kiválasztása | Mohó módszer: a legforgalmasabb utca lezárása, majd ismétlés | Egészértékű program menet közben előállított feltételekkel, utcatömbönként megoldva, bizonyított alsó korláttal | Az implicit lefogó halmaz módszere: [Moreno-Centeno és Karp 2013](https://doi.org/10.1287/opre.1120.1139) |
| A csomópontokban elvesztett idő | Az útvonalkeresés figyelmen kívül hagyta | A jelzőlámpa, az elsőbbségadás és a balra kanyarodás minden útvonalon időbe kerül | Pusztán a sebességhatárokkal a menetidő 21%-a hiányzik, a kanyarodásokkal és a forgalomirányítással együtt 8%: [Boeing és Zhou 2026](https://doi.org/10.1080/13658816.2026.2628193) |
| A főutak torlódása | Mindenhol ugyanaz az 1,5-ös szorzó | Minden út a saját csúcsidei késleltetését kapja a buszmenetrendből | A menekülőutak az egyes főutak torlódását követik: [Fonseca-Zamora és mások 2026](https://robinlovelace.net/publications/fonseca-zamora-ratruns-2026/), Computers, Environment and Urban Systems 129:102488. A menetrendek kerekítettek és interpoláltak, ezért 3 km-en hasonlítjuk össze őket: [Kalika és Kalika 2026](https://doi.org/10.32866/001c.175711) |
| Kanyarodási tilalmak | Csak a főutakon | Minden utcán | A decemberi újraértékelésből ismert hiányosság |
| Sérülések a területen belül | Sebességalapú hatványmodell, legfeljebb 74%-kal kevesebb | A mért értékhez arányosítva: 35%-kal kevesebb (29–40%), mintegy 47%-kal kisebb forgalom mellett | [Furlong és mások 2025](https://doi.org/10.1136/ip-2024-045571), 113 londoni beavatkozás |
| Zaj | Brit CRTN, 1988 | CNOSSOS-EU a 2021-es együtthatókkal | [(EU) 2021/1226 felhatalmazáson alapuló irányelv](https://eur-lex.europa.eu/eli/dir_del/2021/1226/oj) |
| Hogyan lassulnak le az utcák a forgalmi modellben | Amerikai autópályák görbéje (0,15, 4) | Az a görbe, amelyet a Transport for London a saját számlálásaihoz illesztett (2-es kitevő); az erősségét továbbra is a TomTom csúcsidei adata állítja be | [Casey és mások 2020](https://doi.org/10.1017/dce.2020.18), akik 24 londoni helyszínen próbálták ki |
| Zöldidő a jelzőlámpáknál | Minden lámpa felezi az utca kapacitását | A kereszteződő utcák a sávonkénti forgalmuk arányában osztoznak a periódus 90%-án, és zöldben sávonként óránként 1900 autó halad át | Webster 1958; az 1900 a Highway Capacity Manual alapértéke, [az FHWA is ezt használja](https://www.fhwa.dot.gov/ohim/hpmsmanl/appn5.cfm) 0,45-os zöldaránnyal a főutakon, és itt két egyforma utca éppen ennyit kap |
| Útvonalválasztás a forgalmi modellben | Mindenki a leggyorsabb útvonalon megy | Az autósok csoportjai rosszul ítélik meg az utcákat, olyan hibával, amelynek a szórásnégyzete az utca menetidejével nő (13% egy 10 perces útvonalon; a számlálások megnézése előtt állítottuk be, nem hangoltuk) | [Nielsen 1997](https://orbit.dtu.dk/en/publications/on-the-distribution-of-the-stochastic-component-in-sue-traffic-as/) |

Amikor a forgalmi modellt összevetettük ezekkel a bizonyítékokkal, magában a modellben is hibák kerültek elő. A buszmenetrend független képet ad arról, hol torlódnak a főutak, a modell pedig máshová tette a sorokat: az elvesztett idejének 62%-a 20 utcára jutott.

- **A fel- és lehajtók** alapértékre, sávonként óránként 600 autóra estek vissza. Most az útosztályuk kapacitását kapják; a Highway Capacity Manual egy egysávos fel- vagy lehajtónak 1800-at vagy többet ad.
- **A kívülről érkező utazásokat** pusztán az útszélesség osztotta el a belépési pontok között. Az M0-s és a Péceli útba vezető 3103-as út csomópontja kapta a 22%-ukat. Az M5-ös egyet sem kapott, mert a pályái a térkép szélén véget érnek. Most minden belépési pont annyit kap, amennyit a mögötte lévő főutak be tudnak vinni a városba, az összes belépési ponttal együtt számolva (maximális folyam).
- **Az autópályák** a forgalmi összegzésben a lakóutcákhoz számítottak. Most főutak.
- **A jelzőlámpák** az előttük lévő teljes út kapacitását felezték. Az Árpád hídon kevesebb autó fért át, mint amennyit a BKK számol rajta, így a modell a város elvesztett idejének a felét a hidakra tette, és kitalált, félórás késleltetés kellett ahhoz, hogy az autósok ne a Szabadság hidat válasszák. Ezt váltja fel a fenti táblázat szabálya.

## Fő megállapítások

**Forgalom**
- Telefonos nyomvonalak hét északkelet-londoni csökkentett forgalmú lakónegyedben: a belső forgalmi index -0,56 (95%-os intervallum: -0,61 és -0,51 között, nagyjából a forgalom fele), a határoló utakon -0,08 (-0,15 és 0,00 között), a lakók területről kivezető autós útjai mintegy -21%, a korábban áthajtó autósok útjai mintegy 14%-kal hosszabbak. [Zhang és mások 2026](https://doi.org/10.1016/j.tra.2026.105047), Transportation Research A 211:105047.
- Menetidők a határoló utakon, öt londoni beavatkozás: +8,6% az első évben (2,6–15,0%), a második évtől jellemzően ismét a régi szinten. Furlong és mások 2026, SSRN 6795014 (preprint).
- Barcelona, sávot vesztett utcák: -14,8% a város többi részéhez képest, a szomszédos utcák +0,7%, a teljes hatásterület -4,1%. [Nello-Deakin 2022](https://doi.org/10.1016/j.cstp.2022.11.003).
- A lakók tapasztalata Londonban: a beavatkozásokon belüli utak az első évben 1–2 perccel hosszabbak, a torlódás a 2–3. évre megszűnik. [Larrington-Spencer és mások 2026](https://doi.org/10.3310/GJEV0805).

**Biztonság**
- 113 londoni beavatkozás, 2012–2024: a belső sérülések -35% (29–40%), a halálos és súlyos sérülések -37% (24–48%), a határoló utak -2% (-5 és +2% között). A javulás eltűnik ott, ahol a beavatkozást visszavonják. [Furlong és mások 2025](https://doi.org/10.1136/ip-2024-045571).
- Balesetek sérültjei a szűrt mellékutcák és a főutak csomópontjaiban: -14% (-21 és -8% között). [Furlong és mások 2025](https://doi.org/10.32866/001c.143455).

**Zaj és levegő**
- Az Eixample zöld tengelyei, hét állomás, 2022–2023: a napi átlag -3,1 dB. [Nello-Deakin és mások 2026](https://doi.org/10.1080/23748834.2026.2616563).
- A WHO HRAPIE-2 jelentése (2025): 9,5%-kal több haláleset 10 µg/m³ PM2.5-re és 5,0%-kal több 10 µg/m³ NO2-re. A 2030-tól érvényes uniós határértékek 10 és 20 µg/m³ (2024/2881 irányelv).

## Megnéztük, de nem használjuk

- **Mesterségesen előállított ingázási mátrixok** (ODGen és WEDAN, ICLR 2025; 1625 várost lefedő világméretű készlet, Scientific Data 2026). Szintetikusak, nem kifejezetten autós adatok, és az Egyesült Államokon kívül gyengén ellenőrzöttek: az Egyesült Királyságra átvíve az ingázók közös része 0,49.
- **Egészségügyi hatásbecslés a HRAPIE-2 alapján.** A NO2 modellezett változása többszörösen kisebb a NO2-modell hibájánál, ezért a halálesetek száma kitaláció volna.
- **Öt londoni beavatkozás modellezett levegőminősége** (Khreis és mások 2026, Environmental Research, doi 10.1016/j.envres.2026.125093). A kiadó oldalát nem tudtuk elolvasni, ezért nem idézünk belőle eredményt.
- **Utcaszintű sebességek vagy számlálások Budapestre.** A BKK számlálói 2025-ben nagyjából 2%-kal kisebb hétköznapi forgalmat mutatnak, mint 2024-ben, de sem a sebességek, sem az utcánkénti számlálások nem érhetők el nyílt fájlként.
