"""`change.detect`: the job contract for satellite change detection, plus its deterministic baseline.

Contract version `change.detect/1` (DATA_CONTRACT.md section 9). A job takes one before and one after
Sentinel-2 L2A GeoTIFF of the same AOI and returns candidate change polygons for officer review.
Any detector (the baseline below, or a trained M1/M2 model later) must return the same result shape,
checked by `validate_change_result`, so the API, lease audit and UI never depend on which one ran.

Baseline `s2_dbsi_dndvi` (version 1) ports the rule in the data pack's `scripts/04_derived.py`:
  valid   = SCL class in {2, 4, 5, 6, 7, 11} in both scenes (cloud, shadow, snow and no-data excluded)
  changed = valid AND dBSI > 0.1 AND dNDVI < -0.15        (after minus before)
Changed pixels are grouped into 8-connected polygons; polygons smaller than `min_area_m2` are dropped.

A candidate is a screening result, not a finding of illegal mining. The baseline has no calibrated
confidence, so `confidence` is null; `change_score` only ranks candidates within one job.

`method: "ai"` keeps a changed pixel only when the trained land model (land_ai.py) also sees new mine footprint
there. On the labelled test each signal alone was right about one time in ten; together, every time (see
ai/README.md). It misses mining that starts on ground that was already bare. The result shape is the same.
"""
from __future__ import annotations

from typing import Any

import numpy as np
import rasterio
from rasterio.features import rasterize, shapes
from rasterio.io import MemoryFile
from rasterio.warp import Resampling, calculate_default_transform, reproject, transform_bounds, transform_geom

from . import land_ai

DETECTORS = ("baseline", "ai")
CONTRACT_VERSION = "change.detect/1"
METHOD_NAME = "s2_dbsi_dndvi"
METHOD_VERSION = 1
S2_BAND_ORDER = ("B02", "B03", "B04", "B08", "B8A", "B11", "B12", "SCL")
REQUIRED_BANDS = ("B02", "B04", "B08", "B11", "SCL")
VALID_SCL_CLASSES = (2, 4, 5, 6, 7, 11)
DEFAULT_PARAMETERS = {
    "dbsi_min": 0.1,
    "dndvi_max": -0.15,
    "min_valid_fraction": 0.6,
    "min_area_m2": 2000.0,
    "reflectance_scale": 10000.0,
    "reflectance_offset": 0.0,
    "max_candidates": 500,
}
MAX_PIXELS = 25_000_000
REVIEW_STATUSES = ("needs_review", "accepted", "rejected", "edited")
DISCLAIMER = ("Screening candidates from a satellite change rule. Not a finding of illegal mining; "
              "each candidate needs officer review and field verification.")


class ChangeInputError(ValueError):
    """Raised when a scene pair cannot be used for change detection."""


def resolve_parameters(overrides: dict | None) -> dict[str, Any]:
    params = dict(DEFAULT_PARAMETERS)
    for key, value in (overrides or {}).items():
        if key in params and value is not None:
            params[key] = type(DEFAULT_PARAMETERS[key])(value)
    if not 0 < params["min_valid_fraction"] <= 1:
        raise ChangeInputError("min_valid_fraction must be between 0 and 1.")
    if params["min_area_m2"] < 0 or params["max_candidates"] < 1:
        raise ChangeInputError("min_area_m2 must be >= 0 and max_candidates >= 1.")
    return params


def _band_index(dataset) -> dict[str, int]:
    """Map band names to 1-based indexes from band descriptions, or the data-pack order for 8 bands."""
    names = [(d or "").strip().upper() for d in dataset.descriptions]
    if all(b in names for b in REQUIRED_BANDS):
        return {name: i + 1 for i, name in enumerate(names) if name}
    if dataset.count == len(S2_BAND_ORDER):
        return {name: i + 1 for i, name in enumerate(S2_BAND_ORDER)}
    raise ChangeInputError(
        "Scene must be a Sentinel-2 L2A GeoTIFF with bands B02, B04, B08, B11 and SCL "
        "(named in the band descriptions, or the data-pack order B02,B03,B04,B08,B8A,B11,B12,SCL).")


