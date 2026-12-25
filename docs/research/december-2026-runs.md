# December 2026 runs: whole neighbourhoods and a fitted traffic model

The runs behind `docs/paper/superblocks-budapest.tex`. The plan was built on 25 December 2026. It replaces every plan, cost and traffic number from before, also those of 24 December. The full traffic result, without per-street values, is in `runs-2026-12/impact.json`.

## How to repeat them

1. `backend/scripts/fetch_open_data.py --bbox 18.925,47.350,19.335,47.613 --year 2025` downloads the open layers. It picks the newest Overture release (2026-12-16 here). Bus and tram routes come from BKK's GTFS feed, because the Overpass server was out of reach.
2. `backend/scripts/run_budapest.py plan --rounds 40 --workers 4 --out runs/whole.pkl` builds the plan from a cached Overpass response (streets of 31 August 2026). About 11 minutes on four cores.
3. `backend/scripts/propose_divisions.py runs/whole.pkl --apply docs/research/runs-2026-12/dividing-lines.geojson --out runs/plan.pkl` puts in the approved lines through the very large areas.
4. `backend/scripts/check_plan.py runs/plan.pkl` checks it with a separate route search. About two minutes.
5. `backend/scripts/check_map_data.py runs/plan.pkl --roads data/roads.json --out runs/sites.csv` lists the places where a mistake in the map would change the plan. About 10 minutes.
6. `backend/scripts/assess_street_use.py runs/plan.pkl --use data/street_use.json --out runs/street_use.json` covers walking, cycling, parking and deliveries. About 5 minutes.
7. `backend/scripts/magdolna_test.py` runs the Magdolna test. About 12 minutes.
8. `backend/scripts/run_budapest.py simulate --plan runs/plan.pkl --out runs/impact.json --workers 4` fits the traffic model to `budapest_counts.json` and compares today with the plan. `--fitted runs/impact.json` repeats the comparison with the same fit.
9. `backend/scripts/check_queues.py runs/plan.pkl runs/impact.json` compares the model's queues with the bus timetable. About 2 minutes.
10. `docs/paper/figures.py --plan runs/plan.pkl --divisions runs/plan.geojson` draws the maps.

The method behind these runs, and why it changed, is in `evidence-review-2026-12.md`.

## The plan

| Result | Value |
| --- | ---: |
| Areas between main roads | 566, of which 8 over 1,000 ha |
| Neighbourhoods once those 8 are divided | 582, and 12 stretches with hardly any streets |
| Already free of shortcuts | 209 |
| Shortcuts found, then left | 27,286, then 0 |
| Closures | 2,290: 2,058 bollards, 196 bus gates, 36 resident gates |
| Closures per neighbourhood that needs any | median 5, maximum 28; 138 need 1 to 3 |
| Size of neighbourhoods that need closures | median 53 ha, largest 997 ha |
| Blocks of streets with closures, proven cheapest | 608, 600 |
| Cost in solver weights, lower bound | 6,158, 6,032 (gap 2.1%) |
| Main-road length with its own timetable delay | 63.5%; the rest gets the average, 36 s/km |
| Separate check: main-road pairs with a shortcut left | 0 of 18,478 |
| The same if drivers ignore turn bans on residential streets | 43 of 18,598 |
| Junctions that lose every legal way in or out | 0 of 24,408 |
| The same for people without a permit | 0 of 24,291 |
| Junctions reachable only through a gate | 315 |
| Shortcuts that open if drivers ignore today's signs | 1,204 |
| Residents in the neighbourhoods | 1,801,993 |
| Trial cost, permanent cost | €14.4M, €25.7M |
| Ten top-ranked pilots, trial cost | €705,000 |

Two faults of the plan of 24 December (2,277 closures) are corrected:

- About 245 bollards, blocks and gates that OpenStreetMap maps in the middle of a street were ignored, so drivers were offered streets that are closed already.
- Residents' access was checked without turn bans. In a plan with the barriers corrected, 37 junctions kept only a forbidden way in or out, for example at the wholesale market. The solver now counts only legal turns, with turning round allowed on side streets.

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

## Where the map may be wrong

`check_map_data.py` makes the map wrong in one way at a time, keeps the closures, and searches again. The full list is in `runs-2026-12/sites-to-check.csv`, with the question to answer at each place, its coordinates and a map link, sorted by the number of shortcuts that depend on it.

