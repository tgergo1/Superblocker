"""Downloads what the map shows besides the plan: Overture Maps layers, the relief and the fonts.

``python fetch.py`` gets everything, ``python fetch.py rail water`` only the named parts.
"""

import sys
import urllib.request

import fetch_open_data
import pyarrow.compute as pc
import pyarrow.dataset as ds
import pyarrow.fs as pfs

import paths

WEST, SOUTH, EAST, NORTH = 18.84, 47.30, 19.42, 47.67
KIND = pc.field("subtype")
MAIN = ["motorway", "trunk", "primary", "secondary", "tertiary"]
PLACES = ["locality", "neighborhood", "macrohood", "microhood", "county", "localadmin"]
LAYERS = {
    "rail": ("transportation", "segment", ["rail_flags"], KIND == "rail"),
    "roads": (
        "transportation",
        "segment",
        [],
        (KIND == "road") & pc.field("class").isin(MAIN),
    ),
    "land": ("base", "land", ["elevation"], None),
    "water": ("base", "water", [], None),
    "use": ("base", "land_use", [], None),
    "infra": (
        "base",
        "infrastructure",
        [],
        KIND.isin(["bridge", "transit", "airport", "pier"]),
    ),
    "div": ("divisions", "division", ["population"], KIND.isin(PLACES)),
    "build": ("buildings", "building", None, None),
}
DEM = "https://copernicus-dem-30m.s3.amazonaws.com/{0}/{0}.tif"
GOOGLE = "https://raw.githubusercontent.com/google/fonts/main/ofl/"
FONT_FILES = {
    "SourceSans3.ttf": "sourcesans3/SourceSans3%5Bwght%5D.ttf",
    "SourceSans3-Italic.ttf": "sourcesans3/SourceSans3-Italic%5Bwght%5D.ttf",
    "SourceSerif4.ttf": "sourceserif4/SourceSerif4%5Bopsz,wght%5D.ttf",
    "SourceSerif4-Italic.ttf": "sourceserif4/SourceSerif4-Italic%5Bopsz,wght%5D.ttf",
}


def overture(release: str, theme: str, kind: str, extra: list[str] | None, only) -> list[dict]:
    dataset = ds.dataset(
        f"{fetch_open_data.OVERTURE_BUCKET}/{release}/theme={theme}/type={kind}/",
        filesystem=pfs.S3FileSystem(anonymous=True, region="us-west-2"),
        format="parquet",
    )
    inside = (
        (pc.field("bbox", "xmin") < EAST)
        & (pc.field("bbox", "xmax") > WEST)
        & (pc.field("bbox", "ymin") < NORTH)
        & (pc.field("bbox", "ymax") > SOUTH)
    )
    columns = [] if extra is None else ["names", "subtype", "class", *extra]
    rows = []
    for batch in dataset.scanner(
        columns=[*columns, "geometry"],
        filter=inside if only is None else inside & only,
        batch_size=20000,
        batch_readahead=2,
        fragment_readahead=2,
    ).to_batches():
        rows += batch.to_pylist()
    return rows


if __name__ == "__main__":
    wanted = sys.argv[1:] or [*LAYERS, "relief", "fonts"]
    layers = [name for name in wanted if name in LAYERS]
    release = fetch_open_data._overture_release() if layers else ""
    for name in layers:
        found = overture(release, *LAYERS[name])
        paths.save(found, paths.DATA / f"{name}.pkl")
        print(name, len(found))
    if "relief" in wanted:
        for tile in ("N47_00_E018", "N47_00_E019"):
            source = DEM.format(f"Copernicus_DSM_COG_10_{tile}_00_DEM")
            urllib.request.urlretrieve(source, paths.DATA / f"{tile}.tif")
    if "fonts" in wanted:
        for file, source in FONT_FILES.items():
            urllib.request.urlretrieve(GOOGLE + source, paths.FONTS / file)
