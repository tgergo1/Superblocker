"""A tervkönyv és a munkafüzet szövegei magyarul: the words of the plan book in Hungarian.

Holds the same names as ``english.py``. Street names take their endings here ("a Mikó utcán át"),
so a kind of street that ``ENDINGS`` does not know yet falls back to a form without one.
"""

from __future__ import annotations

import datetime as dt
import re

from names import DISTRICTS, LONGEST_SAVING_S, NO_NAME, NO_NAME_MAIN, STREET_END, safe

LANGUAGE = "hu"
SPACE = "\u00a0"

# Numbers and lists


def count(value: float) -> str:
    """Groups of three from five digits on, and a decimal comma."""
    grouped = f"{value:,}" if abs(value) >= 10_000 else str(value)
    return grouped.replace(",", SPACE).replace(".", ",")


def euro(value: float) -> str:
    return f"{count(round(value))}{SPACE}€"


def millions(value: int) -> str:
    return f"{value} millió €" if value else "0"


def share(value: float) -> str:
    return f"{value:.0%}"


MONTHS = (
    *("január", "február", "március", "április", "május", "június"),
    *("július", "augusztus", "szeptember", "október", "november", "december"),
)


def date(day: dt.date) -> str:
    return f"{day.year}. {MONTHS[day.month - 1]} {day.day}."


def part_of(some: int, whole: int) -> str:
    return f"{some} / {whole}"


