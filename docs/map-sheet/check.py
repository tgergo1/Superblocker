"""Compares every number on the sheet with the files of the run, and the two languages."""

# ruff: noqa: RUF001

import re
import subprocess
from collections import Counter

import paths
from words import EN, HU

impact = paths.load(paths.RESULTS / "impact.json")
use = paths.load(paths.RESULTS / "street-use.json")
areas = paths.load(paths.RUN / "book.json")["neighbourhoods"]
closures = [closure for area in areas for closure in area["closures"]]
example = next(area for area in areas if area["code"] == "VII-07")


def kinds(rows, kind):
    return sum(row["kind"] == kind for row in rows)


def thousands(value):
    return f"{round(value, -3):,.0f}"


def change(value, before):
    return f"{'+' if value > before else '−'}{abs(round(100 * (value / before - 1)))}%"


want = [
    f"{len(closures):,}",
    f"({kinds(closures, 'bollards'):,})",
    f"({kinds(closures, 'bus gate')})",
    f"({kinds(closures, 'resident gate')})",
    f"{example['shortcuts']} routes",
    f"{example['residents_on_shortcuts']:,} of the {example['residents']:,}",
    f"Bollards in {kinds(example['closures'], 'bollards')} places",
    f"{kinds(example['closures'], 'bus gate')} bus gates",
]
split = impact["link_summary"]
minutes = {
    "today": impact["baseline"]["levels"][0]["mean_trip_minutes"],
    "plan": impact["planned"]["levels"][0]["mean_trip_minutes"],
    "plan_response": impact["planned_elastic"]["mean_trip_minutes"],
}
before = None
for case, trip in minutes.items():
    side, main = split[f"side_vkm_{case}"], split[f"main_vkm_{case}"]
    row = (side, main, side + main)
    want += [*map(thousands, row), f"{trip:.0f} min"]
    if before:
        want += [change(a, b) for a, b in zip((*row, trip), before, strict=True)]
    else:
        before = (*row, trip)
walking, cycling = use["walking"], use["cycling"]["trips_on_calm_streets_percent"]
vans = use["deliveries"]["on_side_streets"]
want += [
    f"{split['main_km_over_10pct']:.0f} km",
    f"{split['main_km_over_10pct_response']:.0f} km",
    f"{100 * impact['trips_not_made_share']:.1f}% fewer",
    f"{walking['residents_on_a_shortcut_today_percent']:.0f}%",
    f"{walking['residents_on_main_roads_percent']:.0f}%",
    f"{cycling['with the plan']:.0f}%",
    f"{vans['round_trip_minutes']} min",
    f"{vans['mean_extra_minutes'] + 1e-9:.1f} min longer",
    f"about {round(use['parking']['spaces_lost_at_most'], -2):,}",
    f"€{sum(area['trial_eur'] for area in areas) / 1e6:.0f} million",
    f"€{sum(area['permanent_eur'] for area in areas) / 1e6:.0f} million",
]
for stage in (1, 2, 3, 4):
    group = [area for area in areas if area.get("stage") == stage]
    count = "Five pilot" if stage == 1 and len(group) == 5 else len(group)
    total = sum(len(area["closures"]) for area in group)
    want.append(f"{count} neighbourhoods, {total} closures")
assert walking["residents_on_a_shortcut_with_plan_percent"] == 0
assert use["deliveries"]["no_longer_reached"] == 0
assert impact["junctions_cut_off_by_plan"] == 0
assert cycling["today"] < 1


def flat(value):
    return value if isinstance(value, str) else " ".join(flat(part) for part in value)


def numbers(text):
    text = re.sub(r"(?<=\d)[ ,](?=\d{3}\b)", "", text)
    return Counter(re.findall(r"\d+(?:\.\d+)?", re.sub(r"(?<=\d),(?=\d)", ".", text)))


english, hungarian = (flat(words.values()).replace("**", "") for words in (EN, HU))
wrong = [number for number in want if number not in english]
assert not wrong, f"not on the sheet: {wrong}"
apart = (numbers(english) - numbers(hungarian)) + (numbers(hungarian) - numbers(english))
assert not apart, f"in one language only: {apart}"
for language, words in (("en", EN), ("hu", HU)):
    file = paths.OUT / paths.SHEETS[language]
    text = subprocess.run(["pdftotext", "-layout", file, "-"], capture_output=True, text=True)
    assert all(words[key] in text.stdout for key in ("H1", "H2", "H3", "H4")), file
print(len(want), "numbers agree with the run, in both languages")
