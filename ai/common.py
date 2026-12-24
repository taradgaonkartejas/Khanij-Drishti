"""Shared paths, bands, labels and scene loading for the KhanijDrishti AI models.

Classes of the land model (one network covers M1 and M3):
  0 other   1 mine   2 water   3 riverbed sand   (255 = ignored in training and scoring)
"""
from __future__ import annotations

import os
import re
import sys
from importlib.util import find_spec
from pathlib import Path

import numpy as np

# Another program (MegNxt-Bridge) sets PROJ_LIB to an old database that breaks EPSG lookups. Use rasterio's own.
os.environ["PROJ_DATA"] = os.environ["PROJ_LIB"] = str(Path(find_spec("rasterio").origin).parent / "proj_data")
import rasterio  # noqa: E402
from rasterio.features import rasterize  # noqa: E402
from rasterio.warp import Resampling, reproject  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "api"))
from app.aois import AOIS as _APP_AOIS, bbox  # noqa: E402


def data_dir() -> Path:
    """KHANIJ_DATA, else the first folder that holds the data pack."""
    env = os.environ.get("KHANIJ_DATA")
    for p in ([Path(env)] if env else []) + [ROOT / "data" / "Data", ROOT / "data"]:
        if (p / "05_sentinel2").is_dir():
            return p
    raise SystemExit("Data pack not found. Set KHANIJ_DATA to the folder that contains 05_sentinel2.")


DATA = data_dir()
APP_DATA = DATA / "14_app_data"
MODELS = ROOT / "models"
CACHE = ROOT / "data" / "ai_cache"
SITES = [a for a in _APP_AOIS if (DATA / "05_sentinel2" / a).is_dir()]
# Never trained on: an unseen test. ai/fetch_sites.py downloads them.
UNSEEN_SITES = ("MH_Surjagarh_Gadchiroli_iron", "MH_Nagpur_manganese")
TRAIN_SITES = [a for a in SITES if a not in UNSEEN_SITES]

BANDS = ("B02", "B03", "B04", "B08", "B8A", "B11", "B12")      # data-pack order, SCL follows
CENTRES_NM = (492.4, 559.8, 664.6, 832.8, 864.7, 1613.7, 2202.4)
FWHM_NM = (66, 36, 31, 106, 21, 91, 175)
SWIR = (5, 6)
CLASSES = ("other", "mine", "water", "riverbed_sand")
IGNORE = 255
VALID_SCL = (2, 4, 5, 6, 7, 11)
L2A_OFFSET = 1000.0        # processing baseline 04.00+: reflectance = (DN - 1000) / 10000
SCENE_RE = re.compile(r"S2_(\d{4}-\d{2}-\d{2})_cc(\d+)")


def scenes(site: str, max_cloud: int = 10) -> list[tuple[str, Path]]:
    out = []
    for p in sorted((DATA / "05_sentinel2" / site).glob("S2_*.tif")):
        m = SCENE_RE.search(p.name)
        if m and int(m.group(2)) <= max_cloud:
            out.append((m.group(1), p))
    return out


def grid_of(path: Path) -> dict:
    with rasterio.open(path) as d:
        return dict(crs=d.crs, transform=d.transform, height=d.height, width=d.width)


