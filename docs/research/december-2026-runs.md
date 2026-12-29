# December 2026 runs: whole neighbourhoods and a fitted traffic model

*[Magyar változat](december-2026-runs.hu.md)*

The runs behind `docs/paper/superblocks-budapest.tex`. The plan was built on 25 December 2026. It replaces every plan, cost and traffic number from before, also those of 24 December and those of the morning of 25 December (2,290 closures on the map of 31 August). The full traffic result, without per-street values, is in `runs-2026-12/impact.json`.

## How to repeat them

1. `backend/scripts/fetch_open_data.py --bbox 18.925,47.350,19.335,47.613 --year 2025` downloads the open layers. It picks the newest Overture release (2026-12-16 here). Bus and tram routes come from BKK's GTFS feed, because the Overpass server was out of reach.
2. `backend/scripts/update_streets.py streets-2026-08-31.json --out data/streets.json --boundary data/boundary.json` brings an older Overpass response up to date with OpenStreetMap's daily change files, for when no Overpass server can be reached. About 20 minutes for four months. `OVERPASS_CACHE` points the other scripts at the result.
3. `backend/scripts/run_budapest.py plan --rounds 40 --workers 4 --out runs/whole.pkl` builds the plan. About 9 minutes on four cores.
4. `backend/scripts/propose_divisions.py runs/whole.pkl --apply docs/research/runs-2026-12/dividing-lines.geojson --out runs/plan.pkl` puts in the approved lines through the very large areas.
5. `backend/scripts/check_plan.py runs/plan.pkl` checks it with a separate route search. About two minutes.
6. `backend/scripts/check_map_data.py runs/plan.pkl --roads data/roads.json --out runs/sites.csv` lists the places where a mistake in the map would change the plan. About 10 minutes.
7. `backend/scripts/describe_plan.py runs/plan.pkl --roads data/roads.json --sites runs/sites.csv --out runs/plan-book` writes every closure with its street, corners, type and cost, and the building order. `docs/plan-book` draws the plan book and the spreadsheet from it.
8. `backend/scripts/assess_street_use.py runs/plan.pkl --use data/street_use.json --out runs/street_use.json` covers walking, cycling, parking and deliveries. About 5 minutes.
9. `backend/scripts/magdolna_test.py` runs the Magdolna test. About 12 minutes.
10. `backend/scripts/run_budapest.py simulate --plan runs/plan.pkl --out runs/impact.json --workers 4` fits the traffic model to `budapest_counts.json` and compares today with the plan. About three hours on four cores with zones of 400 m; `--settings '{"zone_size_m": 800}'` takes a third of that. `--fitted runs/impact.json` repeats the comparison with the same fit, and `--settings '{"route_perception_seed": 1}'` draws other errors for the drivers.
11. `backend/scripts/check_queues.py runs/plan.pkl runs/impact.json` compares the model's queues with the bus timetable. About 2 minutes.
12. `docs/paper/figures.py --plan runs/plan.pkl --divisions runs/plan.geojson` draws the maps.

The method behind these runs, and why it changed, is in `evidence-review-2026-12.md`.

## The map

The streets are those of 25 December 2026: a response of 31 August, plus 116 daily change files. 526 ways were added in and around the city, 112 are gone, about 5,170 were edited and 2,806 corners moved. The change files leave out corners that did not change themselves, so 165 corners of new and edited streets were looked up in the weekly planet file (`planet_nodes.py`). Both come from OpenStreetMap's bucket on AWS.

## The plan

