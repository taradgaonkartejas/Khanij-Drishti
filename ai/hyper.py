"""Shared helpers for the hyperspectral before/after work (AVIRIS-NG and any other cube with wavelengths).

Every cube is brought to one common set of bands (BANDS_NM), so scenes from different flights, and new sites as they
arrive, go through the same AI. Bands where the air blocks the light (around 1400 and 1900 nm) are left out.
Put new scenes in "data/new data/<site>/<name>.tif" with <name>.json next to it (needs "wavelength_nm", "date").
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

import common as c      # sets PROJ paths before rasterio
import rasterio

NEW = c.ROOT / "data" / "new data"
CACHE = c.CACHE / "hyper"
OUT = c.APP_DATA / "before_after"
CUBES = c.DATA / "15_synthetic_before_after"
MODEL = c.MODELS / "khanij_hyper_change.pt"
_all = np.arange(425, 2440, 25.0)
BANDS_NM = _all[~(((_all > 1335) & (_all < 1465)) | ((_all > 1785) & (_all < 1995)))]
SCALE = 10000.0
PLACES = {      # plain names for the app; a site not listed here shows its folder name
    "MH_Chandrapur_coal": ("Chandrapur, Maharashtra", "coal"),
    "JH_Jharia_coal": ("Jharia, Jharkhand", "coal"),
    "RJ_Zawar_zinc": ("Zawar, Rajasthan", "zinc"),
}


def band(nm: float) -> int:
    return int(np.abs(BANDS_NM - nm).argmin())


def scenes() -> dict[str, Path]:
    """Newest usable cube per site folder."""
    out = {}
    for d in sorted(p for p in NEW.iterdir() if p.is_dir()):
        for t in sorted(d.glob("*.tif"), key=lambda p: p.stat().st_mtime):
            m = t.with_suffix(".json")
            if m.is_file() and len(json.loads(m.read_text()).get("wavelength_nm", [])) >= 50:
                out[d.name] = t
    return out


def load(site: str, path: Path):
    """(bands, H, W) int16 reflectance x 10000 (memory-mapped; -1 = no data), valid mask, grid and metadata."""
    meta = json.loads(path.with_suffix(".json").read_text())
    f = CACHE / f"{site}_{path.stem}.npy"
    with rasterio.open(path) as s:
        grid = dict(crs=s.crs, transform=s.transform, height=s.height, width=s.width)
        if not f.is_file():
            wl = np.asarray(meta["wavelength_nm"], float)
            CACHE.mkdir(parents=True, exist_ok=True)
            out = np.empty((len(BANDS_NM), s.height, s.width), "int16")
            for i, nm in enumerate(BANDS_NM):
                near = np.where(np.abs(wl - nm) <= 10.5)[0]
                near = near if len(near) else [int(np.abs(wl - nm).argmin())]
                a = s.read([int(k) + 1 for k in near])
                bad = ((a < -.5) | ~np.isfinite(a)).any(0)
                out[i] = np.where(bad, -1, np.clip(a.mean(0) * SCALE, 0, 15000))
            np.save(f, out)
    x = np.load(f, mmap_mode="r")
    rgb = x[[band(650), band(550), band(475)]]
    return x, (rgb > 0).all(0), grid, meta


def rgb(x: np.ndarray, hi=None) -> tuple[np.ndarray, np.ndarray]:
    """Natural-colour uint8 picture. Pass `hi` from the first date so both dates share one brightness."""
    a = np.asarray(x[[band(650), band(550), band(475)]], "float32")
    if hi is None:
        ok = (a > 0).all(0)
        hi = np.percentile(a[:, ok], 99.3, axis=1)
        hi = 1.15 * (.35 * hi + .65 * hi.mean())          # keep some of the real colour cast, so coal stays grey
    return (np.clip(a / np.asarray(hi)[:, None, None], 0, 1) ** .72 * 255).astype("uint8").transpose(1, 2, 0), hi
