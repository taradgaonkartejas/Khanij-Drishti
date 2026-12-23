"""Teach the machine detector to work on sand banks (GPU). Writes models/khanij_sand_machines.pt and metrics.

    python ai/train_sand_machines.py            # makes the scenes, trains, scores old and new detector

Starts from khanij_machines.pt. Training scenes are SIMULATED (sand_scene.py): vehicles from the xView train split on
river stretches that are not shown in the app. Some real xView tiles stay in the mix so it does not forget them.
Scored on simulated scenes with test-split vehicles, and again on the real xView test tiles.
"""
import csv
import random
import shutil
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache

import cv2
import numpy as np

import common as c
import sand_scene as s

ROOT = c.CACHE / "sand_machines"
STRETCHES = [(site, d) for site in ("MH_Wainganga_Bhandara_sand", "MP_Chambal_Morena_sand", "BR_Son_Koilwar_sand", "MH_Tapi_Jalgaon_sand")
             for d, _ in c.scenes(site) if d[5:7] in ("01", "03", "05", "12")]
K = 20      # 640 px tiles are 19.2 Sentinel-2 pixels wide


@lru_cache
def windows(site: str, date: str) -> list[tuple[int, int]]:
    """Places with a real bright sand bank, away from the scenes shown in the app."""
    x, ok = s.river(site, date)
    ndvi, ndwi = (x[3] - x[2]) / (x[3] + x[2] + 1e-6), (x[1] - x[3]) / (x[1] + x[3] + 1e-6)
    river = cv2.dilate((ndwi > .1).astype("u1"), np.ones((25, 25), "u1")) > 0
    sand = ((ndvi < .18) & (ndwi < 0) & (x[2] > .16) & ok & river).astype("f4")
    f = cv2.boxFilter(sand, -1, (K, K), anchor=(0, 0))
    f[-K - 2:] = 0; f[:, -K - 2:] = 0
    if site in s.PLACES:
        _, _, r, k = s.PLACES[site]
        f[max(0, r - K - 5):r + 40, max(0, k - K - 5):k + 40] = 0
    return [tuple(map(int, v)) for v in np.argwhere(f > .45)]


def make(job):
    i, part, split = job
    rng = np.random.default_rng([i, {"train": 1, "val": 2, "test": 3}[part]])
    w = []
    while not w:
        site, date = STRETCHES[rng.integers(len(STRETCHES))]
        w = windows(site, date)
    r, k = w[rng.integers(len(w))]
    im, water, sand = s.ground(site, date, r, k, rng, 640)
    im, _, dry, spots, lines = s.dig(im, water, sand, rng, int(rng.integers(1, 4)))
    want = [int(rng.integers(0, m)) for m in (4, 6, 3, 6, 3)]
    out, boxes = s.park(im, water, dry, spots, lines, split, rng, want)
    name = f"sand_{part}_{i:04d}"
    cv2.imwrite(str(ROOT / "images" / part / f"{name}.jpg"), s.finish(out, rng), [cv2.IMWRITE_JPEG_QUALITY, 95])
    (ROOT / "labels" / part / f"{name}.txt").write_text("".join(
        f"{b[0]} {(b[1] + b[3]) / 1280:.5f} {(b[2] + b[4]) / 1280:.5f} {(b[3] - b[1]) / 640:.5f} {(b[4] - b[2]) / 640:.5f}\n" for b in boxes))
    return len(boxes)


if __name__ == "__main__":
    from ultralytics import YOLO
    if ROOT.exists():
        shutil.rmtree(ROOT)                                   # only this script's own scenes
    for k in ("images", "labels"):
        for part in ("train", "val", "test"):
            (ROOT / k / part).mkdir(parents=True)
    jobs = [(i, "train", "train") for i in range(700)] + [(i, "val", "val") for i in range(80)] + [(i, "test", "test") for i in range(120)]
    with ProcessPoolExecutor(8) as e:
        print("vehicles placed", sum(e.map(make, jobs, chunksize=10)), flush=True)
    random.seed(0)
    real = random.sample(sorted((s.XV / "images" / "train").iterdir()), 900)
    (ROOT / "train.txt").write_text("\n".join(p.as_posix() for p in [*(ROOT / "images" / "train").iterdir(), *real]))
    names = f"names: {list(s.NAMES)}\n"
    (ROOT / "data.yaml").write_text(f"path: {ROOT.as_posix()}\ntrain: train.txt\nval: images/val\ntest: images/test\n{names}")
    old, new = c.MODELS / "khanij_machines.pt", c.MODELS / "khanij_sand_machines.pt"
    YOLO(str(old)).train(data=str(ROOT / "data.yaml"), epochs=12, imgsz=640, batch=24, device=0, workers=4, lr0=.002,
                         optimizer="AdamW", flipud=.5, degrees=90, mosaic=.5, close_mosaic=3, project=str(c.CACHE / "yolo"),
                         name="sand", exist_ok=True, plots=False, verbose=False, seed=0)
    shutil.copy(c.CACHE / "yolo" / "sand" / "weights" / "best.pt", new)
    rows = []
    for tag, w in (("before_sand_training", old), ("sand", new)):
        for place, data, note in (("simulated_sand", ROOT / "data.yaml", "SIMULATED sand scenes, real vehicles never used in training"),
                                  ("xView_test", s.XV / "data.yaml", "real xView test tiles, 0.3 m")):
            v = YOLO(str(w)).val(data=str(data), split="test", imgsz=640, batch=24, workers=0, plots=False, verbose=False,
                                 project=str(c.CACHE / "yolo"), name="sand_val", exist_ok=True)
            r, n = v.box, int(v.nt_per_class.sum())
            rows += [[f"M4_{tag}", place, k, round(float(q), 3), n, note] for k, q in (("mAP50_all", r.map50), ("precision", r.mp), ("recall", r.mr))]
            rows += [[f"M4_{tag}", place, f"AP50_{s.NAMES[int(k)]}", round(float(r.ap50[i]), 3), n, note] for i, k in enumerate(r.ap_class_index)]
    f = c.APP_DATA / "metrics" / "m4_sand_machines.csv"
    with open(f, "w", newline="", encoding="utf-8") as fh:
        q = csv.writer(fh); q.writerow(["model", "aoi", "metric", "value", "n", "notes"]); q.writerows(rows)
    print(f.read_text())
