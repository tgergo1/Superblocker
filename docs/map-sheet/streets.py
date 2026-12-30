"""Every street with the keys of its ends, and today's shortcuts with their paths."""

import csv
from collections import Counter

import describe_plan
import numpy as np

import paths

with open(paths.RUN / "sites.csv", encoding="utf-8-sig") as handle:
    sites = list(csv.DictReader(handle))
book = describe_plan.Book(
    paths.load(paths.RUN / "plan.pkl"), paths.load(paths.RUN / "roads.json"), sites
)
cuts = Counter(key for shortcut in book.today for key in shortcut.streets)
rows = []
for line, (key, data) in zip(book.lines, book.line_keys, strict=True):
    kind = describe_plan.kind_of(data)
    points = describe_plan._degrees(np.asarray(line.simplify(1.0).coords))
    rows.append(
        {
            "u": key[0],
            "v": key[1],
            "name": (describe_plan.names_of(data)[:1] or [""])[0],
            "kind": kind,
            "car": data.get("car_access"),
            "cuts": 0 if kind in describe_plan.MAIN else cuts[key],
            "pts": points.round(6).tolist(),
        }
    )
today = [(list(shortcut.path), shortcut.saving_seconds) for shortcut in book.today]
expected = paths.load(paths.RUN / "book.json")["shortcuts_today"]
assert len(today) == expected, (
    f"{len(today)} shortcuts, not {expected}: are TURN_RESTRICTIONS_PATH and GTFS_PATH set?"
)
paths.save({"rows": rows, "today": today}, paths.RUN / "streets.pkl")
print(len(rows), "streets,", len(today), "shortcuts today")
