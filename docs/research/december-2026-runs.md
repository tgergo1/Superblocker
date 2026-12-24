# December 2026 runs: whole neighbourhoods and a fitted traffic model

The runs behind `docs/paper/superblocks-budapest.tex`. They replace every plan, cost and traffic number from before 24 December 2026. The full traffic result, without per-street values, is in `runs-2026-12/impact.json`.

## How to repeat them

1. `backend/scripts/fetch_open_data.py --bbox 18.925,47.350,19.335,47.613 --year 2025` downloads the open layers. It picks the newest Overture release (2026-11-18.0 here). Bus and tram routes come from BKK's GTFS feed, because the Overpass server was out of reach.
2. `backend/scripts/run_budapest.py plan --out runs/plan.pkl` builds the plan from a cached Overpass response (streets of 31 August 2026). About 3.5 minutes.
3. `backend/scripts/check_plan.py runs/plan.pkl` checks it with a separate route search. About 15 seconds.
4. `backend/scripts/magdolna_test.py` runs the Magdolna test. About 3 minutes.
5. `backend/scripts/run_budapest.py simulate --plan runs/plan.pkl --out runs/impact.json --workers 3` fits the traffic model to `budapest_counts.json` and compares today with the plan. About 25 minutes on four cores.
6. `docs/paper/figures.py --plan runs/plan.pkl` draws the maps.

Two runs of step 2 with different random seeds gave the same areas and the same closures. Before this version they did not: merged streets carried their tags in random order, and the code read the first one.

## The plan

| Result | Value |
| --- | ---: |
| Areas between main roads | 565 |
| Already free of shortcuts | 208 |
| Shortcuts found, then left | 26,382, then 0 |
| Closures | 2,578: 2,324 bollards, 191 bus gates, 63 resident gates |
| Closures per area that needs any | median 5, maximum 51; 133 areas need 1 to 3 |
| Size of areas that need closures | median 50 ha; 8 areas over 1,000 ha |
| Separate check: main-road pairs with a shortcut left | 0 of 18,653 |
| Junctions residents can no longer reach | 0 of 24,327 |
| Junctions reachable only through a gate | 344 |
| Shortcuts that open if drivers ignore today's signs | 1,036 |
| Residents in the areas | 1,825,367 |
| Trial cost, permanent cost | €15.97M, €28.75M |
| Ten top-ranked pilots, trial cost | €767,500 |

The small-cell plan it replaces had 2,293 cells and 7,434 closures (€121M trial, €165M permanent). The same separate check finds 435 shortcuts left in it.

Closures needed when main roads are slowed by another factor. This solver test does not avoid bus streets, so 1.5 gives fewer closures than the plan.

| Main-road delay | Shortcuts | Filters | Resident gates |
| ---: | ---: | ---: | ---: |
| 1.0 | 13,024 | 1,622 | 56 |
| 1.25 | 19,453 | 1,972 | 62 |
| 1.5 | 26,382 | 2,287 | 68 |
| 1.75 | 32,982 | 2,570 | 78 |
| 2.0 | 38,171 | 2,851 | 89 |
| 2.5 | 44,234 | 3,189 | 109 |

## Two schemes that districts built

**Magdolna (district VIII, October 2023).** Shortcuts through the quarter on the old network, under three assumptions about former one-way streets, and today:

| Street | Before | Today | Counted before | Counted after |
| --- | ---: | ---: | ---: | ---: |
| Whole quarter | 87 / 97 / 117 | 58 | | |
| Dankó utca | 19 / 43 / 58 | 16 | 5,000 | under 2,000 |
| Lujza utca | 16 / 17 / 17 | 18 | 3,500 | under 2,000 |
| Magdolna utca | 42 / 45 / 75 | 28 | 1,200 | 600 |
| Karácsony Sándor utca | 32 / 19 / 22 | 16 | | longer peak |

