# December 2026 runs: whole neighbourhoods and a fitted traffic model

The runs behind `docs/paper/superblocks-budapest.tex`. They replace every plan, cost and traffic number from before 24 December 2026. The full traffic result, without per-street values, is in `runs-2026-12/impact.json`.

## How to repeat them

1. `backend/scripts/fetch_open_data.py --bbox 18.925,47.350,19.335,47.613 --year 2025` downloads the open layers. It picks the newest Overture release (2026-12-16 here). Bus and tram routes come from BKK's GTFS feed, because the Overpass server was out of reach.
2. `backend/scripts/run_budapest.py plan --rounds 40 --workers 4 --out runs/plan.pkl` builds the plan from a cached Overpass response (streets of 31 August 2026). About 14 minutes on four cores.
3. `backend/scripts/check_plan.py runs/plan.pkl` checks it with a separate route search. About 80 seconds.
4. `backend/scripts/magdolna_test.py` runs the Magdolna test. About 12 minutes.
5. `backend/scripts/run_budapest.py simulate --plan runs/plan.pkl --out runs/impact.json --workers 3` fits the traffic model to `budapest_counts.json` and compares today with the plan. About 25 minutes on four cores.
6. `docs/paper/figures.py --plan runs/plan.pkl` draws the maps.

The method behind these runs, and why it changed, is in `evidence-review-2026-12.md`.

## The plan

| Result | Value |
| --- | ---: |
| Areas between main roads | 565 |
| Already free of shortcuts | 203 |
| Shortcuts found, then left | 27,444, then 0 |
| Closures | 2,277: 2,052 bollards, 194 bus gates, 31 resident gates |
| Closures per area that needs any | median 5, maximum 28; 127 areas need 1 to 3 |
| Size of areas that need closures | median 51 ha; 8 areas over 1,000 ha |
| Blocks of streets with closures, proven cheapest | 608, 601 |
| Cost in solver weights, lower bound | 5,939, 5,837 (gap 1.7%) |
| Main-road length with its own timetable delay | 63.5%; the rest gets the average, 36 s/km |
| Separate check: main-road pairs with a shortcut left | 0 of 18,547 |
| The same if drivers ignore turn bans on residential streets | 43 of 18,690 |
| Junctions residents can no longer reach | 0 of 24,327 |
| Junctions that nobody without a permit can reach any more | 0 of 24,179 |
| Junctions reachable only through a gate | 245 |
| Shortcuts that open if drivers ignore today's signs | 1,258 |
| Residents in the areas | 1,825,367 |
| Trial cost, permanent cost | €14.13M, €25.42M |
| Ten top-ranked pilots, trial cost | €705,000 |

The separate check first reported one pair with a 13-second shortcut (node 497093135 to 281414802). The saving is 9.8 seconds today. The check had timed the end of the main-road route on the planned streets, where a new closure removed the easy way on. Both searches now time route ends on today's streets.

A first version of this plan left 97 inner-city junctions with no way in except streets that need a permit today, such as those of the pedestrian zones. The solver now keeps every junction reachable without a permit where it is today. That moved 15 closures and cost 0.8% more; the number of closures stayed the same.

The small-cell plan from before December had 2,293 cells and 7,434 closures (€121M trial, €165M permanent) and left 435 pairs open.

## What each change does

Solved with 6 search rounds instead of 40, so the totals are a little above the plan's.

| Closures chosen | Main-road queues | Shortcuts | Filters | Resident gates | Blocks proven |
| --- | --- | ---: | ---: | ---: | ---: |
| Busiest street first (the plan of the morning of 24 December) | 1.5, no junction delays, no turn bans on side streets | 26,382 | 2,515 | 63 | none |
| Exactly | 1.5, no junction delays | 26,318 | 2,030 | 41 | 575 of 590 |
| Exactly | 1.5 | 29,081 | 2,264 | 45 | 593 of 609 |
| Exactly | timetable (the plan's rules) | 27,444 | 2,230 | 45 | 591 of 608 |
| Exactly | none | 17,289 | 1,819 | 40 | 554 of 567 |
| Exactly | timetable x 0.5 | 22,211 | 2,016 | 42 | 577 of 593 |
| Exactly | timetable x 1.5 | 31,887 | 2,413 | 48 | 607 of 624 |
| Exactly | 2 | 38,507 | 2,555 | 48 | 612 of 634 |

## Two schemes that districts built

**Magdolna (district VIII, October 2023).** Shortcuts through the quarter on the old network, under three assumptions about former one-way streets, and today:

| Street | Before | Today | Counted before | Counted after |
| --- | ---: | ---: | ---: | ---: |
| Whole quarter | 58 / 63 / 71 | 39 | | |
| Dankó utca | 19 / 28 / 32 | 16 | 5,000 | under 2,000 |
| Lujza utca | 11 / 12 / 14 | 13 | 3,500 | under 2,000 |
| Magdolna utca | 32 / 35 / 43 | 23 | 1,200 | 600 |
| Karácsony Sándor utca | 17 / 14 / 16 | 11 | | longer peak |

Lujza utca is a miss: the count fell and the shortcut search shows no change. On the old network the solver closes Karácsony Sándor utca under the third assumption, and Teleki László tér at its end under the first two. The city plan has a bus gate on Karácsony Sándor utca today. Counts: [district VIII, December 2023](https://jozsefvaros.hu/otthon/hirdetotabla/hirek/2023/12/hogyan-alakul-a-magdolna-negyed-forgalomcsillapitasa/).

**Belső-Erzsébetváros (district VII, 2023 and 2025).** With the built scheme in the data, 52 shortcuts remain. The plan adds eleven closures: Akácfa, Dob (two, one of them a resident gate), Dohány (bus gate), Kertész, Király, Nagy Diófa (two), Nyár, Síp and Székely Mihály utca. Síp utca is where [Levegő Munkacsoport counted 500 to 800 more cars a day](https://telex.hu/belfold/2025/08/29/budapest-bulinegyed-setaloutca-dob-utca-autoforgalom-levego-munkacsoport) after the pedestrian zone opened.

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

- The 7% peak-hour share, 1.3 people per car, gravity demand and the elasticity are assumptions.
- The delay per bridge makes today match. It is not known to hold when the network changes.
- The plan was tested on the map only. No resident or engineer has reviewed it.