def load_scene(path: Path, grid: dict | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Reflectance (7, H, W) float32 and a clear-pixel mask, on `grid` when given."""
    with rasterio.open(path) as d:
        same = grid is None or (d.crs == grid["crs"] and d.transform == grid["transform"]
                                and (d.height, d.width) == (grid["height"], grid["width"]))
        if same:
            a = d.read()
        else:
            a = np.zeros((d.count, grid["height"], grid["width"]), "uint16")
            for i in range(d.count):
                reproject(rasterio.band(d, i + 1), a[i], dst_crs=grid["crs"], dst_transform=grid["transform"],
                          resampling=Resampling.nearest if i == 7 else Resampling.bilinear)
    valid = np.isin(a[7], VALID_SCL) & (a[:7] > 0).all(0)
    x = np.clip((a[:7].astype("float32") - L2A_OFFSET) / 10000.0, 0, 1.5)
    return x, valid


def warp_to(path: Path, grid: dict, resampling=Resampling.nearest, fill=0) -> np.ndarray:
    with rasterio.open(path) as d:
        out = np.full((grid["height"], grid["width"]), fill, d.dtypes[0])
        reproject(rasterio.band(d, 1), out, dst_crs=grid["crs"], dst_transform=grid["transform"],
                  resampling=resampling, init_dest_nodata=False)
    return out


def burn(gdf, grid: dict, touched=False) -> np.ndarray:
    g = [x for x in gdf.to_crs(grid["crs"]).geometry if x is not None and not x.is_empty]
    shape = (grid["height"], grid["width"])
    if not g:
        return np.zeros(shape, bool)
    return rasterize(g, out_shape=shape, transform=grid["transform"], all_touched=touched).astype(bool)


def static_labels(site: str, grid: dict) -> dict[str, np.ndarray]:
    """Date-independent layers used to make labels.

    mine      human-drawn polygons: Maus 2022 or Tang & Werner 2023
    doubtful  only the 2016-24 machine predictions or OSM quarry polygons say mine -> ignored
    wc        ESA WorldCover 2021
    river     within 1 km of a large HydroRIVERS reach AND within 400 m of water ever seen by JRC
    """
    import geopandas as gpd
    from scipy.ndimage import distance_transform_edt

    box = tuple(bbox(site))
    fp = DATA / "02_mining_footprints"
    read = lambda n: gpd.read_file(fp / n, bbox=box)
    mine = burn(read("india_mining_polygons_maus2022.gpkg"), grid) | \
        burn(read("india_mining_polygons_tang_werner2023.gpkg"), grid)
    osm = read("india_osm_quarries_mines.gpkg")
    osm = osm[osm.geometry.type.isin(["Polygon", "MultiPolygon"])]
    doubt = (burn(read("india_mine_predictions_v1_4326.gpkg"), grid) | burn(osm, grid)) & ~mine
    wc = warp_to(DATA / "07_landcover_water" / f"{site}_ESA_WorldCover_2021.tif", grid)
    occ = warp_to(DATA / "07_landcover_water" / f"{site}_JRC_GSW_occurrence.tif", grid, fill=255)
    water_ever = (occ >= 5) & (occ <= 100)
    rivers = gpd.read_file(DATA / "03_hydrology_osm" / "india_hydrorivers.gpkg", bbox=box)
    size_col = next((c for c in rivers.columns if c.upper() == "UPLAND_SKM"), None)
    if size_col:
        rivers = rivers[rivers[size_col] >= 1000]
    line = burn(rivers, grid, touched=True)
    far = np.full(line.shape, np.inf)
    d_line = distance_transform_edt(~line) * 10 if line.any() else far
    d_water = distance_transform_edt(~water_ever) * 10 if water_ever.any() else far
    river = (d_line <= 1000) & (d_water <= 400)
    return dict(mine=mine, doubtful=doubt, wc=wc, river=river)


def scene_labels(x: np.ndarray, valid: np.ndarray, st: dict[str, np.ndarray]) -> np.ndarray:
    """Labels for one date. WorldCover gives water and river sand; the water index only resolves places
    where the river differs from 2021: sand now under water, or mapped channel that is dry and bare today
    (= exposed river bed; ignored when it has grown over)."""
    ndwi = (x[1] - x[3]) / (x[1] + x[3] + 1e-6)
    y = np.zeros(valid.shape, "uint8")
    sand = (st["wc"] == 60) & st["river"]
    water = st["wc"] == 80
    y[sand] = 3
    y[water] = 2
    y[sand & (ndwi > 0.05)] = 2
    ndvi = (x[3] - x[2]) / (x[3] + x[2] + 1e-6)
    y[water & (ndwi < -0.05)] = IGNORE
    y[water & st["river"] & (ndwi < -0.05) & (ndvi < 0.2)] = 3    # mapped channel that is dry and bare today
    y[(st["wc"] != 80) & ~sand & (ndwi > 0.15)] = IGNORE       # seasonal water outside the river bed
    y[(st["wc"] == 60) & ~st["river"]] = IGNORE               # bare ground that may or may not be a mine
    y[st["doubtful"]] = IGNORE
    y[st["mine"]] = 1
    y[~valid] = IGNORE
    return y


def hyperspectral_to_model_bands(cube: np.ndarray, wavelengths_nm) -> tuple[np.ndarray, list[bool]]:
    """Resample a hyperspectral reflectance cube (C, H, W; 0..1) to the model's 7 bands.

    Each model band is a Gaussian-weighted mean of the narrow bands under it. A band the sensor does not
    cover (for example short-wave infrared on a VNIR-only camera) is set to 0, which is exactly how the
    model saw missing bands in training. Resample the image to 10 m pixels before calling the model.
    """
    wl = np.asarray(wavelengths_nm, "float64")
    out = np.zeros((len(BANDS), *cube.shape[1:]), "float32")
    have = []
    for i, (c, f) in enumerate(zip(CENTRES_NM, FWHM_NM)):
        w = np.exp(-0.5 * ((wl - c) / (f / 2.355)) ** 2)
        ok = bool((np.abs(wl - c) <= f / 2).any())
        have.append(ok)
        if ok:
            out[i] = np.tensordot(w / w.sum(), cube, axes=1)
    return out, have
