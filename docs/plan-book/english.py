"""The words of the plan book and the workbook in English.

``hungarian.py`` holds the same names in Hungarian. ``make_book.py`` and ``make_workbook.py``
take one of the two, so a new sentence has to be added to both.
"""

from __future__ import annotations

import datetime as dt

from names import DISTRICTS, LONGEST_SAVING_S, safe

LANGUAGE = "en"

# Numbers and lists


def count(value: float) -> str:
    return f"{value:,}"


def euro(value: float) -> str:
    return f"€{value:,.0f}"


def millions(value: int) -> str:
    return f"€{value}M"


def share(value: float) -> str:
    return f"{value:.0%}"


def date(day: dt.date) -> str:
    return f"{day:%-d %B %Y}"


def part_of(some: int, whole: int) -> str:
    return f"{some} of {whole}"


def plural(number: int, word: str) -> str:
    return f"{number:,} {word}{'' if number == 1 else 's'}"


def listed(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


# Names


def name(text: str) -> str:
    """A street or corner as the plan names it."""
    return text


def kind(key: str) -> str:
    return key


def stage(number: int) -> str:
    return f"Stage {number}"


def district(number: str) -> str:
    return f"District {number}" + (f", {DISTRICTS[number]}" if DISTRICTS[number] else "")


def district_row(number: str) -> str:
    return f"{number} {DISTRICTS[number]}"


def title_of(page: dict) -> str:
    if page["quarters"]:
        return listed(page["quarters"][:2])
    number = page["districts"][0]
    return DISTRICTS[number] or f"District {number}"


def between(page: dict) -> str:
    names = page["around"]
    return f"between {listed(names)}" if len(names) > 1 else f"beside {names[0]}" if names else ""


def order_of(name: str) -> tuple:
    """Sort key that puts accents after the plain letter only when all else is equal."""
    return name.lower().translate(str.maketrans("áéíóöőúüű", "aeiooouuu")), name


# The sheet of a neighbourhood

TITLE = "Superblocks for Budapest: the plan street by street"
AUTHOR = "Gergely Varhelyi-Toth"
COLOUR_NOTE = (
    "one colour: streets that stay joined by car. Between two parts, drive by the main road."
)
TODAY = "Today: streets that carry a shortcut, wider for more routes"
SHEET_HEAD = ("", "Street to close", "How", "What it stops", "Trial, permanent")


def continued(title: str) -> str:
    return f"{title}, continued"


def also_in(others: list[str]) -> str:
    return f", also in district{'s' if len(others) > 1 else ''} {listed(others)}"


def sheet_labels(closures: int) -> tuple[str, ...]:
    return (
        "closure" if closures == 1 else "closures",
        "shortcuts today",
        "residents",
        "live on a shortcut street",
        "as a trial",
        "permanent",
    )


def place_of(closure: dict) -> str:
    corners = [end["corner"] for end in closure["ends"]]
    if corners[0] == corners[1]:
        return f"both ends at {corners[0]}"
    return f"between {corners[0]} and {corners[1]}"


def how(closure: dict) -> str:
    what = closure["kind"]
    if closure["lines"]:
        shown = closure["lines"][:6]
        more = len(closure["lines"]) - len(shown)
        what += f" for {listed(shown) if not more else ', '.join(shown) + f' and {more} more'}"
    return what


def saving(seconds: float) -> str:
    if seconds >= LONGEST_SAVING_S:
        return "main roads offer no comparable way"
    time = f"{seconds:.0f} seconds" if seconds < 90 else f"{seconds / 60:.1f} minutes"
    return f"{time} faster than by main roads"


def reason(closure: dict) -> str:
    words = []
    number, best = closure["shortcuts_stopped"], closure["example"]
    if best:
        by = [name for name in best["by"] if name not in {best["from"], best["to"]}][:4]
        by = f" by {listed(by)}" if by else ""
        ends = (
            f"{best['from']} to {best['to']}"
            if best["from"] != best["to"]
            else f"one end of {best['from']} to another"
        )
        words.append(
            f"{plural(number, 'shortcut')}{', the best' if number > 1 else ''} from {ends}{by}"
            f" ({saving(best['saves_seconds'])})."
        )
    else:
        words.append(
            "No route of today, but the one drivers would take once the others are closed."
        )
    if closure["only_way_in_for"]:
        words.append(
            f"Stays open to residents: only way in for {listed(closure['only_way_in_for'][:4])}."
        )
    elif closure["residents_pass"]:
        words.append("Stays open to residents, because bollards would cut somebody off.")
    return " ".join(words)


def little_to_gain(residents: int) -> str:
    return (
        f"<b>Little to gain.</b> Fewer than {residents} people live on the streets that "
        "carry these shortcuts, so this neighbourhood can wait or stay as it is."
    )


def needs(codes: list[str]) -> str:
    return (
        f"<b>Needs {listed(codes)}.</b> A shortcut through here is closed there, so "
        "build that one before or at the same time."
    )


def count_traffic(before: list[str], after: list[str]) -> str:
    words = f"<b>Count traffic</b> before and after on {safe(listed(before))}"
    if after:
        words += (
            f", and afterwards also on {safe(listed(after))}, where a new shortcut is "
            "closest to being worth it"
        )
    return words + "."


def question(text: str) -> str:
    """A question that ``backend/scripts/check_map_data.py`` asks about the map."""
    return text


def check_on_site(site: dict, link: str) -> str:
    effect = (
        f"{plural(site['shortcuts'], 'shortcut')} would open"
        if site["shortcuts"]
        else f"{plural(site['closures_not_needed'], 'closure')} would not be needed"
    )
    return (
        f"<b>Check on site</b> near {safe(site['near'])} ({link}): "
        f"{safe(question(site['question']))} If the map is wrong here, {effect}."
    )


# The front of the book

COVER = "Superblocks for Budapest"
COVER_BELOW = "The plan street by street"
CALM = "Already calm"
OPEN_LAND = "White: river, forest and other open land"
HOW_TO_USE = "How to use this book"
IN_THE_STREET = "What stands in the street"
CLOSURE_HEAD = ("Closure", "What it is", "Who passes", "Trial, permanent")
BEFORE_BUILDING = "Before anything is built"

INTRODUCTION = (
    "This book is the whole plan at the level of single streets. It covers every neighbourhood of "
    "Budapest: those where drivers can save time by cutting through, and those that are calm "
    "already. The paper explains the method and tests it. This book says what to put where.",
    "<b>A neighbourhood</b> is the area between main roads. Its code gives the district and a "
    "number, such as VIII-04. The table by district and the map at the start of each district lead "
    "to it.",
    "<b>A shortcut</b> is a way along side streets, from one main-road junction to another, that is "
    "at least 10 seconds faster than the main roads in the morning peak. The plan leaves none. Each "
    "sheet counts today's shortcuts by the pairs of junctions that they join.",
    "<b>On each sheet</b> the large map shows the closures. Streets in one colour stay joined by "
    "car. To get from one colour to another, a driver goes back to the main road. Grey streets have "
    "a closure in the block and are reached from either end. The small maps show each closure up "
    "close, 150 m wide, north up.",
    "<b>The table</b> names the two corners between which the street is closed. The closure can "
    "stand anywhere in that block and the plan still works, so the exact spot is free: beside a "
    "lamp, clear of driveways, or right at a corner so that nobody has to turn round. The "
    "coordinates mark the middle of the block and open Google Street View when clicked.",
)
CLOSURES = {
    "bollards": (
        "Planters, and a bollard that can be unlocked or lowered. The street becomes two dead ends, "
        "with a dead-end sign at each entry.",
        "People on foot, in wheelchairs and on bikes. Emergency services open the bollard.",
    ),
    "bus gate": (
        "A sign and a camera on a street with a bus, trolleybus or tram.",
        "As above, and public transport and emergency vehicles without stopping. Residents too, "
        "where the sheet says that it stays open to them.",
    ),
    "resident gate": (
        "A “destination traffic only” sign with a camera, where bollards would cut somebody off.",
        "As above, and residents, their visitors and deliveries.",
    ),
}
BEFORE = (
    "Look at each spot. The plan comes from a map and nobody has checked it on site. Where a "
    "mistake in the map would change the plan, the sheet says what to look for.",
    "Build a neighbourhood in one step. Closing only some of its streets sends the traffic into the "
    "next one, as happened in Síp utca and Karácsony Sándor utca.",
    "Count traffic for two weeks before and again after three months, on the streets that the sheet "
    "names and on the main roads around.",
    "Agree on bus gates and on junctions with main roads with BKK, and on every bollard with the "
    "fire service, the ambulance service and refuse collection.",
    "Check the bus lines. They are those of BKK's timetable of June 2026.",
    "Ask the people who live there. No resident, district or engineer has reviewed this plan.",
)


def cover_text(facts: dict) -> str:
    return (
        f"{facts['busy']} neighbourhoods in {len(DISTRICTS)} districts and "
        f"{facts['closures']:,} closures, each with its street, its place on the map, what it "
        "stops and what it costs. Together they take through traffic off the home streets of "
        f"{facts['relieved']:,} people."
    )


def cover_credits(day: dt.date) -> str:
    return (
        f"{AUTHOR}. Streets as mapped on {date(day)}. Companion to the paper "
        "“Superblocks for Budapest: automated design of whole neighbourhoods and a test against "
        "two built schemes”. Maps © OpenStreetMap contributors (ODbL), buildings also © Overture "
        "Maps Foundation, residents from Meta and CIESIN, bus lines from BKK."
    )


# Totals and the building order

NEIGHBOURHOOD_HEAD = (
    *("Code", "Neighbourhood", "Residents relieved", "Closures"),
    *("Trial", "Permanent", "Stage", "Page"),
)
BY_DISTRICT = "The plan by district"
BY_DISTRICT_TEXT = (
    "A neighbourhood that lies in two districts counts in the one that holds most of its "
    "land and closures. "
    "Costs are assumed unit prices for the closures alone, without paving, trees or "
    "consultation."
)
DISTRICT_HEAD = (
    *("District", "Neighbourhoods to change", "Closures", "Bollards", "Bus gates"),
    *("Resident gates", "Residents relieved", "Trial", "Permanent", "Page"),
)
RELIEVED_NOTE = (
    "Residents relieved: people who live on a side street that carries a shortcut today. "
    "With the plan no side street carries one."
)
ORDER_TITLE = "Building order"
ORDER = (
    "Each neighbourhood works on its own, apart from the few listed below, so the order is free. "
    "This one starts with five pilots and then goes where a euro relieves the most people.",
    "<b>Stage 1</b> takes the best areas of the tool's pilot ranking, one per district. The ranking "
    "weighs through traffic, schools, density, space and safety. <b>Stage 2</b> ends when half of "
    "all residents on a shortcut street are relieved, <b>stage 3</b> at 80%, and <b>stage 4</b> "
    "covers the rest. Read the counts of stage 1 before fixing stage 2: main roads get busier, and "
    "the traffic model cannot say by how much on each of them.",
)
STAGE_NAMES = {
    1: "Pilots, with counts before and after",
    2: "Best value, to half of the residents",
    3: "Best value, to 80% of the residents",
    4: "The rest of the city",
}
ORDER_HEAD = (
    *("Stage", "What", "Neighbourhoods", "Closures", "With a camera"),
    *("Trial", "Permanent", "Residents relieved", "Share so far"),
)
CURVE_TITLE = "Share of residents relieved by money spent on trials"
PILOTS = "The pilots"
FIRST = "What has to come first"


def last_stage(last: dict, whole: dict, few: dict, residents: int) -> str:
    return (
        f"The last stage takes {last['trial'] / whole['trial']:.0%} of the money and relieves "
        f"{last['relieved'] / whole['relieved']:.0%} of the residents. In {few['busy']} "
        f"neighbourhoods fewer than {residents} people live on a shortcut street. They cost "
        f"{euro(few['trial'])} as trials, mostly for {few['cameras']} camera gates, and can wait "
        "or be left out. Leaving one out opens no shortcut in another, apart from those listed "
        "below."
    )


def what_comes_first(waiting: list[dict]) -> str:
    pairs = [f"{page['code']} needs {listed(page['needs'])}" for page in waiting]
    return (
        f"{len(waiting)} neighbourhoods have a shortcut that only a closure in another one "
        f"stops. Build that one before them or at the same time: {listed(pairs)}."
    )


def after_stage(number: int) -> str:
    return f"after stage {number}"


# A district, and the index

DISTRICT_LABELS = (
    *("neighbourhoods change", "closures", "of them with a camera"),
    *("residents relieved", "as a trial", "permanent"),
)
CALM_LIST = "Already calm, nothing to close:"
INDEX = "Streets with a closure"
INDEX_TEXT = "The code gives the neighbourhood and the number of the closure on its sheet."


def slivers(number: int) -> str:
    return (
        f"{plural(number, 'small piece')} of land between main roads "
        f"{'has' if number == 1 else 'have'} hardly any side streets."
    )


# The workbook

EURO_FORM = "€#,##0"
SHEETS = {
    "about": "About",
    "districts": "Districts",
    "stages": "Stages",
    "neighbourhoods": "Neighbourhoods",
    "closures": "Closures",
    "checks": "Places to check",
}
FIELDS = {
    "trial_eur": "Trial, €",
    "permanent_eur": "Permanent, €",
    "residents_pass": "Open to residents",
    "only_way_in_for": "Only way in for",
    "count_before": "Count traffic before and after on",
    "count_after": "Count afterwards also on",
    "residents_on_shortcuts": "Residents on a shortcut street",
    "question": "What to look for",
}
YES = "yes"
OPEN = "open"
SUMMARY_HEAD = (
    *("Name", "Neighbourhoods to change", "Closures", "Bollards", "Bus gates"),
    *("Resident gates", "Residents relieved", "Trial, €", "Permanent, €"),
)
SUMMARY_OF = {"districts": "District", "stages": "Stage"}


def field(key: str) -> str:
    return FIELDS.get(key, key.replace("_", " ").capitalize())


def about(closures: int, day: dt.date) -> tuple[str, ...]:
    return (
        TITLE,
        f"{closures:,} closures. Streets as mapped on {date(day)}.",
        "",
        "Districts and Stages: totals, calculated from the sheets after them.",
        "Neighbourhoods: every area between main roads, also those that need nothing.",
        "Closures: one row for each, with its street, the corners it lies between, type and cost.",
        "Places to check: where a mistake in the map would change the plan.",
        "",
        "Bollards: planters and a bollard that emergency services can open. Walking and cycling pass.",
        "Bus gate: sign and camera. Buses, trolleybuses, trams and emergency vehicles pass. Where "
        "the gate is somebody's only way in, residents pass too (column Open to residents).",
        "Resident gate: sign and camera. Residents, visitors and deliveries pass as well.",
        "Costs are assumed unit prices for the closure alone. Nobody has checked the plan on site.",
        "",
        "Map data © OpenStreetMap contributors (ODbL). Residents: Meta and CIESIN. Bus lines: BKK, "
        "June 2026.",
    )
