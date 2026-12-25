"""What the words of every language share: the districts, and text that is safe to print."""

from __future__ import annotations

import html

DISTRICTS = {
    "I": "Budavár",
    "II": "",
    "III": "Óbuda-Békásmegyer",
    "IV": "Újpest",
    "V": "Belváros-Lipótváros",
    "VI": "Terézváros",
    "VII": "Erzsébetváros",
    "VIII": "Józsefváros",
    "IX": "Ferencváros",
    "X": "Kőbánya",
    "XI": "Újbuda",
    "XII": "Hegyvidék",
    "XIII": "",
    "XIV": "Zugló",
    "XV": "Rákospalota, Pestújhely, Újpalota",
    "XVI": "",
    "XVII": "Rákosmente",
    "XVIII": "Pestszentlőrinc-Pestszentimre",
    "XIX": "Kispest",
    "XX": "Pesterzsébet",
    "XXI": "Csepel",
    "XXII": "Budafok-Tétény",
    "XXIII": "Soroksár",
}
# What ``backend/scripts/describe_plan.py`` writes where the map has no name.
NO_NAME = "a street without a name"
NO_NAME_MAIN = "a main road without a name"
STREET_END = "the end of the street"
# Where main roads offer no way at all, the saving that the plan gives means nothing.
LONGEST_SAVING_S = 300


def safe(text: str) -> str:
    return html.escape(text, quote=False)
