"""Where the sheet reads and writes. MAP_SHEET_WORK names another folder than runs/map-sheet."""

import json
import os
import pickle
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORK = Path(os.environ.get("MAP_SHEET_WORK", "runs/map-sheet"))
RUN = WORK / "run"  # the plan and the traffic run
DATA = WORK / "data"  # layers made from open data
FONTS = WORK / "fonts"
OUT = WORK / "out"
RESULTS = HERE.parent / "research" / "runs-2026-12"
SHEETS = {"en": "budapest-map-sheet-en.pdf", "hu": "budapest-terkeplap-hu.pdf"}
for folder in (RUN, DATA, FONTS, OUT):
    folder.mkdir(parents=True, exist_ok=True)


def load(path: Path):
    with open(path, "rb") as handle:
        return json.load(handle) if path.suffix == ".json" else pickle.load(handle)


def save(value, path: Path) -> None:
    if path.suffix == ".json":
        path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    else:
        path.write_bytes(pickle.dumps(value))
