"""Train the land model. Every site is scored by a network that never saw that site (4 site-grouped folds),
then one final network is trained on all sites and saved to models/khanij_land.pt.

    python ai/train_land.py --fold 0      # one fold (0..3)
    python ai/train_land.py --final
"""
import argparse
import csv
import json
import time

import numpy as np
import torch
from torch import nn

import common as c
import land_model as lm

FOLDS = [["MH_Wainganga_Bhandara_sand", "CG_Korba_Gevra_coal", "MH_Tapi_Jalgaon_sand"],
         ["MH_Godavari_Nanded_sand", "JH_Jharia_coal", "GA_Bicholim_iron"],
         ["MP_Chambal_Morena_sand", "MH_Chandrapur_coal", "KA_Bellary_Sandur_iron"],
         ["BR_Son_Koilwar_sand", "OD_Joda_Barbil_iron"]]
DEV = "cuda"
CROP, BATCH = 256, 16


def load_sites(sites):
    out = {}
    for s in sites:
        z = np.load(c.CACHE / "land" / f"{s}.npz")
        out[s] = (torch.from_numpy(z["x"].astype("int32").clip(0, 15000).astype("int16")).to(DEV),
                  torch.from_numpy(z["y"]).to(DEV))
    return out


class Sampler:
    """Random crops straight from GPU memory; half of them are centred on a mine or river-sand pixel."""

    def __init__(self, data, rng, drop_swir=True):
        self.drop_swir = drop_swir
        self.data, self.rng, self.sites = data, rng, list(data)
        self.pos = {}
        for s, (_, y) in data.items():
            for k in (1, 3):
                p = torch.nonzero((y == k).any(0)).cpu().numpy()
                if len(p) > 500:
                    self.pos.setdefault(k, {})[s] = p

    def batch(self):
        xs, ys = [], []
        for i in range(BATCH):
            k = {0: 1, 1: 3}.get(i % 4)
            s = self.rng.choice(list(self.pos[k]) if k in self.pos else self.sites)
            x, y = self.data[s]
            t, h, w = y.shape
            if k in self.pos:
                r, q = self.pos[k][s][self.rng.integers(len(self.pos[k][s]))]
                r, q = r - self.rng.integers(CROP), q - self.rng.integers(CROP)
            else:
                r, q = self.rng.integers(h - CROP), self.rng.integers(w - CROP)
            r, q = int(np.clip(r, 0, h - CROP)), int(np.clip(q, 0, w - CROP))
            n = int(self.rng.integers(t))
            a, b = x[n, :, r:r + CROP, q:q + CROP].float() / 1e4, y[n, r:r + CROP, q:q + CROP].long()
            rot = int(self.rng.integers(4))
            a, b = torch.rot90(a, rot, (1, 2)), torch.rot90(b, rot, (0, 1))
            if self.rng.random() < .5:
                a, b = a.flip(2), b.flip(1)
            gain = 1 + (torch.rand(1, device=DEV) - .5) * .3 + (torch.rand(7, 1, 1, device=DEV) - .5) * .1
            a = a * gain
            if self.drop_swir and self.rng.random() < .5:       # Pixxel Firefly is VNIR-only (about 470-900 nm)
                a = a.clone()
                a[list(c.SWIR)] = 0
            xs.append(a)
            ys.append(b)
        return torch.stack(xs), torch.stack(ys)


def dice(logits, y):
    m = (y != c.IGNORE)
    p = logits.softmax(1) * m[:, None]
    t = nn.functional.one_hot(torch.where(m, y, 0), 4).permute(0, 3, 1, 2) * m[:, None]
    i, s = (p * t).sum((0, 2, 3)), (p + t).sum((0, 2, 3))
    return 1 - ((2 * i + 1) / (s + 1))[1:].mean()


