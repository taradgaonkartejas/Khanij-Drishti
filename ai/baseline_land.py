"""Per-pixel gradient-boosted trees on the same folds, bands and labels. The network must beat this to be worth it."""
import csv
from concurrent.futures import ProcessPoolExecutor

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier

import common as c
from train_land import FOLDS, scores


def feats(x):
    b, g, r, n, a, s1, s2 = (x.astype("float32") / 1e4 + 1e-4)
    return np.stack([b, g, r, n, a, s1, s2, (n - r) / (n + r), (g - n) / (g + n), (s1 + r - n - b) / (s1 + r + n + b)], -1)


def fold(k):
    rng = np.random.default_rng(k)
    X, Y = [], []
    for s in c.TRAIN_SITES:
        if s in FOLDS[k]:
            continue
        z = np.load(c.CACHE / "land" / f"{s}.npz")
        x, y = z["x"], z["y"]
        for cl, n in ((0, 9000), (1, 9000), (2, 4000), (3, 6000)):
            p = np.flatnonzero(y == cl)
            if len(p):
                t, i, j = np.unravel_index(rng.choice(p, min(n, len(p)), replace=False), y.shape)
                X.append(feats(x[t, :, i, j].T))
                Y.append(np.full(len(t), cl))
    m = HistGradientBoostingClassifier(max_iter=150, random_state=0).fit(np.concatenate(X), np.concatenate(Y))
    out = {}
    for s in FOLDS[k]:
        z = np.load(c.CACHE / "land" / f"{s}.npz")
        cm = np.zeros((4, 4), "int64")
        for x, y in zip(z["x"][:, :, ::3, ::3], z["y"][:, ::3, ::3]):      # every 3rd pixel: same rates, 9x faster
            v = y != c.IGNORE
            p = m.predict(feats(x[:, v]))
            cm += np.bincount(y[v].astype(int) * 4 + p.astype(int), minlength=16).reshape(4, 4)
        out[s] = cm
    return out


if __name__ == "__main__":
    with ProcessPoolExecutor(4) as ex:
        per = {s: cm for r in ex.map(fold, range(4)) for s, cm in r.items()}
    total = sum(per.values())
    with open(c.APP_DATA / "metrics" / "baseline_land.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["model", "aoi", "metric", "value", "n", "notes"])
        for s, cm in [*per.items(), ("all", total)]:
            for k, name in ((1, "mine"), (3, "riverbed_sand")):
                if cm[k].sum() >= 110:
                    for n, v in scores(cm, k).items():
                        w.writerow(["pixel_baseline", s, f"{name}_{n}", round(float(v), 3), int(cm[k].sum()),
                                    "gradient-boosted trees per pixel; same folds; every 3rd pixel"])
                    print(s, name, {n: round(float(v), 3) for n, v in scores(cm, k).items()})
