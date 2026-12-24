"""DOFA challenger against the U-Net on the folds both have finished. Writes metrics/m1_dofa.csv."""
import csv
import json

import numpy as np

import common as c

rows = []
folds = [k for k in range(4) if (c.CACHE / "folds" / f"dofa_fold{k}.json").exists()]
for cls, name in ((1, "M1"), (3, "M3")):
    for mode in ("full", "vnir"):
        out = {}
        for tag in ("dofa_fold", "fold"):
            cm = np.zeros((4, 4), "int64")
            for k in folds:
                r = json.loads((c.CACHE / "folds" / f"{tag}{k}.json").read_text())
                for site in r:
                    if cls == 1 or site.endswith("_sand"):      # M3 is scored on river sites only
                        cm += np.array(r[site][mode])
            out[tag] = 2 * cm[cls, cls] / max(cm[cls].sum() + cm[:, cls].sum(), 1)
        print(f"{name} {mode}: DOFA {out['dofa_fold']:.3f}  U-Net {out['fold']:.3f}  folds {folds}")
        rows += [[f"{name}_{n}", "all", f"F1_{mode}", round(float(out[t]), 3), len(folds), f"same unseen folds {folds}; n = folds"]
                 for n, t in (("DOFA", "dofa_fold"), ("UNet", "fold"))]
if len(folds) == 4:
    with open(c.APP_DATA / "metrics" / "m1_dofa.csv", "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([["model", "aoi", "metric", "value", "n", "notes"], *rows])


def new_mining_points():
    """Both networks AND the colour rule on the labelled new-mining points. Networks never trained on the site they judge;
    for Gadchiroli and Nagpur, which no fold holds, each of the four fold networks is tried."""
    import pandas as pd
    import torch

    import change_test as ct
    import land_dofa as ld
    import land_model as lm
    import train_land as tl
    d = pd.read_csv(ct.LABELS, dtype={"label": str})
    d = d[d.label.isin(["0", "1"])].reset_index(drop=True)
    y, w = (d.label == "1").to_numpy(), d.weight_ha.to_numpy()
    hit = {(t, k): np.zeros(len(d), bool) for t in ("DOFA", "UNet") for k in range(4)}
    for site, pts in d.groupby("site"):
        _, _, _, (x0, _), (x1, _) = ct.pair(site)
        a, b = x0 + .1, x1 + .1
        ndvi = lambda x: (x[3] - x[2]) / (x[3] + x[2] + 1e-6)
        bsi = lambda x: ((x[5] + x[2]) - (x[3] + x[0])) / ((x[5] + x[2]) + (x[3] + x[0]) + 1e-6)
        rule = (bsi(b) - bsi(a) > .1) & (ndvi(b) - ndvi(a) < -.15)
        held = [i for i, f in enumerate(tl.FOLDS) if site in f]
        for k in held or range(4):
            for tag, make, run, name in (("DOFA", ld.DofaLand, ld.predict, "dofa_fold"), ("UNet", lm.LandNet, lm.predict, "fold")):
                m = make().to("cuda")
                m.load_state_dict(torch.load(c.CACHE / "folds" / f"{name}{k}.pt", map_location="cuda", weights_only=True))
                m.eval()
                p0, p1 = run(m, x0)[1], run(m, x1)[1]
                on = ct.big(rule & (p1 >= .5) & (p1 - p0 >= .4))[pts.row, pts.col]
                for j in ([k] if not held else range(4)):
                    hit[tag, j][pts.index] = on
    for (tag, k), h in hit.items():
        tp, fp, fn = w[h & y].sum(), w[h & ~y].sum(), w[~h & y].sum()
        print(f"M2 {tag} + rule (unseen sites judged by fold {k}): right {int((h & y).sum())} wrong {int((h & ~y).sum())} "
              f"precision {tp / max(tp + fp, 1e-9):.2f} recall {tp / (tp + fn):.2f}")


if __name__ == "__main__" and len(folds) == 4:
    new_mining_points()
