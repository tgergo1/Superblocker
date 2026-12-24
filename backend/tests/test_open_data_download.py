"""The rules that turn Overture's records into the app's open data files."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from fetch_open_data import car_rules, shop_kind


def rule(access, heading=None, modes=None, **when):
    when |= {"heading": heading, "mode": modes}
    return {"access_type": access, "when": when}


@pytest.mark.parametrize(
    ("rules", "expected"),
    [
        (None, ("open", "open")),
        ([rule("denied", "backward")], ("open", "closed")),
        # A rule for bicycles says nothing about cars.
        ([rule("denied", modes=["bicycle"])], ("open", "open")),
        ([rule("denied"), rule("allowed", modes=["motor_vehicle"])], ("open", "open")),
        # "Cars allowed" does not lift the one-way sign.
        ([rule("denied", "backward"), rule("allowed", modes=["vehicle"])], ("open", "closed")),
        ([rule("allowed", recognized=["as_private"])], ("permit", "permit")),
        ([rule("allowed", using=["as_customer"])], ("destination", "destination")),
        # Rules for heavy vehicles or some hours do not count.
        ([rule("denied", vehicle=[{"dimension": "weight"}])], ("open", "open")),
        ([rule("denied", during="Mo-Fr 07:00-09:00")], ("open", "open")),
    ],
)
def test_who_may_drive_along_a_road(rules, expected):
    assert car_rules(rules) == expected


def test_cyclists_have_rules_of_their_own():
    for_bikes = {"vehicle", "bicycle"}
    assert car_rules(None, for_bikes, "closed") == ("closed", "closed")
    signed = [rule("designated", modes=["foot", "bicycle"])]
    assert car_rules(signed, for_bikes, "closed") == ("open", "open")


def test_kinds_of_shop():
    kinds = ["convenience_store", "sushi_restaurant", "electronics_store", "dental_clinic"]
    assert [shop_kind(kind) for kind in kinds] == ["food", "eating", "goods", None]
