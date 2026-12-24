"""Trained land model (M1 mine finder / M3 riverbed sand) for `change.detect/1`, run with ONNX Runtime.

It uses the NVIDIA GPU when the image was built with GPU=1 (docker-compose.gpu.yml) and the CPU otherwise.

The network is trained in ai/ and exported to models/khanij_land.onnx. Input: surface reflectance 0..1 in the
order B02 B03 B04 B08 B8A B11 B12; output: probability of other, mine, water, riverbed sand per pixel.
A candidate is ground the model calls mine in the after scene but not in the before scene, and where the
spectral rule in change.py also sees vegetation turn into bare ground.
"""
from __future__ import annotations

import hashlib
import os
from functools import lru_cache
from pathlib import Path

import numpy as np

METHOD_NAME = "khanij_land_unet"
METHOD_VERSION = 2       # 2: the spectral change rule must agree
MODEL_PATH = Path(os.environ.get("LAND_MODEL_PATH", "/models/khanij_land.onnx"))
BANDS = ("B02", "B03", "B04", "B08", "B8A", "B11", "B12")
MINE = 1
TILE, OVERLAP = 512, 64
MINE_AFTER_MIN = 0.5      # the after scene must look like a mine ...
MINE_GAIN_MIN = 0.4       # ... and clearly more so than the before scene
L2A_OFFSET = -1000.0      # Sentinel-2 processing baseline 04.00+ (all scenes since January 2022)


class LandModelUnavailable(RuntimeError):
    """The ONNX file or onnxruntime is missing."""


def available() -> bool:
    return MODEL_PATH.is_file()


@lru_cache(maxsize=1)
def _session():
    if not available():
        raise LandModelUnavailable(f"AI model not found at {MODEL_PATH}. Train it with ai/ or use the baseline.")
    try:
        import onnxruntime as ort
    except ImportError as exc:
        raise LandModelUnavailable("onnxruntime is not installed in this service.") from exc
    providers = ["CPUExecutionProvider"]
    if "CUDAExecutionProvider" in ort.get_available_providers():
        ort.preload_dlls()      # CUDA libraries come from the pip packages, not the system
        providers.insert(0, "CUDAExecutionProvider")
    return ort.InferenceSession(str(MODEL_PATH), providers=providers)


def device() -> str:
    """Where the model really runs. ONNX Runtime falls back to the CPU if CUDA fails to start."""
    return "gpu" if _session().get_providers()[0] == "CUDAExecutionProvider" else "cpu"


@lru_cache(maxsize=1)
def model_sha256() -> str:
    return hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest()


def _starts(size: int) -> list[int]:
    if size <= TILE:
        return [0]
    step = TILE - OVERLAP
    return sorted({*range(0, size - TILE, step), size - TILE})


def probabilities(reflectance: np.ndarray, run=None) -> np.ndarray:
    """(7, H, W) reflectance -> (4, H, W) class probabilities, blended over overlapping tiles."""
    if run is None:
        session = _session()
        run = lambda t: session.run(None, {"reflectance": t})[0]  # noqa: E731
    _, h, w = reflectance.shape
    ph, pw = max(TILE, h), max(TILE, w)
    x = np.pad(reflectance, ((0, 0), (0, ph - h), (0, pw - w)), mode="symmetric").astype("float32")
    ramp = np.minimum(np.arange(TILE) + 1, np.arange(TILE)[::-1] + 1).clip(max=OVERLAP) / OVERLAP
    weight = np.outer(ramp, ramp).astype("float32")
    total, norm = np.zeros((4, ph, pw), "float32"), np.zeros((ph, pw), "float32")
    for r in _starts(ph):
        for c in _starts(pw):
            out = run(x[None, :, r:r + TILE, c:c + TILE])[0]
            total[:, r:r + TILE, c:c + TILE] += out * weight
            norm[r:r + TILE, c:c + TILE] += weight
    return (total / norm)[:, :h, :w]


def new_mine_mask(before: np.ndarray, after: np.ndarray, run=None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(changed mask, probability gain, after probability) from two reflectance stacks on one grid."""
    p0, p1 = probabilities(before, run)[MINE], probabilities(after, run)[MINE]
    gain = p1 - p0
    return (p1 >= MINE_AFTER_MIN) & (gain >= MINE_GAIN_MIN), gain, p1
