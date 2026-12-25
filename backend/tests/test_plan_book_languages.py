"""The plan book in two languages: the same names in both, and Hungarian grammar."""

import csv
import inspect
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "docs" / "plan-book"))

import english
import hungarian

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


def test_every_question_about_the_map_has_a_translation():
    with (ROOT / "docs/research/runs-2026-12/sites-to-check.csv").open(
        encoding="utf-8-sig"
    ) as file:
        questions = {row["question"] for row in csv.DictReader(file)}
    assert questions
    for question in questions:
        assert hungarian.question(question).endswith("?")
    with pytest.raises(ValueError):
        hungarian.question("Is this a new question?")
