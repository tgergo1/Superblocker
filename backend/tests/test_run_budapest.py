"""The totals that the paper quotes from a run."""

import sys
from pathlib import Path

from app.models.simulation import SimulatedLink

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from run_budapest import _link_summary


def _link(highway: str, today: float, plan: float, fewer: float, boundary: bool) -> SimulatedLink:
    return SimulatedLink(
        coordinates=[[19.0, 47.5], [19.01, 47.5]],
        osm_id=1,
        highway=highway,
        baseline_vph=today,
        planned_vph=plan,
        planned_elastic_vph=fewer,
        capacity_vph=1000.0,
        baseline_vc=0.1,
        planned_vc=0.1,
        is_boundary_road=boundary,
        length_m=1000.0,
    )


def test_motorways_count_as_main_roads() -> None:
    summary = _link_summary(
        [
            _link("motorway", 1000.0, 1200.0, 1050.0, boundary=False),
            _link("trunk_link", 100.0, 100.0, 100.0, boundary=False),
            _link("tertiary", 200.0, 300.0, 260.0, boundary=True),
            _link("residential", 100.0, 10.0, 8.0, boundary=False),
        ]
    )
    assert summary["main_vkm_today"] == 1300.0
    assert summary["main_vkm_plan"] == 1600.0
    assert summary["main_vkm_plan_response"] == 1410.0
    assert summary["side_vkm_today"] == 100.0
    assert summary["side_vkm_plan"] == 10.0
    assert summary["side_vkm_plan_response"] == 8.0
    assert summary["main_km_over_10pct"] == 2.0
    assert summary["main_km_over_10pct_response"] == 1.0