def listed(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " és " + items[-1]


# Names, with their article and endings

UNNAMED = {
    NO_NAME: "névtelen utca",
    NO_NAME_MAIN: "névtelen főút",
    STREET_END: "az utca vége",
    "a road without a name": "névtelen út",
}
# On it, from it and onto it.
ENDINGS = (
    ("utca", "utcán", "utcáról", "utcára"),
    ("útja", "útján", "útjáról", "útjára"),
    ("út", "úton", "útról", "útra"),
    ("tere", "terén", "teréről", "terére"),
    ("tér", "téren", "térről", "térre"),
    ("köz", "közön", "közről", "közre"),
    ("lejtő", "lejtőn", "lejtőről", "lejtőre"),
    ("sora", "során", "soráról", "sorára"),
    ("sor", "soron", "sorról", "sorra"),
    ("parkja", "parkján", "parkjáról", "parkjára"),
    ("park", "parkon", "parkról", "parkra"),
    ("rakpart", "rakparton", "rakpartról", "rakpartra"),
    ("sétány", "sétányon", "sétányról", "sétányra"),
    ("árok", "árkon", "árokról", "árokra"),
    ("dűlő", "dűlőn", "dűlőről", "dűlőre"),
    ("lépcső", "lépcsőn", "lépcsőről", "lépcsőre"),
    ("csoport", "csoporton", "csoportról", "csoportra"),
    ("telep", "telepen", "telepről", "telepre"),
    ("átjáró", "átjárón", "átjáróról", "átjáróra"),
    ("felüljáró", "felüljárón", "felüljáróról", "felüljáróra"),
    ("híd", "hídon", "hídról", "hídra"),
    ("udvar", "udvaron", "udvarról", "udvarra"),
    ("körönd", "köröndön", "köröndről", "köröndre"),
)
ON, FROM, ONTO = range(3)


def name(text: str) -> str:
    """A street or corner as the plan names it, without an article."""
    if text.startswith("road "):
        return f"{text.removeprefix('road ')}. számú út"
    return UNNAMED.get(text, text)


def article(word: str) -> str:
    """ "a" or "az", by the sound that the word starts with."""
    if digits := re.match(r"\d+", word):
        number = digits[0]
        # öt, ötven, ötszáz; egy, ezer, egymillió
        vowel = number[0] == "5" or (number[0] == "1" and len(number) % 3 == 1)
    elif numeral := re.match(r"([IVX]+)\.", word):
        vowel = numeral[1] in ("I", "V")  # első, ötödik
    elif re.match(r"[A-Z]\d", word):
        vowel = word[0] in "AEFILMNORSUXY"
    else:
        vowel = word[0].lower() in "aáeéiíoóöőuúüű"
    return "az" if vowel else "a"


def the(text: str) -> str:
    """A name with its article; a street without a name is "egy névtelen utca"."""
    own = name(text)
    if text == STREET_END:
        return own
    if text in UNNAMED:
        return f"egy {own}"
    return f"{article(own)} {own}"


def bent(text: str, case: int) -> str | None:
    """A name with its article and an ending: on it, from it or onto it."""
    whole = the(text)
    for ending, *forms in ENDINGS:
        if whole.lower().endswith(ending):
            return whole[: -len(ending)] + forms[case]
    return None


def the_district(number: str) -> str:
    """ "az I." and "az V.", "a" before all others."""
    return f"{'az' if number in {'I', 'V'} else 'a'} {number}."


KINDS = {"bollards": "poller", "bus gate": "buszkapu", "resident gate": "célforgalmi kapu"}


def kind(key: str) -> str:
    return KINDS[key]


def stage(number: int) -> str:
    return f"{number}. ütem"


def district(number: str) -> str:
    return f"{number}. kerület" + (f", {DISTRICTS[number]}" if DISTRICTS[number] else "")


def district_row(number: str) -> str:
    return f"{number}. {DISTRICTS[number]}"


def title_of(page: dict) -> str:
    if page["quarters"]:
        return listed(page["quarters"][:2])
    number = page["districts"][0]
    return DISTRICTS[number] or f"{number}. kerület"


def between(page: dict) -> str:
    names = [the(item) for item in page["around"]]
    return f"{listed(names)} között" if len(names) > 1 else f"{names[0]} mellett" if names else ""


# The Hungarian alphabet: long vowels count with short ones, ö and ü are letters of their own.
LETTERS = (
    *("a", "b", "c", "cs", "d", "dz", "dzs", "e", "f", "g", "gy", "h", "i", "j", "k", "l", "ly"),
    *("m", "n", "ny", "o", "ö", "p", "q", "r", "s", "sz", "t", "ty", "u", "ü", "v", "w", "x"),
    *("y", "z", "zs"),
)
SHORT = str.maketrans("áéíóőúű", "aeioöuü")
SOUNDS = re.compile("dzs|cs|dz|gy|ly|ny|sz|ty|zs|.")


def order_of(name: str) -> tuple:
    """Sort key of the Hungarian alphabet; spaces and hyphens do not count."""
    # A doubled digraph is written short: ssz stands for sz and sz.
    full = re.sub(r"(c)(cs)|(g)(gy)|(l)(ly)|(n)(ny)|(s)(sz)|(t)(ty)|(z)(zs)", _twice, name.lower())
    sounds = SOUNDS.findall(re.sub(r"[^\w]", "", full).translate(SHORT))
    ranks = [
        LETTERS.index(s) + 10 if s in LETTERS else int(s) if s.isdigit() else 99 for s in sounds
    ]
    return ranks, name


def _twice(found: re.Match) -> str:
    return 2 * found[0][1:]


# The sheet of a neighbourhood

TITLE = "Szuperblokkok Budapesten: a terv utcáról utcára"
AUTHOR = "Várhelyi-Tóth Gergely"
COLOUR_NOTE = (
    "azonos szín: az utcák között autóval is át lehet jutni. Két rész között a főúton vezet az út."
)
TODAY = "Ma: utcák átmenő útvonallal; a vastagabbon több vezet"
SHEET_HEAD = ("", "Lezárandó utca", "A lezárás módja", "Mit állít meg", "Próba, végleges")


def continued(title: str) -> str:
    return f"{title} (folytatás)"


def also_in(others: list[str]) -> str:
    return f", részben {listed([the_district(number) for number in others])} kerületben"


def sheet_labels(closures: int) -> tuple[str, ...]:
    return (
        "lezárás",
        "átmenő útvonal ma",
        "lakos",
        "érintett utcában él",
        "próbaként",
        "véglegesen",
    )


def place_of(closure: dict) -> str:
    corners = [end["corner"] for end in closure["ends"]]
    if corners[0] == corners[1]:
        return f"mindkét végén {the(corners[0])}"
    return f"{the(corners[0])} és {the(corners[1])} között"


def how(closure: dict) -> str:
    what = kind(closure["kind"])
    if closure["lines"]:
        shown = closure["lines"][:6]
        more = len(closure["lines"]) - len(shown)
        what += f" ({', '.join(shown)}{f' és még {more} járat' if more else ''})"
    return what


def saving(seconds: float) -> str:
    if seconds >= LONGEST_SAVING_S:
        return "a főutakon nincs hasonló út"
    time = (
        f"{seconds:.0f} másodperccel"
        if seconds < 90
        else f"{f'{seconds / 60:.1f}'.replace('.', ',')} perccel"
    )
    return f"{time} gyorsabb a főutaknál"


def route(best: dict) -> str:
    """ "a Krisztina körútról az Attila útra a Mikó utcán át", with the endings that this takes."""
    by = [item for item in best["by"] if item not in {best["from"], best["to"]}][:4]
    through = [bent(item, ON) for item in by]
    start, end = bent(best["from"], FROM), bent(best["to"], ONTO)
    if best["from"] == best["to"]:
        ends = f"{the(best['from'])} egyik végéről a másikra"
    elif start and end:
        ends = f"{start} {end}"
    else:
        ends = f"{the(best['from'])} és {the(best['to'])} között"
    if not by:
        return ends
    if all(through):
        return f"{ends} {listed(through)} át"
    return f"{ends}, útközben: {listed([name(item) for item in by])}"


def reason(closure: dict) -> str:
    words = []
    number, best = closure["shortcuts_stopped"], closure["example"]
    if best:
        words.append(
            f"{count(number)} átmenő útvonal{', a legjobb' if number > 1 else ''} {route(best)}"
            f" ({saving(best['saves_seconds'])})."
        )
    else:
        words.append("Ma még nem átmenő útvonal, de a többi lezárása után erre mennének az autók.")
    if closure["only_way_in_for"]:
        streets = listed([the(item) for item in closure["only_way_in_for"][:4]])
        words.append(f"A lakók előtt nyitva marad: csak erre érhető el {streets}.")
    elif closure["residents_pass"]:
        words.append("A lakók előtt nyitva marad, mert a poller valakit elvágna a behajtástól.")
    return " ".join(words)


def little_to_gain(residents: int) -> str:
    return (
        f"<b>Kevés a nyereség.</b> {residents}-nél kevesebben laknak azokban az utcákban, "
        "amelyeken az átmenő útvonalak vezetnek, ezért ez a környék várhat, vagy maradhat így."
    )


def needs(codes: list[str]) -> str:
    return (
        f"<b>Előbb kell: {listed(codes)}.</b> Az egyik itt átvezető útvonalat ott zárja le a terv, "
        "ezért annak előbb vagy ezzel egyszerre kell megépülnie."
    )


def count_traffic(before: list[str], after: list[str]) -> str:
    words = f"<b>Forgalomszámlálás</b> előtte és utána: {safe(listed([name(n) for n in before]))}."
    if after:
        words += (
            f" Utána itt is: {safe(listed([name(n) for n in after]))}, ahol a legkevesebb hiányzik "
            "ahhoz, hogy megérje átvágni."
        )
    return words


GATES = {
    "gate": "kapu",
    "lift_gate": "sorompó",
    "swing_gate": "lengősorompó",
    "sliding_gate": "tolókapu",
    "chain": "lánc",
}
SURFACES = {
    "broken": "rossz burkolat",
    "unpaved": "burkolatlan",
    "ground": "földút",
    "dirt": "földút",
    "earth": "földút",
    "mud": "sár",
    "sand": "homok",
    "grass": "fű",
    "gravel": "zúzottkő",
    "fine_gravel": "apró zúzottkő",
    "pebblestone": "kavics",
    "compacted": "tömörített földút",
    "rock": "szikla",
}

# What a newer map says about a street: "Hun utca: motor_vehicle is now destination since the plan"
CHANGES = {
    "oneway is now yes": "egyirányú",
    "oneway is now no": "kétirányú",
    "oneway is now -1": "egyirányú, a térképi rajzolás irányával szemben",
    "motor_vehicle is now yes": "autóval szabadon járható",
    "motor_vehicle is now destination": "csak célforgalomnak járható",
    "motor_vehicle is now permit": "autóval csak engedéllyel járható",
    "motor_vehicle is now no": "autóval nem járható",
}
CLASSES = {
    "motorway": "autópálya",
    "trunk": "autóút vagy kiemelt főút",
    "primary": "elsőrendű főút",
    "secondary": "másodrendű főút",
    "tertiary": "harmadrendű főút",
    "residential": "lakóutca",
    "living_street": "lakó-pihenő övezet",
    "unclassified": "egyéb mellékutca",
}


def _change(text: str) -> str:
    if found := re.fullmatch(r"highway is now (\w+?)(_link)?", text):
        return CLASSES[found[1]] + (" összekötő ága" if found[2] else "")
    return CHANGES[text]


def question(text: str) -> str:
    """A question that ``backend/scripts/check_map_data.py`` asks about the map."""
    if found := re.fullmatch(
        r"Can cars drive through the yard, car park or alley \((.+)\)\?", text
    ):
        return (
            f"Át lehet-e hajtani autóval az udvaron, a parkolón vagy az átjárón ({name(found[1])})?"
        )
    if found := re.fullmatch(
        r"Is there a way for cars over the (\d+) m between the end of a street and (.+)\?", text
    ):
        return (
            f"Át lehet-e hajtani autóval azon a {found[1]} méteren, amely egy utca vége és "
            f"{the(found[2])} között van?"
        )
    if found := re.fullmatch(r"Does (.+) exist, and can cars drive through\?", text):
        there = "itt egy" if found[1] in UNNAMED else article(found[1])
        return f"Létezik-e {there} {name(found[1])}, és át lehet-e hajtani rajta autóval?"
    if found := re.fullmatch(r"Is the (.+) on this street shut to cars\?", text):
        gate = GATES[found[1].replace(" ", "_")]
        return f"Zárva van-e az autók előtt az ebben az utcában álló {gate}?"
    if found := re.fullmatch(r"(.+) \((\w+)\): do cars cut through at speed\?", text):
        street = "Névtelen utca" if found[1] == "Street" else found[1]
        return f"{street} ({SURFACES[found[2]]}): átvágnak-e rajta tempósan az autók?"
    if text == "Which turns are allowed here? The map bans every way on.":
        return "Merre szabad itt kanyarodni? A térkép szerint minden továbbhaladás tilos."
    if found := re.fullmatch(r"(.+): new on the map, or opened to cars, since the plan", text):
        street = "Névtelen utca" if found[1] in UNNAMED else found[1]
        return f"{street}: a terv készülte óta került a térképre, vagy azóta járható autóval."
    if found := re.fullmatch(r"(.+?): (\w+ is now .+) since the plan", text):
        street = "Névtelen utca" if found[1] == "Street" else found[1]
        now = listed([_change(change) for change in found[2].split(", ")])
        return f"{street}: a terv készülte óta megváltozott, most {now}."
    raise ValueError(f"no Hungarian for the question: {text}")


def check_on_site(site: dict, link: str) -> str:
    effect = (
        f"{count(site['shortcuts'])} átmenő útvonal nyílna meg"
        if site["shortcuts"]
        else f"{count(site['closures_not_needed'])} lezárásra nem volna szükség"
    )
    return (
        f"<b>Helyszíni ellenőrzés</b> {safe(the(site['near']))} közelében ({link}): "
        f"{safe(question(site['question']))} Ha a térkép itt téved, {effect}."
    )


# The front of the book

COVER = "Szuperblokkok Budapesten"
COVER_BELOW = "A terv utcáról utcára"
CALM = "Már ma is nyugodt"
OPEN_LAND = "Fehér: folyó, erdő és más beépítetlen terület"
HOW_TO_USE = "Hogyan használható ez a könyv?"
IN_THE_STREET = "Mi áll az utcán?"
CLOSURE_HEAD = ("Lezárás", "Mi ez?", "Ki juthat át?", "Próba, végleges")
BEFORE_BUILDING = "Mielőtt bármi megépül"

INTRODUCTION = (
    "Ez a könyv a teljes tervet tartalmazza, utcáról utcára. Budapest minden környéke szerepel "
    "benne: azok is, ahol az autósok időt nyernek, ha átvágnak a mellékutcákon, és azok is, "
    "amelyek már ma is nyugodtak. A módszert és az ellenőrzését a tanulmány írja le. Ez a könyv "
    "azt mondja meg, hová mi kerüljön.",
    "<b>Környéknek</b> a főutak közötti területet nevezzük. A kódja a kerületből és egy sorszámból "
    "áll, például VIII-04. A kerületi táblázat és az egyes kerületek elején álló térkép segít "
    "megtalálni.",
    "<b>Átmenő útvonalnak</b> azt a mellékutcákon vezető utat nevezzük, amelyen két főúti csomópont "
    "között a reggeli csúcsban legalább 10 másodperccel gyorsabban lehet átjutni, mint a főutakon. "
    "A terv után egy sem marad. A tervlapok a mai átmenő útvonalakat a csomópontpárok szerint "
    "számolják, amelyeket összekötnek.",
    "<b>Az egyes tervlapokon</b> a nagy térkép mutatja a lezárásokat. Az azonos színű utcák között "
    "autóval továbbra is át lehet jutni. Aki egyik színről a másikra tart, annak vissza kell mennie "
    "a főútra. A szürke utcák adott szakaszán lezárás áll, ezek mindkét végükről megközelíthetők. "
    "A kis térképek közelről mutatják az egyes lezárásokat: 150 méter szélesek, és észak van felül.",
    "<b>A táblázat</b> megnevezi azt a két sarkot, amely között az utca lezárul. A lezárás ezen a "
    "szakaszon bárhol állhat, a terv úgy is működik, ezért a pontos hely szabadon választható: "
    "lehet egy lámpaoszlop mellett, a kapubejáróktól távol vagy közvetlenül a sarkon, hogy senkinek "
    "se kelljen megfordulnia. A koordináták a szakasz közepét jelölik, és rájuk kattintva megnyílik "
    "a Google Utcakép.",
)
CLOSURES = {
    "bollards": (
        "Növényládák és egy kinyitható vagy lesüllyeszthető poller. Az utcából két zsákutca lesz, "
        "mindkettő bejáratánál „Zsákutca” táblával.",
        "Gyalogosok, kerekesszékkel közlekedők és kerékpárosok. A mentők és a tűzoltók ki tudják "
        "nyitni a pollert.",
    ),
    "bus gate": (
        "Tábla és kamera olyan utcában, ahol busz, trolibusz vagy villamos jár.",
        "Ugyanők, továbbá megállás nélkül a közösségi közlekedés és a megkülönböztetett járművek. "
        "A lakók is, ahol a tervlap szerint a kapu nyitva marad előttük.",
    ),
    "resident gate": (
        "„Behajtani tilos, kivéve célforgalom” tábla kamerával, ahol a poller valakit elvágna a "
        "behajtástól.",
        "Ugyanők, továbbá a lakók, a látogatóik és az áruszállítók.",
    ),
}
BEFORE = (
    "Minden helyszínt meg kell nézni. A terv térkép alapján készült, a helyszínen még senki sem "
    "ellenőrizte. Ahol a térkép hibája megváltoztatná a tervet, ott a tervlap megmondja, mire kell "
    "figyelni.",
    "Egy környéket egyetlen lépésben kell megépíteni. Ha csak néhány utcáját zárják le, a forgalom "
    "a szomszédos utcába megy át, ahogy a Síp utcában és a Karácsony Sándor utcában történt.",
    "Két héten át számolni kell a forgalmat előtte, majd három hónap múlva újra, a tervlapon "
    "megnevezett utcákban és a környező főutakon.",
    "A buszkapukat és a főutak csomópontjait a BKK-val kell egyeztetni, minden egyes pollert pedig "
    "a tűzoltósággal, a mentőszolgálattal és a hulladékszállítóval.",
    "A buszvonalakat ellenőrizni kell. A BKK 2026. júniusi menetrendjéből származnak.",
    "Meg kell kérdezni az ott élőket. Ezt a tervet még egyetlen lakó, kerület vagy mérnök sem "
    "véleményezte.",
)


def cover_text(facts: dict) -> str:
    return (
        f"{len(DISTRICTS)} kerület {facts['busy']} környéke és {count(facts['closures'])} lezárás: "
        "mindegyiknél ott az utca, a hely a térképen, az, hogy mit állít meg, és az, hogy mennyibe "
        f"kerül. Együtt {count(facts['relieved'])} ember lakóutcájából szorítják ki az átmenő "
        "forgalmat."
    )


def cover_credits(day: dt.date) -> str:
    return (
        f"{AUTHOR}. Az utcahálózat állapota: {date(day)} A könyv a „Szuperblokkok Budapesten: "
        "egész környékek automatikus tervezése és próbája két megvalósult forgalomcsillapításon” "
        "című tanulmány melléklete. Térkép © az OpenStreetMap közreműködői (ODbL), épületek © "
        "Overture Maps Foundation is, lakosság: Meta és CIESIN, buszvonalak: BKK."
    )


# Totals and the building order

NEIGHBOURHOOD_HEAD = (
    *("Kód", "Környék", "Mentesülő lakosok", "Lezárások"),
    *("Próba", "Végleges", "Ütem", "Oldal"),
)
BY_DISTRICT = "A terv kerületenként"
BY_DISTRICT_TEXT = (
    "Ha egy környék két kerületbe esik, abba számít bele, amelyikben a területének és a "
    "lezárásainak nagyobb része van. A költségek feltételezett egységárak, és csak a lezárásokat tartalmazzák, a "
    "burkolást, a fákat és a lakossági egyeztetést nem."
)
DISTRICT_HEAD = (
    *("Kerület", "Változó környékek", "Lezárások", "Pollerek", "Busz-<br/>kapuk"),
    *("Célforgalmi kapuk", "Mentesülő lakosok", "Próba", "Végleges", "Oldal"),
)
RELIEVED_NOTE = (
    "Mentesülő lakosok: akik olyan mellékutcában laknak, amelyen ma átmenő útvonal vezet. A terv "
    "megvalósulásával nem marad ilyen mellékutca."
)
ORDER_TITLE = "Építési sorrend"
ORDER = (
    "Néhány kivételtől eltekintve, amelyeket lent felsorolunk, minden környék önmagában is működik, "
    "ezért a sorrend szabad. Ez a javaslat öt mintaterülettel indul, utána oda megy, ahol egy euró a "
    "legtöbb lakost mentesíti.",
    "Az <b>1. ütem</b> az eszköz mintaterület-rangsorának legjobb területeiből áll, kerületenként "
    "eggyel. A rangsor az átmenő forgalmat, az iskolákat, a laksűrűséget, a visszanyerhető "
    "közterületet és a biztonságot mérlegeli. A <b>2. ütem</b> ott ér véget, ahol az átmenő "
    "útvonalak mentén élők fele mentesült, a <b>3. ütem</b> 80%-nál, a <b>4. ütem</b> pedig a többi "
    "környéket veszi sorra. A 2. ütem véglegesítése előtt érdemes kiértékelni az 1. ütem "
    "számlálásait: a főutak forgalmasabbak lesznek, és a forgalmi modell nem tudja megmondani, hogy "
    "melyik mennyivel.",
)
STAGE_NAMES = {
    1: "Mintaterületek, előtte-utána számlálással",
    2: "A legjobb ár-érték arány, a lakosok feléig",
    3: "A legjobb ár-érték arány, a lakosok 80%-áig",
    4: "A város többi része",
}
ORDER_HEAD = (
    *("Ütem", "Tartalma", "Környékek", "Lezárások", "Ebből kamerás"),
    *("Próba", "Végleges", "Mentesülő lakosok", "Összesen eddig"),
)
CURVE_TITLE = "A mentesülő lakosok aránya a próbákra fordított pénz függvényében"
PILOTS = "A mintaterületek"
FIRST = "Minek kell előbb megépülnie?"


def last_stage(last: dict, whole: dict, few: dict, residents: int) -> str:
    return (
        f"Az utolsó ütem a pénz {share(last['trial'] / whole['trial'])}-át viszi el, és a lakosok "
        f"{share(last['relieved'] / whole['relieved'])}-át mentesíti. {few['busy']} környéken "
        f"{residents}-nél kevesebben laknak átmenő útvonal mentén. Ezek próbaként összesen "
        f"{euro(few['trial'])} költséggel járnak, főleg a {few['cameras']} kamerás kapu miatt, és "
        "várhatnak, vagy el is hagyhatók. Ha egy ilyen környék kimarad, attól máshol nem nyílik "
        "átmenő útvonal, a lent felsoroltakat kivéve."
    )


def what_comes_first(waiting: list[dict]) -> str:
    pairs = [f"{page['code']} (előbb {listed(page['needs'])})" for page in waiting]
    return (
        f"{len(waiting)} környéken van olyan átmenő útvonal, amelyet csak egy másik környék "
        "lezárása állít meg. Azt a másikat előbb vagy ezzel egyszerre kell megépíteni: "
        f"{', '.join(pairs)}."
    )


def after_stage(number: int) -> str:
    return f"{article(str(number))} {number}. ütem után"


# A district, and the index

DISTRICT_LABELS = (
    *("környék változik", "lezárás", "ebből kamerás"),
    *("mentesülő lakos", "próbaként", "véglegesen"),
)
CALM_LIST = "Már ma is nyugodt, nincs mit lezárni:"
INDEX = "Utcák, ahol lezárás lesz"
INDEX_TEXT = "A kód a környéket és a lezárásnak a tervlapján szereplő sorszámát adja meg."


def slivers(number: int) -> str:
    return (
        f"A főutak között {number} olyan kis terület is van, ahol alig akad mellékutca."
        if number > 1
        else "A főutak között egy olyan kis terület is van, ahol alig akad mellékutca."
    )


# The workbook

EURO_FORM = '#,##0 "€"'
SHEETS = {
    "about": "Tudnivalók",
    "districts": "Kerületek",
    "stages": "Ütemek",
    "neighbourhoods": "Környékek",
    "closures": "Lezárások",
    "checks": "Ellenőrizendő helyek",
}
FIELDS = {
    "closure": "Lezárás",
    "neighbourhood": "Környék",
    "districts": "Kerületek",
    "district": "Fő kerület",
    "quarters": "Városrészek",
    "between": "Határoló főutak",
    "stage": "Ütem",
    "hectares": "Terület, ha",
    "street_km": "Mellékutcák, km",
    "residents": "Lakosok",
    "residents_on_shortcuts": "Átmenő útvonal mentén élők",
    "schools": "Iskolák",
    "shortcuts_today": "Átmenő útvonalak ma",
    "closures": "Lezárások",
    "bollards": "Pollerek",
    "bus_gates": "Buszkapuk",
    "resident_gates": "Célforgalmi kapuk",
    "trial_eur": "Próba, €",
    "permanent_eur": "Végleges, €",
    "build_after_or_with": "Előbb vagy ezzel egyszerre épüljön",
    "count_before": "Forgalomszámlálás előtte és utána",
    "count_after": "Forgalomszámlálás utána itt is",
    "places_to_check": "Ellenőrizendő helyek",
    "street": "Utca",
    "from": "Egyik sarok",
    "to": "Másik sarok",
    "block_metres": "Szakasz hossza, m",
    "kind": "Típus",
    "bus_lines": "Járatok",
    "shortcuts_stopped": "Megállított átmenő útvonalak",
    "residents_pass": "Nyitva a lakók előtt",
    "only_way_in_for": "Csak erre érhető el",
    "lat": "Földrajzi szélesség",
    "lon": "Földrajzi hosszúság",
    "map": "Térkép",
    "near": "Minek a közelében",
    "question": "Mit kell megnézni",
    "shortcuts_that_would_open": "Megnyíló átmenő útvonalak",
    "closures_not_needed": "Fölöslegessé váló lezárások",
}
YES = "igen"
OPEN = "megnyitás"
SUMMARY_HEAD = (
    *("Név", "Változó környékek", "Lezárások", "Pollerek", "Buszkapuk"),
    *("Célforgalmi kapuk", "Mentesülő lakosok", "Próba, €", "Végleges, €"),
)
SUMMARY_OF = {"districts": "Kerület", "stages": "Ütem"}


def field(key: str) -> str:
    return FIELDS[key]


def about(closures: int, day: dt.date) -> tuple[str, ...]:
    return (
        TITLE,
        f"{count(closures)} lezárás. Az utcahálózat állapota: {date(day)}",
        "",
        "Kerületek és Ütemek: összesítések, az utánuk következő lapokból számolva.",
        "Környékek: minden terület a főutak között, az is, ahol nincs teendő.",
        "Lezárások: mindegyik külön sorban, az utcával, a két sarokkal, a típussal és a költséggel.",
        "Ellenőrizendő helyek: ahol a térkép hibája megváltoztatná a tervet.",
        "",
        "Poller: növényládák és egy poller, amelyet a mentők és a tűzoltók ki tudnak nyitni. Gyalog "
        "és kerékpárral át lehet jutni.",
        "Buszkapu: tábla és kamera. A buszok, trolibuszok, villamosok és megkülönböztetett járművek "
        "átjutnak. Ahol valaki csak a kapun át tud behajtani, ott a lakók is (Nyitva a lakók előtt "
        "oszlop).",
        "Célforgalmi kapu: tábla és kamera. A lakók, a látogatók és az áruszállítók is átjutnak.",
        "A költségek feltételezett egységárak, csak a lezárásra. A tervet a helyszínen még senki sem "
        "ellenőrizte.",
        "",
        "Térképi adatok © az OpenStreetMap közreműködői (ODbL). Lakosság: Meta és CIESIN. "
        "Buszvonalak: BKK, 2026. június.",
    )