| Doubt | Sites | Shortcuts that would open | Closures not needed |
| --- | ---: | ---: | ---: |
| Yards, car parks and alleys that cars may pass | 277 | 1,391 | 0 |
| Gaps of up to 30 m between two streets | 80 | 471 | 0 |
| Streets new, opened or changed since 31 August | 17 | 91 | 4 |
| Roads that only TomTom has | 8 | 25 | 0 |
| Streets too rough for a shortcut, driven at 15 km/h | 14 | 0 | 16 |
| Gates that may be shut | 1 | 0 | 1 |
| Turn bans at the 8 junctions where they forbid every way on | 0 | 0 | 0 |

The first 10 places account for 565 of the 1,978 shortcuts and the first 50 for 1,178. A shortcut that runs over several places is counted once. 59 more effects could not be tied to a place. Three places lie in the ten top-ranked pilots: a 3 m gap at Templom tér (XIX), an alley near Béke utca (XIII) and one off Andrássy út (VI).

Since August, 182 pieces of street (18.5 km) inside the city were added to the map or opened to cars, and the rules changed on 152 others. Download the streets again before drawing an area.

## Dividing the eight largest areas

The lines are in `runs-2026-12/dividing-lines.geojson`. `propose_divisions.py` proposed them along the borders of the official quarters, the middle of the Danube and the edge of built-up land, and they were approved as proposed on 24 December. They give 24 neighbourhoods and 12 stretches with hardly any streets. No shortcut of today crosses a line. 64 streets do, and stay open to residents.

## Walking, cycling, parking and deliveries

From `assess_street_use.py`; all values are in `runs-2026-12/street-use.json`.

| | Today | With the plan |
| --- | ---: | ---: |
| Residents on a side street that carries a shortcut | 48.4% | 0% |
| Residents on a main road | 21.1% | the same |
| Bike trips up to 5 km that can stay on calm streets, at most a quarter longer | 0.5% | 19.7% |
| The same with safe crossings of wide main roads | | 22.9% |
| Distance cycled beside through traffic, if each metre there counts double | 43.0% | 9.3% |
| Van round trip to a shop on a side street | 63.7 min | mean +1.71, median +0.88, over 5 min for 6.4% |
| Van round trip to a shop on a main road | 63.3 min | mean +0.54, median +0.05 |

- In their own neighbourhood within a walk of about 800 m, 80.5% of residents have a food shop, 67.0% a school and 57.4% a kindergarten.
- 42.5% of the 1,069.5 km of main road with homes is more than 100 m from a marked crossing or traffic light on the map.
- OpenStreetMap describes the kerb on 6.6% of 3,567 km of residential streets, so parking spaces cannot be counted. 2,290 closures take at most 9,160 spaces, four each.
- 458 of the 23,270 shops and restaurants cannot be reached legally by van on today's map. The plan cuts off none of the others. 25 are reached only through the side streets of another neighbourhood and 1,130 only through a resident gate. 2,119 stand on a street that gets bollards, 241 at a bus gate and 31 at a resident gate.
- The van starts at 24 random places on main roads and keeps to main roads until it reaches the shop's neighbourhood. The bike trips run from 500 random residents to all others within 5 km. No open data says where people really ride or deliver.
- Rents and shop income are left out. They need data from before and after a pilot.

## Two schemes that districts built

**Magdolna (district VIII, October 2023).** Shortcuts through the quarter on the old network, under three assumptions about former one-way streets, and today:

| Street | Before | Today | Counted before | Counted after |
| --- | ---: | ---: | ---: | ---: |
| Whole quarter | 58 / 63 / 71 | 39 | | |
| Dankó utca | 19 / 28 / 32 | 16 | 5,000 | under 2,000 |
| Lujza utca | 11 / 12 / 14 | 13 | 3,500 | under 2,000 |
| Magdolna utca | 32 / 35 / 43 | 23 | 1,200 | 600 |
| Karácsony Sándor utca | 17 / 14 / 16 | 11 | | longer peak |

