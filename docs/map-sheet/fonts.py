"""Cuts the variable fonts into the fixed ones that the sheet uses, and installs them for cairo."""

import shutil
import subprocess
from pathlib import Path

from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

import paths

CUTS = {
    "sans": ("SourceSans3.ttf", {"wght": 400}),
    "medium": ("SourceSans3.ttf", {"wght": 500}),
    "semi": ("SourceSans3.ttf", {"wght": 600}),
    "bold": ("SourceSans3.ttf", {"wght": 700}),
    "sansit": ("SourceSans3-Italic.ttf", {"wght": 400}),
    "water": ("SourceSerif4-Italic.ttf", {"wght": 400, "opsz": 10}),
    "waterbig": ("SourceSerif4-Italic.ttf", {"wght": 360, "opsz": 48}),
    "serif": ("SourceSerif4.ttf", {"wght": 400, "opsz": 11}),
    "serifb": ("SourceSerif4.ttf", {"wght": 600, "opsz": 11}),
}
FAMILY_NAMES, STYLE_NAMES = (1, 4, 6, 16), (2, 17)
installed = Path.home() / ".fonts" / "map-sheet"
installed.mkdir(parents=True, exist_ok=True)
for name, (source, axes) in CUTS.items():
    font = instantiateVariableFont(TTFont(paths.FONTS / source), axes)
    for record in font["name"].names:
        if record.nameID in FAMILY_NAMES:
            record.string = "Sheet" + name
        elif record.nameID in STYLE_NAMES:
            record.string = "Regular"
    font.save(paths.FONTS / f"{name}.ttf")
    shutil.copy(paths.FONTS / f"{name}.ttf", installed)
subprocess.run(["fc-cache", "-f"], check=True)