def _check_scene(dataset, role: str) -> None:
    if dataset.crs is None or not dataset.crs.is_projected:
        raise ChangeInputError(f"The {role} scene needs a projected metre CRS (the data-pack scenes are UTM).")
    if dataset.width * dataset.height > MAX_PIXELS:
        raise ChangeInputError(f"The {role} scene is larger than {MAX_PIXELS:,} pixels; crop it to the AOI.")


def _read_bands(dataset, params, grid=None, bands=REQUIRED_BANDS) -> dict[str, np.ndarray]:
    """Read the needed bands, resampled onto `grid` (crs, transform, width, height) when given."""
    idx = _band_index(dataset)
    missing = [b for b in bands if b not in idx]
    if missing:
        raise ChangeInputError(f"The scene is missing band(s) {', '.join(missing)}, which this detector needs.")
    out = {}
    for name in bands:
        if grid is None:
            arr = dataset.read(idx[name])
        else:
            crs, transform, width, height = grid
            arr = np.zeros((height, width), dtype=np.float32 if name != "SCL" else np.uint8)
            reproject(rasterio.band(dataset, idx[name]), arr, dst_transform=transform, dst_crs=crs,
                      dst_nodata=0, resampling=Resampling.nearest if name == "SCL" else Resampling.bilinear)
        if name == "SCL":
            out[name] = arr.astype(np.uint8)
        else:
            out[name] = (arr.astype(np.float32) + params["reflectance_offset"]) / params["reflectance_scale"]
    return out


