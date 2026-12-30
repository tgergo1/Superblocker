"""Repeats the main traffic run with its fitted values and keeps the traffic of every street.

``run_budapest.py simulate`` saves totals only. ``python street_flows.py [workers]``, 20 minutes.
"""

import sys
from types import SimpleNamespace

import run_budapest
from app.services.simulation.capacity_simulator import CapacitySimulator

import paths

map_links = CapacitySimulator._map_links


def keep(self, network, base, plan, elastic, *args, **kwargs):
    links = network.links
    paths.save(
        {
            "lon": network.lon,
            "lat": network.lat,
            "tail": links.tail,
            "head": links.head,
            "is_main": links.is_main,
            "name": [data.get("name") for data in links.data],
            "highway": [data.get("highway") for data in links.data],
            "coords": [
                list(data["geometry"].coords) if data.get("geometry") is not None else None
                for data in links.data
            ],
            "base_flows": base.flows,
            "plan_flows": plan.flows,
            "resp_flows": elastic.flows,
        },
        paths.RUN / "links.pkl",
    )
    return map_links(self, network, base, plan, elastic, *args, **kwargs)


CapacitySimulator._map_links = keep
run_budapest.simulate(
    SimpleNamespace(
        plan=str(paths.RUN / "plan.pkl"),
        out=str(paths.RUN / "impact-again.json"),
        fitted=str(paths.RESULTS / "impact.json"),
        settings=None,
        no_counts=False,
        workers=int(sys.argv[1]) if len(sys.argv) > 1 else 4,
        coverage=None,
        scores=None,
        scores_out=None,
    )
)
