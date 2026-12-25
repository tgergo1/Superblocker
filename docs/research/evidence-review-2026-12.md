# Evidence review, December 2026

*[Magyar változat](evidence-review-2026-12.hu.md)*

What recent research says about each part of the method, and what changed in the tool because of it. Read on 24 December 2026, with a focus on work from 2024 to 2026. Results of the new runs are in `december-2026-runs.md`.

## What changed

| Part | Before | Now | Why |
| --- | --- | --- | --- |
| Choosing closures | Greedy: close the busiest street, repeat | Integer programme with generated rows, solved per block of streets, with a proven lower bound | Implicit hitting set method: [Moreno-Centeno and Karp 2013](https://doi.org/10.1287/opre.1120.1139) |
| Time lost at junctions | Ignored in the shortcut search | Lights, giving way and left turns cost time on every route | Speed limits alone miss 21% of driving time, with turns and controls 8%: [Boeing and Zhou 2026](https://doi.org/10.1080/13658816.2026.2628193) |
| Queues on main roads | Same factor, 1.5, everywhere | Each road's own peak delay from the bus timetable | Rat runs follow the congestion of each main road: [Fonseca-Zamora and others 2026](https://robinlovelace.net/publications/fonseca-zamora-ratruns-2026/), Computers, Environment and Urban Systems 129:102488. Timetables are rounded and interpolated, so they are compared over 3 km: [Kalika and Kalika 2026](https://doi.org/10.32866/001c.175711) |
| Turn bans | Main roads only | Every street | Known gap from the December reevaluation |
| Injuries inside | Speed power model, up to 74% fewer | Scaled to what was measured: 35% fewer (29 to 40%) with about 47% less traffic | [Furlong and others 2025](https://doi.org/10.1136/ip-2024-045571), 113 London schemes |
| Noise | UK CRTN, 1988 | CNOSSOS-EU with the 2021 coefficients | [Delegated Directive (EU) 2021/1226](https://eur-lex.europa.eu/eli/dir_del/2021/1226/oj) |
| How streets slow down in the traffic model | Curve for American freeways (0.15, 4) | Curve that Transport for London fitted to its own counts (exponent 2); its strength is still set by TomTom's peak figure | [Casey and others 2020](https://doi.org/10.1017/dce.2020.18), who test it against 24 London sites |
| Green time at traffic lights | Every light halves a street's capacity | Crossing streets share 90% of the cycle in proportion to their traffic per lane, and 1,900 cars an hour and lane pass on green | Webster 1958; 1,900 is the base value of the Highway Capacity Manual, [used by the FHWA](https://www.fhwa.dot.gov/ohim/hpmsmanl/appn5.cfm) with a green share of 0.45 on arterials, which is what two equal streets get here |
| Route choice in the traffic model | Everyone takes the fastest route | Groups of drivers misjudge streets, with an error whose variance grows with the street's time (13% on a 10-minute route; set before looking at the counts, not tuned) | [Nielsen 1997](https://orbit.dtu.dk/en/publications/on-the-distribution-of-the-stochastic-component-in-sue-traffic-as/) |

Checking the traffic model against this evidence brought out faults in the model itself. The bus timetable gives an independent picture of where main roads queue, and the model put its queues somewhere else: 62% of its lost time sat on 20 streets.

- **Ramps** had fallen back to a default of 600 cars an hour per lane. They now have the capacity of their road class; the Highway Capacity Manual gives 1,800 or more for a single-lane ramp.
- **Trips from outside** were shared between the entries by road width alone. The M0 junction at road 3103, which leads into Péceli út, got 22% of them. The M5 got none, because its carriageways end at the edge of the map. Each entry now gets what the main roads behind it can carry into the city, all entries together (maximum flow).
- **Motorways** were counted with the residential streets in the traffic totals. They are main roads now.
- **Traffic lights** halved the capacity of the whole road before them. Árpád híd could carry fewer cars than BKK counts on it, so the model queued half of the city's lost time on the bridges and needed a made-up delay of half an hour to keep drivers off Szabadság híd. The rule in the table above replaces this.

## Main findings

**Traffic**
- Phone traces, seven low-traffic neighbourhoods in north-east London: traffic index inside -0.56 (95% interval -0.61 to -0.51, about half the traffic), boundary roads -0.08 (-0.15 to 0.00), residents' car trips out of the area about -21%, trips by former through drivers about 14% longer. [Zhang and others 2026](https://doi.org/10.1016/j.tra.2026.105047), Transportation Research A 211:105047.
- Journey times on boundary roads, five London schemes: +8.6% in the first year (2.6 to 15.0%), typically back to the old level from the second. Furlong and others 2026, SSRN 6795014 (preprint).
- Barcelona, streets that lost lanes: -14.8% against the rest of the city, neighbouring streets +0.7%, whole area of influence -4.1%. [Nello-Deakin 2022](https://doi.org/10.1016/j.cstp.2022.11.003).
- Residents' experience in London: trips inside the schemes 1 to 2 minutes longer in the first year, congestion gone by years 2 to 3. [Larrington-Spencer and others 2026](https://doi.org/10.3310/GJEV0805).

**Safety**
- 113 London schemes, 2012 to 2024: injuries inside -35% (29 to 40%), killed or seriously injured -37% (24 to 48%), boundary roads -2% (-5 to +2%). The gain disappears where a scheme is removed. [Furlong and others 2025](https://doi.org/10.1136/ip-2024-045571).
- Casualties at junctions of filtered side streets with main roads: -14% (-21 to -8%). [Furlong and others 2025](https://doi.org/10.32866/001c.143455).

**Noise and air**
- Eixample green axes, seven stations, 2022 to 2023: -3.1 dB on the daily average. [Nello-Deakin and others 2026](https://doi.org/10.1080/23748834.2026.2616563).
- WHO's HRAPIE-2 (2025): 9.5% more deaths per 10 µg/m³ of PM2.5 and 5.0% per 10 µg/m³ of NO2. The EU limits from 2030 are 10 and 20 µg/m³ (Directive 2024/2881).

## Looked at and not used

- **Generated commuting matrices** (ODGen and WEDAN, ICLR 2025; a global set of 1,625 cities, Scientific Data 2026). Synthetic, not specific to cars, and weakly validated outside the United States: a common part of commuters of 0.49 when moved to the United Kingdom.
- **A health impact estimate with HRAPIE-2.** The modelled NO2 change is several times smaller than the error of the NO2 model, so a number of deaths would be made up.
- **Modelled air quality in five London schemes** (Khreis and others 2026, Environmental Research, doi 10.1016/j.envres.2026.125093). The publisher's page could not be read, so no result is quoted.
- **Street-level speeds or counts for Budapest.** BKK's counters show about 2% less weekday traffic in 2025 than in 2024, but neither speeds nor counts per street are published as open files.
