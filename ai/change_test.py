"""A small labelled test for "is this new mining ground?" and the score of both change detectors on it.

    python ai/change_test.py sample    # draws points and before/after picture sheets (detector answers hidden)
    python ai/change_test.py score     # needs 14_app_data/labels/change_points.csv with the label column filled

Eight mining sites, earliest against latest clear dry-season scene. Points are drawn at random inside five strata
(both detectors, rule only, AI only, neither near a mine, neither elsewhere). Each point is weighted by the ground it
stands for, so the scores estimate the whole area. The AI answer for a site always comes from a network that never
trained on that site. Labels: 1 new mining ground (pit, dump or mine road that was not there before), 0 not, ? unsure.
"""
import csv
import sys

import numpy as np
from scipy.ndimage import distance_transform_edt, label

import common as c

SITES = ["CG_Korba_Gevra_coal", "JH_Jharia_coal", "MH_Chandrapur_coal", "OD_Joda_Barbil_iron", "KA_Bellary_Sandur_iron",
         "GA_Bicholim_iron", *c.UNSEEN_SITES]
QUOTA = {"both": 40, "rule_only": 50, "ai_only": 50, "neither_near_mine": 50, "neither_far": 26}
LABELS = c.APP_DATA / "labels" / "change_points.csv"
SHEETS = c.CACHE / "change_sheets"
MIN_PX = 20             # 2000 m2, the app's default smallest candidate


def big(m):
    lab, _ = label(m, np.ones((3, 3)))
    keep = np.bincount(lab.ravel()) >= MIN_PX
    keep[0] = False
    return keep[lab]


def pair(site):
    dry = [s for s in c.scenes(site) if s[0][5:7] in ("12", "01")]
    g = c.grid_of(dry[0][1])
    return dry[0][0], dry[-1][0], g, c.load_scene(dry[0][1], g), c.load_scene(dry[-1][1], g)


def detectors(site, x0, x1):
    import torch
    import land_model as lm
    import train_land as tl
    from app import land_ai
    fold = next((i for i, f in enumerate(tl.FOLDS) if site in f), None)
    if fold is None:
        m = lm.load(c.MODELS / "khanij_land.pt", "cuda")
    else:
        m = lm.LandNet().to("cuda")
        m.load_state_dict(torch.load(c.CACHE / "folds" / f"fold{fold}.pt", map_location="cuda", weights_only=True))
        m.eval()
    p0, p1 = lm.predict(m, x0)[1], lm.predict(m, x1)[1]
    ai = big((p1 >= land_ai.MINE_AFTER_MIN) & (p1 - p0 >= land_ai.MINE_GAIN_MIN))
    e = 1e-6                                          # the app's rule runs on raw numbers, without the -1000 offset
    r0, r1 = x0 + .1, x1 + .1
    ndvi = lambda x: (x[3] - x[2]) / (x[3] + x[2] + e)
    bsi = lambda x: ((x[5] + x[2]) - (x[3] + x[0])) / ((x[5] + x[2]) + (x[3] + x[0]) + e)
    rule = big((bsi(r1) - bsi(r0) > .1) & (ndvi(r1) - ndvi(r0) < -.15))
    return rule, ai, np.maximum(p0, p1) >= .5


