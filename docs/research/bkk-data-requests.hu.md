# Adatigénylések a BKK-hoz (tervezetek, az EFM felhasználói nyilatkozatához igazítva 2026. november 5-én)

*[English version](bkk-data-requests.md)*

Két igénylésről van szó. Az első a BKK modelloldalán található űrlapon megy be
(https://bkk.hu/rolunk/forgalmi-adatok-diagramok/egyseges-forgalmi-modell/ → „adatigénylő űrlap”,
https://forms.office.com/e/a4JAqQ2157). A második közérdekű adatigénylés a 2011. évi CXII. törvény
(Infotv.) 28. §-a alapján, a BKK közérdekű adatokért felelős kapcsolattartójának címezve, akinek
az elérhetősége itt található: bkk.hu → Átláthatóság → Közérdekű adatok. Küldés előtt a szögletes
zárójelben lévő mezőket ki kell tölteni.

A két levél szövege szóról szóra azonos az angol változatban lévővel.

---

## 1. Az EFM 3.0 modelladatai (űrlap)

**Tárgy:** Adatigénylés az Egységes Forgalmi Modellből (EFM 3.0) – kutatási célra

Tisztelt BKK Modellezési Osztály!

Független kutatóként a budapesti szuperblokk-hálózat (forgalomcsillapított lakóterület-csoportok)
hatásait vizsgálom egy nyílt forráskódú eszközzel (https://github.com/tgergo1/Superblocker,
GPL-3.0), és az eredményeket tudományos cikkben publikálom. A modellünk jelenleg nyílt adatokra
épülő gravitációs keresletet használ, amit az EFM adataival szeretnénk kalibrálni és ellenőrizni.

Az alábbi adatokat kérem GIS-ben feldolgozható formában (shapefile/GeoPackage/CSV), a
legfrissebb (EFM 3.0) állapot szerint:

1. A forgalmi körzetek határai és azonosítói (Budapest és agglomeráció).
2. A reggeli csúcsórai (és ha van, napi) **személygépkocsi** körzetközi mátrix (OD mátrix).
3. Ugyanez közösségi közlekedésre, kerékpárra és gyaloglásra, vagy a körzetpáronkénti
   módválasztási arányok.
4. A modellezett közúti hálózat a szakaszonkénti ráterhelt forgalommal (jármű/óra,
   csúcsóra), kapacitással és szabad sebességgel.
5. Röviden: a módválasztási modell paraméterei (rugalmasságok, időérték), ha közölhetők.

**Az adatok felhasználásáról (az EFM felhasználói nyilatkozatához kapcsolódóan):**

- Az adatokat kizárólag a fent leírt feladatra használom: a Superblocker forgalmi modelljének
  kalibrálására és ellenőrzésére, valamint egy tudományos cikk elkészítésére.
- Az átadott EFM adatokat (mátrixokat, hálózati terheléseket) nem teszem közzé, nyilvános
  tárhelyre (pl. a GitHub-tárolóba) nem töltöm fel, és harmadik személynek nem adom tovább.
  Az adatokat saját gépemen tárolom.
- **Engedélyt kérek** arra, hogy az adatokból származtatott, **aggregált eredményeket**
  (pl. az utazási idő és a hálózati kapacitás változása, kalibrációs mutatók, összesített
  táblázatok és ábrák) a cikkben és a projekt dokumentációjában a BKK forrásként való
  feltüntetésével publikáljam. A publikálás előtt szívesen megküldöm a kéziratot
  véleményezésre.
- **Engedélyt kérek** arra is, hogy az adatok feldolgozásához felhőalapú elemzőeszközöket
  (felhőben futó számítási környezetet és mesterséges intelligencián alapuló
  elemzőszolgáltatást) használjak. Ezek az adatokat csak a feldolgozáshoz kapják meg,
  nem teszik közzé.
- A származtatott eredményeket a feladat befejezésekor megküldöm a BKK részére.

Köszönettel:
[Név] · [e-mail] · [telefon]

*Összefoglalás:* a levél az EFM 3.0 körzeteit, a reggeli csúcs autós körzetközi mátrixát, a közösségi
közlekedés, a kerékpár és a gyaloglás mátrixait vagy a módválasztási arányokat, a ráterhelt közúti
hálózatot (szakaszonkénti forgalom, kapacitás, szabad sebesség) és a módválasztási paramétereket
kéri. A BKK felhasználói nyilatkozatával összhangban vállalja, hogy az adatokat csak erre a feladatra
használja, nem teszi fel nyilvános tárhelyre, nem adja tovább harmadik félnek, és visszaküldi a
származtatott eredményeket. Két engedélyt kér: az összesített, származtatott eredmények közlését a
BKK megnevezésével (a kézirat előzetes megküldésével), valamint az adatok feldolgozását felhőalapú
és mesterséges intelligencián alapuló elemzőeszközökkel.

---

## 2. A közúti számlálók adatai (közérdekű adatigénylés)

**Tárgy:** Közérdekű adatigénylés – Budapest Közút forgalomszámláló adatai

Tisztelt Budapesti Közlekedési Központ Zrt.!

Az információs önrendelkezési jogról és az információszabadságról szóló 2011. évi CXII. törvény
28. §-a alapján az alábbi közérdekű adatok kiadását kérem elektronikus formában (CSV vagy XLSX):

1. A bkk.hu „Közúti mérőeszközök adatai” oldalán megjelenített forgalomszámláló eszközök
   (indukciós hurkok és kamerák) listája: azonosító, helyszín neve, koordináták, mért irány,
   sávok száma.
2. Ezen eszközök mért forgalma **órás (vagy 15 perces) bontásban**, irányonként, 2024. január 1.
   és 2025. december 31. között; ha elérhető, járműkategória szerint.
3. A Duna-hidak keresztmetszeti forgalma ugyanebben a bontásban.

Amennyiben az órás bontás nem áll rendelkezésre, a napi értékeket kérem a fenti eszközökre
és időszakra.

Az adatokat elektronikus úton, a fenti e-mail-címre kérem megküldeni.

Tisztelettel:
[Név] · [lakcím vagy e-mail] · [dátum]

*Összefoglalás:* közérdekű adatigénylés a bkk.hu oldalon megjelenített Budapest Közút-számlálók
listájára (azonosító, név, koordináták, irány, sávok), az irányonkénti órás vagy 15 perces
forgalmukra 2024–2025-re, valamint a Duna-hidak számlálásaira; ha ez nincs meg, a napi értékekre.