def _indices(b: dict[str, np.ndarray], shift: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
    if shift:
        b = {k: v + shift for k, v in b.items() if k != "SCL"}
    with np.errstate(divide="ignore", invalid="ignore"):
        ndvi = (b["B08"] - b["B04"]) / (b["B08"] + b["B04"])
        bsi_num = (b["B11"] + b["B04"]) - (b["B08"] + b["B02"])
        bsi_den = (b["B11"] + b["B04"]) + (b["B08"] + b["B02"])
        bsi = bsi_num / bsi_den
    return ndvi, bsi


def _scene_report(dataset, role: str, valid: np.ndarray, meta: dict | None) -> dict[str, Any]:
    meta = meta or {}
    return {
        "role": role,
        "filename": meta.get("filename"),
        "acquired": meta.get("acquired"),
        "sha256": meta.get("sha256"),
        "asset_id": meta.get("asset_id"),
        "crs": dataset.crs.to_string(),
        "width": dataset.width,
        "height": dataset.height,
        "resolution_m": round(abs(dataset.transform.a), 3),
        "valid_fraction": round(float(valid.mean()), 4),
    }


def detect_change(before_bytes: bytes, after_bytes: bytes, overrides: dict | None = None,
                  aoi_id: str | None = None, source_meta: dict | None = None) -> dict[str, Any]:
    """Run the baseline on a before/after scene pair and return a `change.detect/1` result."""
    return detect_change_with_rasters(before_bytes, after_bytes, overrides, aoi_id, source_meta)[0]


def detect_change_with_rasters(before_bytes: bytes, after_bytes: bytes, overrides: dict | None = None,
                               aoi_id: str | None = None, source_meta: dict | None = None):
    """Like detect_change, plus the rasters to store as artifacts: {name: (bytes, media_type, meta)}."""
    params = resolve_parameters(overrides)
    detector = (overrides or {}).get("method") or "baseline"
    if detector not in DETECTORS:
        raise ChangeInputError(f"Unknown detector {detector!r}; use one of {', '.join(DETECTORS)}.")
    use_ai = detector == "ai"
    if use_ai and params["reflectance_offset"] == 0:
        params["reflectance_offset"] = land_ai.L2A_OFFSET
    bands = (*land_ai.BANDS, "SCL") if use_ai else REQUIRED_BANDS
    source_meta = source_meta or {}
    try:
        with MemoryFile(before_bytes) as mb, mb.open() as before, \
             MemoryFile(after_bytes) as ma, ma.open() as after:
            _check_scene(before, "before")
            _check_scene(after, "after")
            grid = (before.crs, before.transform, before.width, before.height)
            same_grid = (after.crs == before.crs and after.transform == before.transform
                         and after.width == before.width and after.height == before.height)
            b0 = _read_bands(before, params, bands=bands)
            b1 = _read_bands(after, params, None if same_grid else grid, bands)

            valid0 = np.isin(b0["SCL"], VALID_SCL_CLASSES)
            valid1 = np.isin(b1["SCL"], VALID_SCL_CLASSES)
            reports = [_scene_report(before, "before", valid0, source_meta.get("before")),
                       _scene_report(after, "after", valid1, source_meta.get("after"))]
            for report in reports:
                if report["valid_fraction"] < params["min_valid_fraction"]:
                    raise ChangeInputError(
                        f"The {report['role']} scene has only {report['valid_fraction']:.0%} clear pixels "
                        f"(minimum {params['min_valid_fraction']:.0%}). Pick a clearer date; monsoon "
                        "scenes are the gap that Sentinel-1 radar fills.")

            # The rule's thresholds were set on reflectance without the L2A offset, so the AI method takes it out here.
            shift = -params["reflectance_offset"] / params["reflectance_scale"] if use_ai else 0.0
            ndvi0, bsi0 = _indices(b0, shift)
            ndvi1, bsi1 = _indices(b1, shift)
            dndvi, dbsi = ndvi1 - ndvi0, bsi1 - bsi0
            valid = valid0 & valid1 & np.isfinite(dndvi) & np.isfinite(dbsi)
            changed = valid & (dbsi > params["dbsi_min"]) & (dndvi < params["dndvi_max"])
            gain = None
            if use_ai:
                stacks = [np.clip(np.stack([b[n] for n in land_ai.BANDS]), 0, 1.5) for b in (b0, b1)]
                mine, gain, _ = land_ai.new_mine_mask(*stacks)
                changed &= mine

            pixel_area = abs(before.transform.a * before.transform.e)
            crs, transform = before.crs, before.transform
            bounds_wgs84 = [round(v, 6) for v in transform_bounds(crs, "EPSG:4326", *before.bounds)]
    except rasterio.errors.RasterioIOError as exc:
        raise ChangeInputError("Could not read the scene as a GeoTIFF.") from exc

    # One polygon per 8-connected changed region, then burn the polygons back to get per-region stats.
    features = [geom for geom, _ in shapes(changed.astype(np.uint8), mask=changed, connectivity=8,
                                           transform=transform)]
    candidates = []
    if features:
        labels = rasterize(((g, i) for i, g in enumerate(features, start=1)), out_shape=changed.shape,
                           transform=transform, fill=0, dtype="int32")
        labels[~changed] = 0
        counts = np.bincount(labels.ravel(), minlength=len(features) + 1)
        sum_dbsi = np.bincount(labels.ravel(), weights=np.where(changed, dbsi, 0).ravel(), minlength=len(features) + 1)
        sum_dndvi = np.bincount(labels.ravel(), weights=np.where(changed, dndvi, 0).ravel(), minlength=len(features) + 1)
        if use_ai:
            sum_gain = np.bincount(labels.ravel(), weights=np.where(changed, gain, 0).ravel(), minlength=len(features) + 1)
        for i, geom in enumerate(features, start=1):
            if counts[i] == 0:
                continue
            area = float(counts[i] * pixel_area)
            if area < params["min_area_m2"]:
                continue
            mean_dbsi = float(sum_dbsi[i] / counts[i])
            mean_dndvi = float(sum_dndvi[i] / counts[i])
            candidates.append({
                "type": "Feature",
                "geometry": transform_geom(crs, "EPSG:4326", geom, precision=6),
                "properties": {
                    "area_m2": round(area, 1),
                    "pixel_count": int(counts[i]),
                    "mean_dbsi": round(mean_dbsi, 4),
                    "mean_dndvi": round(mean_dndvi, 4),
                    "change_score": round(float(np.clip(sum_gain[i] / counts[i], 0, 1)), 4) if use_ai else round(min(1.0, (mean_dbsi - params["dbsi_min"]) / 0.3 * 0.5
                                              + (params["dndvi_max"] - mean_dndvi) / 0.5 * 0.5), 4),
                    "confidence": None,
                    "lease_id": None,
                    "inside_lease": None,
                    "review_status": "needs_review",
                    "simulated": False,
                },
            })
    candidates.sort(key=lambda f: f["properties"]["area_m2"], reverse=True)
    truncated = len(candidates) > params["max_candidates"]
    candidates = candidates[:params["max_candidates"]]
    for rank, feat in enumerate(candidates, start=1):
        feat["properties"] = {"candidate_id": f"C{rank:04d}", **feat["properties"]}

    warnings = []
    if not same_grid:
        warnings.append("After scene was resampled onto the before-scene grid.")
    if truncated:
        warnings.append(f"Only the {params['max_candidates']} largest candidates are returned.")
    if params["reflectance_offset"] == 0:
        warnings.append("No L2A reflectance offset applied; scenes from processing baseline 04.00+ "
                        "may need reflectance_offset=-1000.")
    method = {"name": METHOD_NAME, "version": METHOD_VERSION, "parameters": params}
    if use_ai:
        method = {"name": land_ai.METHOD_NAME, "version": land_ai.METHOD_VERSION, "model_sha256": land_ai.model_sha256(),
                  "device": land_ai.device(),
                  "parameters": {**{k: params[k] for k in ("dbsi_min", "dndvi_max", "min_valid_fraction", "min_area_m2", "reflectance_scale",
                                                           "reflectance_offset", "max_candidates")},
                                 "mine_after_min": land_ai.MINE_AFTER_MIN, "mine_gain_min": land_ai.MINE_GAIN_MIN}}
        warnings.append("change_score is the model's mean gain in mine probability. It is not a calibrated confidence.")
    rasters = render_change_rasters(changed, valid, dbsi, dndvi, crs, transform)
    return {
        "contract_version": CONTRACT_VERSION,
        "job_type": "change.detect",
        "aoi_id": aoi_id,
        "method": {**method, "valid_scl_classes": list(VALID_SCL_CLASSES)},
        "sources": reports,
        "grid": {"crs": crs.to_string(), "resolution_m": round(abs(transform.a), 3),
                 "width": int(changed.shape[1]), "height": int(changed.shape[0]), "bounds_wgs84": bounds_wgs84},
        "summary": {
            "valid_overlap_fraction": round(float(valid.mean()), 4),
            "changed_pixels": int(changed.sum()),
            "changed_area_m2": round(float(changed.sum() * pixel_area), 1),
            "candidate_count": len(candidates),
            "candidate_area_m2": round(sum(f["properties"]["area_m2"] for f in candidates), 1),
        },
        "candidates": {"type": "FeatureCollection", "features": candidates},
        "artifacts": {},
        "warnings": warnings,
        "disclaimer": DISCLAIMER,
    }, rasters


def _geotiff(arrays, dtype, nodata, crs, transform, descriptions) -> bytes:
    height, width = arrays[0].shape
    with MemoryFile() as mem:
        with mem.open(driver="GTiff", width=width, height=height, count=len(arrays), dtype=dtype, crs=crs,
                      transform=transform, nodata=nodata, compress="deflate", tiled=True,
                      blockxsize=256, blockysize=256) as ds:
            for i, arr in enumerate(arrays, start=1):
                ds.write(arr.astype(dtype), i)
            ds.descriptions = descriptions
        return mem.read()


def render_change_rasters(changed, valid, dbsi, dndvi, crs, transform) -> dict[str, tuple[bytes, str, dict]]:
    """The change mask and index rasters on the analysis grid, plus a WGS84 PNG overlay for the map.

    change_mask.tif     uint8: 1 changed, 0 unchanged, 255 masked (cloud, shadow, no data)
    change_indices.tif  float32 bands dBSI, dNDVI (NaN where masked)
    change_overlay.png  RGBA in EPSG:4326, changed pixels red, the rest transparent; drape at bounds_wgs84
    """
    mask = np.where(valid, changed.astype(np.uint8), 255).astype(np.uint8)
    out = {
        "change_mask": (_geotiff([mask], "uint8", 255, crs, transform, ("change_mask",)), "image/tiff",
                        {"crs": crs.to_string(), "values": {"1": "changed", "0": "unchanged", "255": "masked"}}),
        "change_indices": (_geotiff([np.where(valid, dbsi, np.nan), np.where(valid, dndvi, np.nan)], "float32",
                                    float("nan"), crs, transform, ("dBSI", "dNDVI")), "image/tiff",
                           {"crs": crs.to_string(), "bands": ["dBSI", "dNDVI"]}),
    }
    height, width = mask.shape
    dst_transform, dst_w, dst_h = calculate_default_transform(
        crs, "EPSG:4326", width, height, *rasterio.transform.array_bounds(height, width, transform))
    wgs = np.zeros((dst_h, dst_w), dtype=np.uint8)
    reproject(changed.astype(np.uint8), wgs, src_transform=transform, src_crs=crs, dst_transform=dst_transform,
              dst_crs="EPSG:4326", resampling=Resampling.nearest)
    rgba = np.zeros((4, dst_h, dst_w), dtype=np.uint8)
    rgba[0][wgs == 1] = 230
    rgba[1][wgs == 1] = 40
    rgba[2][wgs == 1] = 40
    rgba[3][wgs == 1] = 200
    with MemoryFile() as mem:
        with mem.open(driver="PNG", width=dst_w, height=dst_h, count=4, dtype="uint8") as ds:
            ds.write(rgba)
        png = mem.read()
    west, north = dst_transform.c, dst_transform.f
    east, south = west + dst_transform.a * dst_w, north + dst_transform.e * dst_h
    out["change_overlay"] = (png, "image/png", {"crs": "EPSG:4326",
                                                 "bounds_wgs84": [round(west, 6), round(south, 6),
                                                                  round(east, 6), round(north, 6)]})
    return out


def validate_change_result(result: dict) -> None:
    """Raise ValueError if a detector's output does not follow `change.detect/1`."""
    def need(cond, msg):
        if not cond:
            raise ValueError(f"change.detect/1: {msg}")
    need(result.get("contract_version") == CONTRACT_VERSION, "wrong contract_version")
    need(result.get("job_type") == "change.detect", "job_type must be change.detect")
    for key in ("method", "sources", "grid", "summary", "candidates", "warnings", "disclaimer"):
        need(key in result, f"missing {key}")
    need({"name", "version", "parameters"} <= set(result["method"]), "method needs name, version, parameters")
    need([s.get("role") for s in result["sources"]] == ["before", "after"], "sources must be [before, after]")
    fc = result["candidates"]
    need(fc.get("type") == "FeatureCollection", "candidates must be a FeatureCollection")
    ids = set()
    for f in fc["features"]:
        p = f.get("properties", {})
        need(f.get("geometry", {}).get("type") in ("Polygon", "MultiPolygon"), "candidate geometry must be a polygon")
        for key in ("candidate_id", "area_m2", "change_score", "confidence", "review_status", "simulated"):
            need(key in p, f"candidate missing {key}")
        need(p["candidate_id"] not in ids, "duplicate candidate_id")
        ids.add(p["candidate_id"])
        need(p["review_status"] in REVIEW_STATUSES, "bad review_status")
        need(p["confidence"] is None or 0 <= p["confidence"] <= 1, "confidence must be null or 0..1")
    need(result["summary"].get("candidate_count") == len(fc["features"]), "summary.candidate_count mismatch")
    need(isinstance(result.get("artifacts", {}), dict), "artifacts must be an object")
    for name, art in result.get("artifacts", {}).items():
        need({"asset_id", "sha256", "media_type", "url"} <= set(art), f"artifact {name} needs asset_id, sha256, media_type, url")