Lujza utca is a miss: the count fell and the shortcut search shows no change. Karácsony Sándor utca carries the shortcut with the largest saving that is left (up to 414 s). The solver closes it on the old network under two assumptions, and Teleki László tér at its end under the third. The city plan has a bus gate on it today. Counts: [district VIII, December 2023](https://jozsefvaros.hu/otthon/hirdetotabla/hirek/2023/12/hogyan-alakul-a-magdolna-negyed-forgalomcsillapitasa/).

**Belső-Erzsébetváros (district VII, 2023 and 2025).** With the built scheme in the data, 55 shortcuts remain. The plan adds ten filters: Síp, Dob (two), Dohány (bus gate), Akácfa, Kertész, Király, Klauzál, Márkus Emília and Nyár utca. Síp utca is where [Levegő Munkacsoport counted 500 to 800 more cars a day](https://telex.hu/belfold/2025/08/29/budapest-bulinegyed-setaloutca-dob-utca-autoforgalom-levego-munkacsoport) after the pedestrian zone opened.

## Traffic model

Fitted: 108,579 peak-hour car trips, 37% from or to places outside the city, BPR alpha 0.35, 771 zones, 13 entry points. Average trip 9.6 km, 30.1 minutes, 19.2 km/h (TomTom morning peak: 18.1 km/h).

| Bridge, peak hour | Counted | Total fitted only | With a delay per bridge | Delay |
| --- | ---: | ---: | ---: | ---: |
| Árpád híd | 7,105 | 5,406 | 6,671 | 0 s |
| Margit híd | 3,599 | 4,377 | 3,569 | 290 s |
| Erzsébet híd | 4,925 | 4,010 | 5,258 | 144 s |
| Szabadság híd | 612 | 3,119 | 568 | 493 s |
| Petőfi híd | 4,352 | 4,355 | 4,742 | 211 s |
| Rákóczi híd | 5,936 | 5,263 | 5,722 | 154 s |

**The test it fails.** Streets into Újlipótváros, counted by district XIII on 9 October 2024 and not used for the fit. Together the model carries 47% of the counted traffic, and the correlation street by street is 0.29.

| Street | At | Counted | Modelled |
| --- | --- | ---: | ---: |
| Visegrádi utca | Szent István körút | 48 | 356 |
| Hegedűs Gyula utca | Szent István körút | 312 | 384 |
| Pannónia utca | Szent István körút | 466 | 9 |
| Tátra utca | Szent István körút | 55 | 0 |
| Katona József utca | Újpesti rakpart | 115 | 0 |
| Radnóti Miklós utca | Újpesti rakpart | 212 | 0 |
| Ipoly utca | Újpesti rakpart | 112 | 0 |
| Gogol utca | Újpesti rakpart | 508 | 113 |
| Kárpát utca | Dráva utca | 824 | 239 |
| Pannónia utca | Dráva utca | 345 | 0 |
| Hegedűs Gyula utca | Dráva utca | 260 | 0 |
| Visegrádi utca | Dráva utca | 91 | 1 |
| Gogol utca | Váci út | 345 | 225 |
| Victor Hugo utca | Váci út | 332 | 580 |
| Csanády utca | Váci út | 500 | 227 |
| Radnóti Miklós utca | Váci út | 62 | 0 |

Do not use the model for single residential streets.

## All closures at once

| Peak hour | Today | Same trips | Fewer trips (elasticity -0.5) |
| --- | ---: | ---: | ---: |
| Car trips | 108,579 | 108,579 | 104,579 |
| Average trip, minutes | 30.1 | 33.9 (+12.7%) | 32.5 (+8.1%) |
| Vehicle-km | 1,045,302 | +3.9% | -0.3% |
| Vehicle-km on main roads | 839,667 | +16.4% | +12.0% |
| Vehicle-km on residential streets | 205,636 | -47.3% | -50.6% |
| Main roads more than 10% busier, km | | 504 | 465 |
| NO2 at homes, µg/m³ | 22.1 | 23.1 | 22.5 |

The NO2 model explains 59% of the variation between ten stations and misses a station it has not seen by 4.9 µg/m³, so the NO2 differences mean nothing. The same goes for noise, which depends on single streets.

## Caveats

- The shortcut search ignores turn bans on residential streets. Applying them in a test run removed 38 of 26,382 shortcuts and 10 of 2,355 closures (bus streets not avoided in that test), so the plan has a few closures too many.
- The 7% peak-hour share, 1.3 people per car, gravity demand and the elasticity are assumptions.
- The delay per bridge makes today match. It is not known to hold when the network changes.
- The plan was tested on the map only. No resident or engineer has reviewed it.
