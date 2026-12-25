"""The plan book in two languages: the same names in both, and Hungarian grammar."""

import csv
import inspect
import re
import sys
from pathlib import Path

import pytest

from app.services.network.car_access import GATES, CarAccess

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "docs" / "plan-book"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import english
import hungarian
from check_map_data import MAIN, ROUGH_SURFACES, STREETS

ROOT = Path(__file__).resolve().parents[2]
SOURCES = [
    ROOT / "docs" / "plan-book" / name for name in ("sheets.py", "make_book.py", "make_workbook.py")
]


def test_both_languages_hold_every_name_that_the_book_uses():
    used = {
        name
        for path in SOURCES
        for name in re.findall(r"\bsay\.(\w+)", path.read_text(encoding="utf-8"))
    }
    assert len(used) > 50
    for name in used:
        ours, theirs = getattr(english, name), getattr(hungarian, name)
        assert callable(ours) == callable(theirs), name
        if inspect.isfunction(ours):
            assert len(inspect.signature(ours).parameters) == len(
                inspect.signature(theirs).parameters
            ), name


@pytest.mark.parametrize(
    ("word", "article"),
    [
        ("Baross utca", "a"),
        ("Üllői út", "az"),
        ("II. Rákóczi Ferenc utca", "a"),
        ("V. utca", "az"),
        ("IV. kerület", "a"),
        ("1. utca", "az"),
        ("16. utca", "a"),
        ("516. utca", "az"),
        ("M3 autópálya", "az"),
    ],
)
def test_the_article_follows_the_sound(word, article):
    assert hungarian.article(word) == article


def test_streets_take_their_endings():
    assert hungarian.bent("Király utca", hungarian.ON) == "a Király utcán"
    assert hungarian.bent("Üllői út", hungarian.FROM) == "az Üllői útról"
    assert hungarian.bent("Baross tér", hungarian.ONTO) == "a Baross térre"


@pytest.mark.parametrize(
    ("english_text", "hungarian_text"),
    [
        (
            "Sörgyár utca: oneway is now yes since the plan",
            "Sörgyár utca: a terv készülte óta megváltozott, most egyirányú.",
        ),
        (
            "Street: motor_vehicle is now no, oneway is now no since the plan",
            "Névtelen utca: a terv készülte óta megváltozott, most autóval nem járható és kétirányú.",
        ),
        (
            "Fő utca: highway is now tertiary_link since the plan",
            "Fő utca: a terv készülte óta megváltozott, most harmadrendű főút összekötő ága.",
        ),
        (
            "a road without a name: new on the map, or opened to cars, since the plan",
            "Névtelen utca: a terv készülte óta került a térképre, vagy azóta járható autóval.",
        ),
    ],
)
def test_changes_on_a_newer_map_have_a_translation(english_text, hungarian_text):
    assert hungarian.question(english_text) == hungarian_text


def test_every_value_that_the_map_check_can_name_has_a_word():
    assert set(hungarian.GATES) >= GATES
    assert set(hungarian.SURFACES) >= ROUGH_SURFACES | {"broken"}
    assert set(hungarian.CLASSES) == STREETS | {name.removesuffix("_link") for name in MAIN}
    for access in CarAccess:
        now = {"open": "yes", "closed": "no"}.get(access.value, access.value)
        assert f"motor_vehicle is now {now}" in hungarian.CHANGES


def test_every_question_about_the_map_has_a_translation():
    with (ROOT / "docs/research/runs-2026-12/sites-to-check.csv").open(
        encoding="utf-8-sig"
    ) as file:
        questions = {row["question"] for row in csv.DictReader(file)}
    assert questions
    for question in questions:
        assert hungarian.question(question).endswith("?")
    with pytest.raises(ValueError, match="new question"):
        hungarian.question("Is this a new question?")
