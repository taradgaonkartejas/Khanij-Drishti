"""Cache clear Sentinel-2 scenes and labels per site as compact arrays (data/ai_cache/land/<site>.npz)."""
from concurrent.futures import ProcessPoolExecutor

import numpy as np

import common as c


def one(site: str) -> str:
    out = c.CACHE / "land" / f"{site}.npz"
    sc = c.scenes(site)
    grid = c.grid_of(sc[0][1])
    st = c.static_labels(site, grid)
    xs, ys = [], []
    for _, p in sc:
        x, v = c.load_scene(p, grid)
        xs.append((x * 10000).astype("uint16"))
        ys.append(c.scene_labels(x, v, st))
    xs, ys = np.stack(xs), np.stack(ys)
    np.savez(out, x=xs, y=ys, dates=np.array([d for d, _ in sc]))
    n = np.bincount(ys.ravel(), minlength=256) / ys.size * 100
    return (f"{site:28} scenes {len(sc):2} {xs.shape[2]}x{xs.shape[3]}  " +
            "  ".join(f"{k} {n[i]:.2f}%" for i, k in enumerate(c.CLASSES)) + f"  ignored {n[255]:.1f}%")


if __name__ == "__main__":
    (c.CACHE / "land").mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(4) as ex:
        for line in ex.map(one, c.TRAIN_SITES):
            print(line, flush=True)
