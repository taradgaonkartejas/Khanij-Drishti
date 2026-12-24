"""A deliberately harsh M1 score to sit next to the normal one.

The normal score skips doubtful ground (2016-24 machine predictions or OSM say mine, the hand-drawn maps do not).
Here that ground counts as NOT a mine, and so does bare ground outside river beds. Many of those pixels really are
mines, so the truth lies between the two scores. Uses the fold networks, so every site is unseen.
"""
import csv

import numpy as np
import torch

import common as c
import land_model as lm
from train_land import FOLDS

if __name__ == "__main__":
    rows, total = [], {}
    for k, held in enumerate(FOLDS):
        m = lm.LandNet().cuda()
        m.load_state_dict(torch.load(c.CACHE / "folds" / f"fold{k}.pt", weights_only=True))
        m.eval()
        for site in held:
            sc = c.scenes(site)
            grid = c.grid_of(sc[0][1])
            mine = c.static_labels(site, grid)["mine"]
            if not mine.any():
                continue
            for mode in ("full", "vnir"):
                tp = fp = fn = 0
                for _, p in (sc[0], sc[len(sc) // 2], sc[-1]):
                    x, v = c.load_scene(p, grid)
                    q = lm.predict(m, x, "cuda", mode == "vnir").argmax(0) == 1
                    tp, fp, fn = tp + (q & mine & v).sum(), fp + (q & ~mine & v).sum(), fn + (~q & mine & v).sum()
                total[mode] = total.get(mode, np.zeros(3)) + (tp, fp, fn)
                rows.append((site, mode, tp, fp, fn))
    rows += [("all", mode, *t) for mode, t in total.items()]
    with open(c.APP_DATA / "metrics" / "m1_land_strict.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["model", "aoi", "metric", "value", "n", "notes"])
        for site, mode, tp, fp, fn in rows:
            r = dict(precision=tp / max(tp + fp, 1), recall=tp / max(tp + fn, 1), F1=2 * tp / max(2 * tp + fp + fn, 1))
            print(site, mode, {k: round(float(v), 3) for k, v in r.items()})
            for n, v in r.items():
                w.writerow(["M1_strict", site, f"{n}_{mode}", round(float(v), 3), int(tp + fn),
                            "site unseen; doubtful ground counted as NOT mine (lower bound); 3 dates"])