def train(sites, steps, seed):
    torch.manual_seed(seed)
    s = Sampler(load_sites(sites), np.random.default_rng(seed))
    m = lm.pretrained().to(DEV)
    enc = list(m.net.encoder.parameters())
    ids = {id(p) for p in enc}
    opt = torch.optim.AdamW([{"params": enc, "lr": 1e-4}, {"params": [p for p in m.parameters() if id(p) not in ids],
                                                           "lr": 6e-4}], weight_decay=1e-2)
    sch = torch.optim.lr_scheduler.OneCycleLR(opt, [1e-4, 6e-4], total_steps=steps, pct_start=.1)
    ce = nn.CrossEntropyLoss(weight=torch.tensor([1., 2., 1., 3.], device=DEV), ignore_index=c.IGNORE,
                             label_smoothing=.05)
    scaler = torch.amp.GradScaler()
    m.train()
    t0, run = time.time(), 0.
    for i in range(1, steps + 1):
        x, y = s.batch()
        with torch.autocast("cuda"):
            o = m(x)
            loss = ce(o, y) + dice(o.float(), y)
        opt.zero_grad(set_to_none=True)
        scaler.scale(loss).backward()
        scaler.step(opt)
        scaler.update()
        sch.step()
        run += loss.item()
        if i % 100 == 0:
            print(f"step {i}/{steps} loss {run / 100:.3f} {time.time() - t0:.0f}s", flush=True)
            run = 0.
    return m.eval()


def confusion(m, site, drop):
    z = np.load(c.CACHE / "land" / f"{site}.npz")
    cm = np.zeros((4, 4), "int64")
    for x, y in zip(z["x"], z["y"]):
        p = lm.predict(m, x.astype("float32") / 1e4, DEV, drop).argmax(0)
        k = y != c.IGNORE
        cm += np.bincount(y[k].astype(int) * 4 + p[k], minlength=16).reshape(4, 4)
    return cm


def scores(cm, k):
    tp, fp, fn = cm[k, k], cm[:, k].sum() - cm[k, k], cm[k].sum() - cm[k, k]
    pr, rc = tp / max(tp + fp, 1), tp / max(tp + fn, 1)
    return dict(precision=pr, recall=rc, F1=2 * pr * rc / max(pr + rc, 1e-9), IoU=tp / max(tp + fp + fn, 1))


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--fold", type=int)
    a.add_argument("--final", action="store_true")
    a.add_argument("--steps", type=int, default=1500)
    a = a.parse_args()
    c.MODELS.mkdir(exist_ok=True)
    (c.CACHE / "folds").mkdir(parents=True, exist_ok=True)
    if a.final:
        m = train(c.TRAIN_SITES, a.steps, 100)
        torch.save({"state_dict": {k: v.cpu() for k, v in m.state_dict().items()},
                    "meta": json.dumps(dict(name="khanij_land", version=1, bands=c.BANDS, centres_nm=c.CENTRES_NM,
                                            fwhm_nm=c.FWHM_NM, classes=c.CLASSES, input="reflectance 0..1 at 10 m; missing band = 0",
                                            encoder=lm.MOCO_REPO, steps=a.steps, trained_on=c.TRAIN_SITES))},
                   c.MODELS / "khanij_land.pt")
        print("saved", c.MODELS / "khanij_land.pt")
    else:
        held = FOLDS[a.fold]
        m = train([s for s in c.TRAIN_SITES if s not in held], a.steps, a.fold)
        res = {s: {mode: confusion(m, s, mode == "vnir").tolist() for mode in ("full", "vnir")} for s in held}
        (c.CACHE / "folds" / f"fold{a.fold}.json").write_text(json.dumps(res))
        torch.save(m.state_dict(), c.CACHE / "folds" / f"fold{a.fold}.pt")
        for s in held:
            for mode in ("full", "vnir"):
                cm = np.array(res[s][mode])
                print(s, mode, {c.CLASSES[k]: {n: round(float(v), 3) for n, v in scores(cm, k).items()}
                                for k in (1, 3) if cm[k].sum() > 0}, flush=True)