Lujza utca is a miss: the count fell and the shortcut search shows no change. On the old network the solver needs four, three and five filters. Under every assumption it closes Teleki László tér, where Karácsony Sándor utca ends. The city plan has a bus gate on Karácsony Sándor utca today. Counts: [district VIII, December 2023](https://jozsefvaros.hu/otthon/hirdetotabla/hirek/2023/12/hogyan-alakul-a-magdolna-negyed-forgalomcsillapitasa/).

**Belső-Erzsébetváros (district VII, 2023 and 2025).** With the built scheme in the data, 52 shortcuts remain. The plan adds eleven closures: Akácfa, Dob (two, one of them a resident gate), Dohány (bus gate), Kertész, Király, Nagy Diófa (two), Nyár, Síp and Székely Mihály utca. Síp utca is where [Levegő Munkacsoport counted 500 to 800 more cars a day](https://telex.hu/belfold/2025/08/29/budapest-bulinegyed-setaloutca-dob-utca-autoforgalom-levego-munkacsoport) after the pedestrian zone opened.

## Traffic model

Three full runs were made. The first two showed faults in the model, which the [evidence review](evidence-review-2026-12.md) describes: where outside trips enter, and how much traffic a street with lights can carry. These are the results of the third.

Fitted: 106,062 peak-hour car trips, 38% from or to places outside the city, BPR alpha 5.1 with an exponent of 2, 758 zones, 19 entry points. Average trip 9.5 km, 27.7 minutes, 20.5 km/h (TomTom morning peak: 18.1 km/h).

| Bridge, peak hour | Counted | Total fitted only | With a delay per bridge | Delay |
| --- | ---: | ---: | ---: | ---: |
| Árpád híd | 7,105 | 5,732 | 6,513 | 0 s |
| Margit híd | 3,599 | 4,393 | 3,934 | 241 s |
| Erzsébet híd | 4,925 | 4,015 | 5,068 | 66 s |
| Szabadság híd | 612 | 2,377 | 574 | 555 s |
| Petőfi híd | 4,352 | 4,616 | 4,678 | 205 s |
| Rákóczi híd | 5,936 | 5,396 | 5,763 | 124 s |

**Test against BKK's timetable** (`backend/scripts/check_queues.py`), 1,249 km of main road, not used for the fit:

| | First run | Second run | Final run | Timetable |
| --- | ---: | ---: | ---: | ---: |
| Seconds lost per km at the peak | 12.4 | 19.7 | 31.1 | 36.3 |
| Rank correlation, 1 km around each street | 0.14 | 0.22 | 0.27 | |
| Share of all queueing on the 20 worst streets | 62% | 48% | 16% | |

**Test against counts.** Streets into Újlipótváros, counted by district XIII on 9 October 2024 and not used for the fit. Together the model carries 72% of the counted traffic (47% before the evidence review), and the correlation street by street is 0.56 (0.29 before). The median GEH is 9.1, where less than 5 is usually asked for, and the mean error is 159 cars an hour on an average of 287. The counts were known while the model was being corrected, but no value was tuned to them.

| Street | At | Counted | Modelled |
| --- | --- | ---: | ---: |
| Visegrádi utca | Szent István körút | 48 | 241 |
| Hegedűs Gyula utca | Szent István körút | 312 | 357 |
| Pannónia utca | Szent István körút | 466 | 267 |
| Tátra utca | Szent István körút | 55 | 198 |
| Katona József utca | Újpesti rakpart | 115 | 198 |
| Radnóti Miklós utca | Újpesti rakpart | 212 | 113 |
| Ipoly utca | Újpesti rakpart | 112 | 43 |
| Gogol utca | Újpesti rakpart | 508 | 153 |
| Kárpát utca | Dráva utca | 824 | 422 |
| Pannónia utca | Dráva utca | 345 | 242 |
| Hegedűs Gyula utca | Dráva utca | 260 | 24 |
| Visegrádi utca | Dráva utca | 91 | 251 |
| Gogol utca | Váci út | 345 | 292 |
| Victor Hugo utca | Váci út | 332 | 219 |
| Csanády utca | Váci út | 500 | 251 |
| Radnóti Miklós utca | Váci út | 62 | 16 |

Do not use the model for single residential streets.

## All closures at once

| Peak hour | Today | Same trips | Fewer trips (elasticity -0.5) |
| --- | ---: | ---: | ---: |
| Car trips | 106,062 | 106,062 | 101,855 |
| Average trip, minutes | 27.7 | 31.6 (+14.1%) | 30.4 (+9.7%) |
| Vehicle-km | 1,005,493 | +1.4% | -3.0% |
| Vehicle-km on main roads, motorways included | 692,439 | +21.7% | +16.7% |
| Vehicle-km on residential streets | 313,055 | -43.4% | -46.4% |
| Main roads more than 10% busier, km | | 656 | 593 |
| NO2 at homes, µg/m³ | 22.2 | 23.0 | 22.5 |

The NO2 model explains 55% of the variation between ten stations and misses a station it has not seen by 5.3 µg/m³, so the NO2 differences mean nothing. The same goes for noise, which depends on single streets.

## Caveats

- The 7% peak-hour share, 1.3 people per car, gravity demand and the elasticity are assumptions.
- The delay per bridge makes today match. It is not known to hold when the network changes.
- The plan was tested on the map only. No resident or engineer has reviewed it.
- The dividing lines were not discussed with the districts.
