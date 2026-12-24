"""Download the two DGM demo sites (Gadchiroli iron ore, Nagpur manganese) that the data pack lacks.

Runs the data pack's own scripts (data/scripts/02_rasters_pc.py and 04_derived.py) on these sites only, so the
files match the other 11. Source: Microsoft Planetary Computer, open data, no account.

    python ai/fetch_sites.py dem lulc s2 s1     # download; finished files are skipped
    python ai/fetch_sites.py derive             # index stacks, radar layers, height change
"""
import importlib.util
import sys
import types

import common as c  # first: it repairs the PROJ path before rasterio loads

NEW = ("MH_Surjagarh_Gadchiroli_iron", "MH_Nagpur_manganese")


def pack_script(name: str):
    cfg = types.ModuleType("aoi_config")
    cfg.ROOT = c.DATA
    cfg.AOIS = {k: {**c._APP_AOIS[k], "half": 0.06, "bbox": tuple(c.bbox(k))} for k in NEW}
    sys.modules["aoi_config"] = cfg
    spec = importlib.util.spec_from_file_location("pack_" + name[:2], c.DATA / "scripts" / name)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def derive():
    import pandas as pd
    d = pack_script("04_derived.py")
    table = d.DER / "dsm_differencing_volumes_2000_2013.csv"
    old = pd.read_csv(table) if table.exists() else None
    d.dem()                                   # rewrites the table with only the new sites, so merge the old rows back
    if old is not None:
        new = pd.read_csv(table)
        pd.concat([old[~old.aoi.isin(new.aoi)], new]).to_csv(table, index=False)
    d.s2()
    d.s1()


if __name__ == "__main__":
    for job in sys.argv[1:] or ["dem", "lulc", "s2", "s1", "derive"]:
        if job == "derive":
            derive()
        else:
            m = pack_script("02_rasters_pc.py")
            {"dem": m.dems, "lulc": m.lulc, "s2": m.s2, "s1": m.s1}[job]()
