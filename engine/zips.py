"""Situs zip code per parcel.

The county CAMA feed gives a site address but no zip or post-office city, so
the dashboard could not be searched by zip. This derives one from each parcel
centroid (data/<county>/centroids.json) against the Census 2020 ZCTA
boundaries (free, public: cb_2020_us_zcta520_500k) and writes

    data/<county>/zips.json   {"generated_at": ..., "source": ..., "zips": {"<pid>": "22630", ...}}

title_scan.py then stamps each lead parcel with "zip" and the UI searches it.

    python -m engine.zips --county fauquier [--county westmoreland]

A ZCTA is the Census approximation of a USPS zip; on a county line a parcel
can land one zip off. Good enough for searching and mailing lists.
"""
import argparse
import io
import json
import os
import sys
import zipfile
from datetime import datetime, timezone

import requests

ZCTA_URL = "https://www2.census.gov/geo/tiger/GENZ2020/shp/cb_2020_us_zcta520_500k.zip"
CACHE = ".cache/zcta"


def _now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def load_zctas(prefixes=("20", "22", "23", "24")):
    """Return list of (zip, shapely geometry) for ZCTAs starting with the given prefixes (VA + neighbors)."""
    import shapefile  # pyshp
    from shapely.geometry import shape

    os.makedirs(CACHE, exist_ok=True)
    zpath = f"{CACHE}/zcta.zip"
    if not os.path.exists(zpath):
        print("downloading Census ZCTA boundaries (~67 MB)…", file=sys.stderr)
        r = requests.get(ZCTA_URL, timeout=600)
        r.raise_for_status()
        open(zpath, "wb").write(r.content)
    z = zipfile.ZipFile(zpath)
    names = {n.rsplit(".", 1)[1]: n for n in z.namelist() if n.lower().endswith((".shp", ".dbf", ".shx"))}
    rd = shapefile.Reader(shp=io.BytesIO(z.read(names["shp"])), dbf=io.BytesIO(z.read(names["dbf"])), shx=io.BytesIO(z.read(names["shx"])))
    fld = [f[0] for f in rd.fields[1:]]
    zi = fld.index("ZCTA5CE20") if "ZCTA5CE20" in fld else fld.index("GEOID20")
    out = []
    for sr in rd.iterShapeRecords():
        zc = str(sr.record[zi])
        if zc[:2] in prefixes:
            out.append((zc, shape(sr.shape.__geo_interface__)))
    return out


def county_dir(county):
    # King George's boards live at the top of data/; the other counties have their own folder
    return "data" if county in ("king-george", "kg", "") else f"data/{county}"


def assign(county, zctas):
    from shapely.geometry import Point
    from shapely.strtree import STRtree

    base = county_dir(county)
    cen = json.load(open(f"{base}/centroids.json", encoding="utf-8"))
    geoms = [g for _, g in zctas]
    tree = STRtree(geoms)
    zips = {}
    for pid, ll in cen.items():
        if not ll or len(ll) < 2:
            continue
        pt = Point(ll[1], ll[0])
        for i in tree.query(pt, predicate="within"):
            zips[str(pid)] = zctas[int(i)][0]
            break
    json.dump({"generated_at": _now(), "source": ZCTA_URL, "parcels": len(cen), "matched": len(zips), "zips": zips},
              open(f"{base}/zips.json", "w", encoding="utf-8"), separators=(",", ":"))
    print(f"{county}: {len(zips)} of {len(cen)} parcels got a zip")
    return zips


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--county", action="append", required=True)
    a = ap.parse_args()
    zctas = load_zctas()
    print(f"{len(zctas)} ZCTAs loaded", file=sys.stderr)
    for c in a.county:
        assign(c, zctas)


if __name__ == "__main__":
    main()