def sample():
    from PIL import Image, ImageDraw
    rng = np.random.default_rng(7)
    data, area = {}, {k: {} for k in QUOTA}
    for s in SITES:
        d0, d1, g, (x0, v0), (x1, v1) = pair(s)
        rule, ai, mine = detectors(s, x0, x1)
        mine |= c.static_labels(s, g)["mine"]
        near = distance_transform_edt(~mine) <= 100 if mine.any() else np.zeros_like(mine)
        ok = v0 & v1
        ok[:34], ok[-34:], ok[:, :34], ok[:, -34:] = 0, 0, 0, 0
        st = {"both": rule & ai, "rule_only": rule & ~ai, "ai_only": ai & ~rule, "neither_near_mine": ~rule & ~ai & near,
              "neither_far": ~rule & ~ai & ~near}
        for k, m in st.items():
            area[k][s] = np.argwhere(m & ok)
        data[s] = (d0, d1, g, x0, x1)
        print(s, d0, d1, {k: round(len(area[k][s]) / 100) for k in st}, "ha", flush=True)
    pts = []
    for k, n in QUOTA.items():
        sizes = np.array([len(area[k][s]) for s in SITES])
        for j in rng.choice(sizes.sum(), n, replace=False):
            i = int(np.searchsorted(np.cumsum(sizes), j, side="right"))
            r, q = area[k][SITES[i]][j - np.cumsum(sizes)[i] + sizes[i]]
            pts.append(dict(site=SITES[i], row=int(r), col=int(q), stratum=k, weight_ha=round(sizes.sum() / 100 / n, 3)))
    pts = [pts[i] for i in rng.permutation(len(pts))]
    SHEETS.mkdir(exist_ok=True)
    LABELS.parent.mkdir(exist_ok=True)
    chip = 64
    for i, p in enumerate(pts):
        d0, d1, g, x0, x1 = data[p["site"]]
        t = g["transform"]
        p.update(id=i, easting=t.c + t.a * (p["col"] + .5), northing=t.f + t.e * (p["row"] + .5), crs=str(g["crs"]), before=d0, after=d1, label="")
    for n in range(0, len(pts), 24):
        im = Image.new("RGB", (4 * 400, 6 * 210), "white")
        dr = ImageDraw.Draw(im)
        for j, p in enumerate(pts[n:n + 24]):
            _, _, _, x0, x1 = data[p["site"]]
            sl = np.s_[:, p["row"] - chip // 2:p["row"] + chip // 2, p["col"] - chip // 2:p["col"] + chip // 2]
            hi = np.percentile(np.concatenate([x0[sl][:3], x1[sl][:3]]), 98) + .02
            ox, oy = j % 4 * 400, j // 4 * 210
            for w, x in enumerate((x0, x1)):
                a = (np.clip(np.moveaxis(x[sl][[2, 1, 0]], 0, -1) / hi, 0, 1) ** .8 * 255).astype("uint8")
                im.paste(Image.fromarray(a).resize((194, 194), Image.BICUBIC), (ox + w * 197, oy + 14))
                cx, cy = ox + w * 197 + 97, oy + 14 + 97
                dr.ellipse((cx - 9, cy - 9, cx + 9, cy + 9), outline=(255, 0, 255), width=2)
            dr.text((ox + 2, oy + 1), f"#{p['id']}", fill="black")
        im.save(SHEETS / f"sheet{n // 24}.png")
    if LABELS.exists():
        raise SystemExit(f"{LABELS} already exists; move it away before drawing new points.")
    with open(LABELS, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, ["id", "site", "before", "after", "easting", "northing", "crs", "row", "col", "stratum", "weight_ha", "label"])
        w.writeheader()
        w.writerows(pts)
    print(len(pts), "points")


def score():
    import pandas as pd
    d = pd.read_csv(LABELS, dtype={"label": str})
    unsure = ~d.label.isin(["0", "1"])
    d = d[~unsure].copy()
    d["y"] = d.label == "1"
    rng, rows = np.random.default_rng(0), []

    def prf(x, on):
        pred = x.stratum.isin(on)
        tp, fp, fn = (x.weight_ha[a].sum() for a in (pred & x.y, pred & ~x.y, ~pred & x.y))
        pr, rc = tp / max(tp + fp, 1e-9), tp / max(tp + fn, 1e-9)
        return pr, rc, 2 * pr * rc / max(pr + rc, 1e-9), fp

    groups = [g for _, g in d.groupby("stratum")]
    note = ("labels by visual reading of 10 m Sentinel-2 pairs by the AI assistant, detector answers hidden; NOT field-checked; "
            f"area-weighted; {int(unsure.sum())} unsure points left out")
    for name, on in (("rule dBSI/dNDVI", ("both", "rule_only")), ("AI land model", ("both", "ai_only")), ("both agree", ("both",))):
        v = prf(d, on)
        boot = np.array([prf(pd.concat([g.iloc[rng.integers(len(g), size=len(g))] for g in groups]), on) for _ in range(500)])
        lo, hi = np.percentile(boot, [5, 95], 0)
        for k, m in enumerate(("precision", "recall", "F1", "false_alarm_ha")):
            rows.append(["M2", "8 mining sites", f"{m} [{name}]", round(v[k], 3), len(d), f"90% range {lo[k]:.2f}-{hi[k]:.2f}; {note}"])
            print(*rows[-1][2:4], rows[-1][5][:24])
    print(d.groupby("stratum").y.agg(["sum", "size"]))
    pd.DataFrame(rows, columns=["model", "aoi", "metric", "value", "n", "notes"]).to_csv(c.APP_DATA / "metrics" / "m2_change.csv", index=False)


if __name__ == "__main__":
    {"sample": sample, "score": score}[sys.argv[1]]()