| Result | Value |
| --- | ---: |
| Areas between main roads | 566, of which 8 over 1,000 ha |
| Neighbourhoods once those 8 are divided | 582, and 12 stretches with hardly any streets |
| Already free of shortcuts | 208 |
| Shortcuts found, then left | 27,445, then 0 |
| Closures | 2,284: 2,051 bollards, 198 bus gates, 35 resident gates |
| Closures per neighbourhood that needs any | median 5, maximum 30; 141 need 1 to 3 |
| Size of neighbourhoods that need closures | median 53 ha, largest 997 ha |
| Blocks of streets with closures, proven cheapest | 606, 598 |
| Cost in solver weights, lower bound | 6,134, 6,006 (gap 2.1%) |
| Main-road length with its own timetable delay | 63.5%; the rest gets the average, 36 s/km |
| Separate check: main-road pairs with a shortcut left | 0 of 19,075 |
| The same if drivers ignore turn bans on residential streets | 44 of 19,191 |
| Junctions that lose every legal way in or out | 0 of 24,496 |
| The same for people without a permit | 0 of 24,375 |
| Junctions that residents reach only through a gate | 341 |
| Gates that let residents through | 51: the 35 resident gates and 16 of the bus gates |
| Shortcuts that open if drivers ignore today's signs | 1,200 |
| Residents in the neighbourhoods | 1,802,150 |
| Trial cost, permanent cost | €14.4M, €25.7M |
| Ten top-ranked pilots, trial cost | €707,500 |

### Closures at street level

`runs-2026-12/plan/` holds every closure and every neighbourhood as a table and as a map layer. Writing them out street by street showed two faults, both corrected:

- Two separate streets between the same two junctions, such as the two sides of a square, were listed as one closure. The plan on the August map had 8 such places. Today's plan has 2, with a closure on each street.
- A closure's position was the middle of a straight line between the two junctions. 120 of 2,290 lay more than 15 m from the street, the worst 260 m. It is now the middle along the street.

### Building order

| Stage | Neighbourhoods | Closures | With a camera | Trial | Permanent | Residents relieved | Share so far |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1. Pilots with counts | 5 | 65 | 7 | €425,000 | €744,000 | 41,505 | 5% |
| 2. Best value, to half of the residents | 149 | 808 | 15 | €2,582,500 | €6,944,000 | 396,439 | 50% |
| 3. Best value, to 80% of the residents | 91 | 732 | 72 | €4,530,000 | €8,160,000 | 281,123 | 82% |
| 4. The rest | 129 | 679 | 139 | €6,910,000 | €9,880,000 | 153,245 | 100% |

The pilots are VI-07, VII-07, VIII-16, XIII-09 and XIX-14. In 13 neighbourhoods of stage 4 fewer than 50 people live on a shortcut street. In 19 neighbourhoods, a shortcut is stopped only by a closure in another one, which has to come first or at the same time (column `build_after_or_with`).

Two faults of the plan of 24 December (2,277 closures) were corrected on the morning of 25 December:

- About 245 bollards, blocks and gates that OpenStreetMap maps in the middle of a street were ignored, so drivers were offered streets that are closed already.
- Residents' access was checked without turn bans. In a plan with the barriers corrected, 37 junctions kept only a forbidden way in or out, for example at the wholesale market. The solver now counts only legal turns, with turning round allowed on side streets.

The separate check first reported one pair with a 13-second shortcut (node 497093135 to 281414802). The saving is 9.8 seconds today. The check had timed the end of the main-road route on the planned streets, where a new closure removed the easy way on. Both searches now time route ends on today's streets.

A first version of the plan on the August map left 97 inner-city junctions with no way in except streets that need a permit today, such as those of the pedestrian zones. The solver now keeps every junction reachable without a permit where it is today. That moved 15 closures and cost 0.8% more; the number of closures stayed the same.

The small-cell plan from before December had 2,293 cells and 7,434 closures (€121M trial, €165M permanent) and left 435 pairs open.

## How much the plan depends on the assumed times

Solved with 6 search rounds instead of 40, so the totals are a little above the plan's.

