"""Train the "new digging" AI on hyperspectral pairs (GPU). Writes models/khanij_hyper_change.pt and metrics.

    python ai/train_hyper_change.py --steps 2500

The "after" images are SIMULATED (hyper_synth.py). The scores say how well it finds simulated digging on ground it
never saw. They do not say how well it works on a real second flight; that needs a real pair.
"""
import argparse
import csv
import time

import numpy as np
import torch
from torch import nn

import hyper as h
import hyper_synth as hs


def block(a, b):
    return nn.Sequential(nn.Conv2d(a, b, 3, padding=1, bias=False), nn.GroupNorm(8, b), nn.GELU(),
                         nn.Conv2d(b, b, 3, padding=1, bias=False), nn.GroupNorm(8, b), nn.GELU())


class HyperChange(nn.Module):
    """Both dates go through the same spectral layers; a small U-Net then looks at them and at their difference."""

    def __init__(self, bands: int, w: int = 32):
        super().__init__()
        self.spec = nn.Sequential(nn.Conv2d(bands * 2, 96, 1), nn.GELU(), nn.Conv2d(96, w, 1), nn.GELU())
        self.e1, self.e2, self.e3 = block(w * 3, w * 2), block(w * 2, w * 3), block(w * 3, w * 4)
        self.d2, self.d1 = block(w * 7, w * 3), block(w * 5, w * 2)
        self.out = nn.Conv2d(w * 2, 1, 1)
        self.pool, self.up = nn.MaxPool2d(2), nn.Upsample(scale_factor=2, mode="bilinear", align_corners=False)

    def enc(self, x):
        bright = x.mean(1, keepdim=True)          # shape of the spectrum, plus the plain values
        return self.spec(torch.cat([x * 3, x / (bright + .02) - 1], 1))

    def forward(self, a, b):
        a, b = self.enc(a), self.enc(b)
        x1 = self.e1(torch.cat([a, b, b - a], 1))
        x2 = self.e2(self.pool(x1))
        x3 = self.e3(self.pool(x2))
        x = self.d2(torch.cat([self.up(x3), x2], 1))
        return self.out(self.d1(torch.cat([self.up(x), x1], 1)))[:, 0]


def load_model(dev="cuda"):
    k = torch.load(h.MODEL, map_location=dev, weights_only=True)
    m = HyperChange(k["bands"]).to(dev).eval()
    m.load_state_dict(k["state"])
    return m, k["threshold"]


def batch(S, sites, n, split, g, size):
    a, b, y = zip(*(hs.sample(S, sites[i % len(sites)], n, split, g) for i in range(size)))
    return torch.stack(a), torch.stack(b), torch.stack(y)


def angle(a, b):
    """The usual simple method: how much the shape of the spectrum turned."""
    return torch.acos(torch.cosine_similarity(a, b, dim=1).clamp(-1, 1))


def scores(p, y):
    tp, fp, fn = float((p & y).sum()), float((p & ~y).sum()), float((~p & y).sum())
    return tp / max(tp + fp, 1), tp / max(tp + fn, 1), 2 * tp / max(2 * tp + fp + fn, 1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--steps", type=int, default=2500)
    ap.add_argument("--batch", type=int, default=12)
    a = ap.parse_args()
    torch.manual_seed(0)
    S = hs.Scenes()
    sites = list(S.x)
    m = HyperChange(len(h.BANDS_NM)).cuda()
    opt = torch.optim.AdamW(m.parameters(), 2e-3, weight_decay=1e-3)
    sch = torch.optim.lr_scheduler.OneCycleLR(opt, 2e-3, a.steps)
    g, t0 = torch.Generator().manual_seed(1), time.time()
    for i in range(a.steps):
        x, z, y = batch(S, sites, 128, "train", g, a.batch)
        with torch.autocast("cuda", dtype=torch.bfloat16):
            o = m(x, z)
        o, t = o.float(), y.float()
        p = o.sigmoid()
        loss = nn.functional.binary_cross_entropy_with_logits(o, t) + 1 - (2 * (p * t).sum() + 1) / (p.sum() + t.sum() + 1)
        opt.zero_grad(); loss.backward()
        nn.utils.clip_grad_norm_(m.parameters(), 1.0)
        opt.step(); sch.step()
        if i % 250 == 0 or i == a.steps - 1:
            print(f"step {i} loss {loss.item():.3f} {time.time() - t0:.0f}s", flush=True)
    m.eval()

    def run(split, seed, count, only):
        g = torch.Generator().manual_seed(seed)
        P, A, Y = [], [], []
        for _ in range(count):
            x, z, y = batch(S, only, 128, split, g, 12)
            with torch.no_grad(), torch.autocast("cuda", dtype=torch.bfloat16):
                P.append(m(x, z).float().sigmoid())
            A.append(angle(x, z)); Y.append(y)
        return torch.cat(P), torch.cat(A), torch.cat(Y)

    P, A, Y = run("train", 77, 8, sites)           # cut-offs are chosen on training ground, never on the test
    thr = max(np.arange(.2, .85, .05), key=lambda q: scores(P > q, Y)[2])
    ang = max(np.arange(.02, .5, .01), key=lambda q: scores(A > q, Y)[2])
    h.c.MODELS.mkdir(exist_ok=True)
    torch.save(dict(state=m.state_dict(), bands=len(h.BANDS_NM), bands_nm=h.BANDS_NM.tolist(), threshold=float(thr),
                    sites=sites, simulated_after=True), h.MODEL)
    note = "SIMULATED new digging on ground kept out of training; 128 px patches"
    rows = []
    for s in sites:
        P, A, Y = run("test", 5, 8, [s])
        for name, q in (("AI", P > thr), ("spectral_angle", A > ang)):
            pr, rc, f1 = scores(q, Y)
            clean = Y.flatten(1).sum(1) == 0
            false = float((q[clean].flatten(1).sum(1) > 60).float().mean()) if clean.any() else float("nan")
            rows += [[f"HYPER_{name}", s, k, round(v, 3), len(Y), note] for k, v in
                     (("precision", pr), ("recall", rc), ("F1", f1), ("false_alarm_share_of_patches_with_no_digging", false))]
    f = h.c.APP_DATA / "metrics" / "hyper_change.csv"
    f.parent.mkdir(parents=True, exist_ok=True)
    with open(f, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh); w.writerow(["model", "aoi", "metric", "value", "n", "notes"]); w.writerows(rows)
    print("cut-offs", thr, ang); print(f.read_text())