| Main-road queues | Shortcuts | Closures | Of which resident gates | Blocks proven |
| --- | ---: | ---: | ---: | ---: |
| timetable (the plan's rules) | 27,445 | 2,287 | 36 | 587 of 606 |
| timetable x 0.5 | 22,005 | 2,069 | 34 | 575 of 590 |
| timetable x 1.5 | 32,105 | 2,484 | 40 | 603 of 625 |
| none | 16,930 | 1,869 | 34 | 551 of 564 |
| timetable, without junction delays | 24,773 | 2,103 | 36 | 570 of 586 |

On the rules of an earlier version (1.5 times the free-flow time on every main road, no junction delays), closing the busiest street first took 2,578 closures and the exact method 2,071.

## Where the map may be wrong

`check_map_data.py` makes the map wrong in one way at a time, keeps the closures, and searches again. The full list is in `runs-2026-12/sites-to-check.csv`, with the question to answer at each place, its coordinates and a map link, sorted by the number of shortcuts that depend on it.

| Doubt | Sites | Shortcuts that would open | Closures not needed |
| --- | ---: | ---: | ---: |
| Yards, car parks and alleys that cars may pass | 281 | 1,467 | 0 |
| Gaps of up to 30 m between two streets | 78 | 465 | 0 |
| Roads that only TomTom has | 8 | 22 | 0 |
| Streets too rough for a shortcut, driven at 15 km/h | 14 | 0 | 16 |
| Gates that may be shut | 1 | 0 | 1 |
| Turn bans at the 7 junctions where they forbid every way on | 0 | 0 | 0 |

The first 10 places account for 573 of the 1,954 shortcuts and the first 50 for 1,182. A shortcut that runs over several places is counted once. 47 more effects could not be tied to a place. Three places lie in the ten top-ranked pilots: a 3 m gap at Templom tér (XIX), an alley near Béke utca (XIII) and one off Andrássy út (VI).

The same check on the August map found 397 places. 17 of them were streets that had been added, opened to cars or given other rules since, and those alone would have opened 91 shortcuts. That is why the plan was rebuilt on today's map. Bring the streets up to date again before drawing an area.

## Dividing the eight largest areas

The lines are in `runs-2026-12/dividing-lines.geojson`. `propose_divisions.py` proposed them along the borders of the official quarters, the middle of the Danube and the edge of built-up land, and they were approved as proposed on 24 December. They give 24 neighbourhoods and 12 stretches with hardly any streets. No shortcut of today crosses a line. 64 streets do, and stay open to residents.

## Walking, cycling, parking and deliveries

From `assess_street_use.py`; all values are in `runs-2026-12/street-use.json`.

| | Today | With the plan |
| --- | ---: | ---: |
| Residents on a side street that carries a shortcut | 48.4% | 0% |
| Residents on a main road | 21.0% | the same |
| Bike trips up to 5 km that can stay on calm streets, at most a quarter longer | 0.6% | 20.3% |
| The same with safe crossings of wide main roads | | 23.7% |
| Distance cycled beside through traffic, if each metre there counts double | 42.9% | 9.2% |
| Van round trip to a shop on a side street | 55.5 min | mean +1.65, median +0.75, over 5 min for 6.4% |
| Van round trip to a shop on a main road | 55.2 min | mean +0.48, median 0.00 |

- In their own neighbourhood within a walk of about 800 m, 80.5% of residents have a food shop, 67.0% a school and 57.4% a kindergarten.
- 42.5% of the 1,069.1 km of main road with homes is more than 100 m from a marked crossing or traffic light on the map.
- OpenStreetMap describes the kerb on 6.7% of 3,604 km of residential streets, so parking spaces cannot be counted. 2,284 closures take at most 9,136 spaces, four each.
- 455 of the 23,264 shops and restaurants cannot be reached legally by van on today's map. The plan cuts off none of the others. 25 are reached only through the side streets of another neighbourhood and 1,717 only through a gate that lets residents pass. 2,106 stand on a street that gets bollards, 229 at a bus gate and 20 at a resident gate.
- The van starts at 24 random places on main roads that are joined to each other (motorways cut off by the edge of the map are left out) and keeps to main roads until it reaches the shop's neighbourhood. The bike trips run from 500 random residents to all others within 5 km. No open data says where people really ride or deliver.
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

**Belső-Erzsébetváros (district VII, 2023 and 2025).** With the built scheme in the data, 46 shortcuts remain. The plan adds nine closures: Akácfa, Dob, Dohány (bus gate), Kertész, Nyár, Paulay Ede, Síp, Székely Mihály and Wesselényi utca (bus gate). Síp utca is where [Levegő Munkacsoport counted 500 to 800 more cars a day](https://telex.hu/belfold/2025/08/29/budapest-bulinegyed-setaloutca-dob-utca-autoforgalom-levego-munkacsoport) after the pedestrian zone opened.

## Traffic model

The model was fitted on the street map of 31 August. The main run keeps the fitted values (`--fitted`) and compares today with the new plan on the map of 25 December. The tests with other draws and other assumptions were made on the August map with its plan of 2,290 closures, and are marked so.

The city is divided into 2,461 zones of about 400 m (2,465 on the August map). Until 24 December they were 800 m (758 zones). We chose the finer zones before seeing their result on the counts below, because they spread the trips over more streets and give more groups of drivers their own view of the routes. The runs for the ranges at the end use 800 m, which takes a third of the time.

Fitted: 100,348 peak-hour car trips, 41% from or to places outside the city, BPR alpha 5.3 with an exponent of 2, 19 entry points. Average trip in the main run 10.0 km, 29.1 minutes, 20.5 km/h (TomTom morning peak: 18.1 km/h).

| Bridge, peak hour | Counted | Total fitted only (August) | Main run, with a delay per bridge | Delay |
| --- | ---: | ---: | ---: | ---: |
| Árpád híd | 7,105 | 5,677 | 6,944 | 0 s |
| Margit híd | 3,599 | 4,454 | 3,678 | 269 s |
| Erzsébet híd | 4,925 | 4,095 | 5,071 | 88 s |
| Szabadság híd | 612 | 2,384 | 622 | 586 s |
| Petőfi híd | 4,352 | 4,636 | 4,417 | 236 s |
| Rákóczi híd | 5,936 | 5,283 | 5,699 | 124 s |

**Test against BKK's timetable** (`backend/scripts/check_queues.py`), 1,249 km of main road, not used for the fit: cars in the model lose 31.5 s/km at the peak, buses are given 36.3. The rank correlation over 1 km around each street is 0.28, about the same as with 800 m zones. The 20 worst streets hold 15% of all queueing.

**Test against counts.** Streets into Újlipótváros, counted by district XIII on 9 October 2024 and not used for the fit. Drivers misjudge routes by random errors, and another draw of these errors changes the result street by street, so we repeated the test with four draws on the August map:

| Zones and draw | Share of counted traffic | Correlation | Mean error, cars an hour | Median GEH |
| --- | ---: | ---: | ---: | ---: |
| 800 m, draw 2026 | 67% | 0.32 | 169 | 11.4 |
| 800 m, draw 1 | 71% | 0.15 | 186 | 10.2 |
| 800 m, draw 2 | 73% | 0.32 | 165 | 11.0 |
| 800 m, draw 3 | 70% | 0.39 | 164 | 9.5 |
| 400 m, draw 2026 | 77% | 0.44 | 151 | 8.3 |
| 400 m, draw 1 | 78% | 0.40 | 159 | 8.8 |
| 400 m, draw 2 | 78% | 0.23 | 165 | 7.6 |
| 400 m, draw 3 | 75% | 0.24 | 168 | 9.2 |
| **Main run: 400 m, draw 2026, map of 25 December** | 77% | 0.34 | 164 | 10.3 |

Smaller zones help a little: the share of the traffic is higher in every draw. Nothing else improves for certain. The correlation stays weak and differs more between draws than between zone sizes. The median GEH was lower with 400 m zones in all four draws, but the same draw on the map of December gives 10.3 again, so edits to the map move the result on single streets as much as smaller zones do. It is far above the 5 that is usually asked for. The notes of 24 December gave a correlation of 0.56 from a single draw with 800 m zones. Four draws on the corrected map give 0.15 to 0.39, so a good part of that figure was chance. The counts were known while the model was being corrected, but no value was tuned to them, and the choice of 400 m was made before its result was known.

| Street | At | Counted | Main run |
| --- | --- | ---: | ---: |
| Visegrádi utca | Szent István körút | 48 | 180 |
| Hegedűs Gyula utca | Szent István körút | 312 | 355 |
| Pannónia utca | Szent István körút | 466 | 279 |
| Tátra utca | Szent István körút | 55 | 178 |
| Katona József utca | Újpesti rakpart | 115 | 207 |
| Radnóti Miklós utca | Újpesti rakpart | 212 | 177 |
| Ipoly utca | Újpesti rakpart | 112 | 146 |
| Gogol utca | Újpesti rakpart | 508 | 51 |
| Kárpát utca | Dráva utca | 824 | 380 |
| Pannónia utca | Dráva utca | 345 | 171 |
| Hegedűs Gyula utca | Dráva utca | 260 | 72 |
| Visegrádi utca | Dráva utca | 91 | 341 |
| Gogol utca | Váci út | 345 | 413 |
| Victor Hugo utca | Váci út | 332 | 245 |
| Csanády utca | Váci út | 500 | 234 |
| Radnóti Miklós utca | Váci út | 62 | 99 |

Do not use the model for single residential streets.

## All closures at once

| Peak hour | Today | Same trips | Fewer trips (elasticity -0.5) |
| --- | ---: | ---: | ---: |
| Car trips | 100,348 | 100,348 | 95,797 |
| Average trip, minutes | 29.1 | 33.6 (+15.3%) | 32.3 (+10.8%) |
| Vehicle-km | 1,000,290 | +1.6% | -3.1% |
| Vehicle-km on main roads, motorways included | 755,801 | +20.6% | +15.3% |
| Vehicle-km on residential streets | 244,486 | -57.1% | -60.0% |
| Main roads more than 10% busier, km | | 698 | 634 |
| NO2 at homes, µg/m³ | 21.9 | 22.5 | 22.1 |

The NO2 model explains 64% of the variation between ten stations and misses a station it has not seen by 4.8 µg/m³ (root mean square), so the NO2 differences mean nothing. The same goes for noise, which depends on single streets.

**Corrected on 29 December.** Until then `run_budapest.py` told main roads from residential streets by the roads that enclose neighbourhoods. Those leave out 137 km of motorways and trunk roads with their ramps, so 68,000 of the 312,539 vehicle-km given for residential streets were on them. The notes gave +22.3% / +17.0% for main roads and -44.0% / -47.3% for residential streets. The script now goes by street class. The run was repeated with its fitted values to get the traffic of every street; it gave every other number again, and `link_summary` in `impact.json` holds the new totals.

**Ranges.** Change with the plan, for the same trips and for fewer trips. The runs on the August map are in the old count, because their traffic per street was not kept:

| Run | Trips today | Trip time | Main-road traffic | Residential traffic |
| --- | ---: | ---: | ---: | ---: |
| **Main run: 400 m zones, map and plan of 25 December** | 100,348 | +15.3% / +10.8% | +21% / +15% | -57% / -60% |
| The main run in the old count | 100,348 | +15.3% / +10.8% | +22% / +17% | -44% / -47% |
| 400 m zones, August map (as all below) | 100,348 | +14.9% / +10.6% | +22% / +17% | -44% / -47% |
| 800 m zones | 106,092 | +14.2% / +9.6% | +21% / +17% | -43% / -47% |
| 800 m, draw 1 | 106,092 | +14.0% / +9.6% | +22% / +17% | -43% / -46% |
| 800 m, draw 2 | 106,092 | +14.1% / +9.7% | +22% / +17% | -44% / -47% |
| 800 m, draw 3 | 106,092 | +14.3% / +9.9% | +21% / +16% | -43% / -46% |
| 800 m, no delay on any bridge | 105,958 | +14.3% / +9.8% | +21% / +17% | -44% / -46% |
| 800 m, 6% of the day in the peak hour | 90,937 | +14.2% / +9.8% | +21% / +16% | -43% / -46% |
| 800 m, 9% of the day in the peak hour | 136,404 | +14.2% / +9.6% | +21% / +17% | -43% / -47% |

The changes hardly move, because each run with another peak-hour share or without bridge delays is fitted again to the same measured congestion. The ranges say nothing about an error in that congestion figure or in the structure of the model.

## Caveats

- The 7% peak-hour share, 1.3 people per car, gravity demand and the elasticity are assumptions.
- The delay per bridge makes today match. It is not known to hold when the network changes.
- The plan was tested on the map only. No resident or engineer has reviewed it.
- The dividing lines were not discussed with the districts.
