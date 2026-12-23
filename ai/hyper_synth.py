"""SIMULATED "after" scenes: new digging and harmless changes painted into a real hyperspectral scene.

New digging is a copy of REAL mine ground (all bands) from another place, in a random irregular shape, with bench
shading. Harmless changes are made the same way from fields, scrub, roofs or water, so the AI cannot learn "a pasted
patch" and has to look at the material. The whole scene also gets other light, noise and a small shift.
Areas are (row, col) in the scene's own pixels. Train and test never share ground: see DEMO, HOLD, MINE_*.
"""
from __future__ import annotations

import math

import torch
import torch.nn.functional as F

import hyper as h

N = 448      # demo window, pixels
DEMO = {"MH_Chandrapur_coal": (350, 64), "JH_Jharia_coal": (330, 230), "RJ_Zawar_zinc": (1290, 130)}
HOLD = {"MH_Chandrapur_coal": (2900, 4041), "JH_Jharia_coal": (2060, 2992), "RJ_Zawar_zinc": (1800, 2375)}   # rows for scoring only
# Real mine ground used as paint: (site, r0, r1, c0, c1). Coal pits are from Jharia; Zawar is pale opened rock.
MINE_TRAIN = {"coal": [("JH_Jharia_coal", 100, 290, 195, 300), ("JH_Jharia_coal", 860, 950, 395, 460),
                       ("JH_Jharia_coal", 1630, 1790, 75, 170), ("JH_Jharia_coal", 1890, 2020, 80, 170)],
              "rock": [("RJ_Zawar_zinc", 140, 220, 350, 410), ("RJ_Zawar_zinc", 40, 120, 312, 360)]}
MINE_TEST = {"coal": [("JH_Jharia_coal", 1170, 1330, 360, 500)], "rock": [("RJ_Zawar_zinc", 1920, 2050, 160, 215)]}
KIND = {"RJ_Zawar_zinc": "rock"}      # every other site: coal
# Ground that is already mine or coal yard: never used for a harmless change.
MINED = {"JH_Jharia_coal": [(0, 2060, 0, 801)], "MH_Chandrapur_coal": [(3560, 4041, 0, 780)],
         "RJ_Zawar_zinc": [(0, 380, 280, 500), (1180, 1380, 0, 200), (1880, 2100, 120, 260)]}


class Scenes:
    def __init__(self, device="cuda"):
        self.dev, self.x, self.ok, self.info = device, {}, {}, {}
        for site, p in h.scenes().items():
            x, v, grid, meta = h.load(site, p)
            self.x[site] = torch.from_numpy(x[:].copy())        # int16 on the CPU, patches go to the GPU
            self.ok[site] = torch.from_numpy(v & (x[h.band(1650)] > 0) & (x[h.band(2200)] > 0))
            self.info[site] = (grid, meta, p)

    def cut(self, site, r, c, n, m=None):
        m = m or n
        return self.x[site][:, r:r + n, c:c + m].to(self.dev).float().clamp(min=0) / h.SCALE

    def allowed(self, site, r, c, n, split):
        H, W = self.ok[site].shape
        if r < 0 or c < 0 or r + n > H or c + n > W or self.ok[site][r:r + n, c:c + n].float().mean() < .97:
            return False
        a, b = HOLD.get(site, (H, H))
        in_hold, touches = r >= a and r + n <= b, r + n > a and r < b
        if split != "train":
            return in_hold
        dr, dc = DEMO.get(site, (10 ** 9, 0))
        demo = r + n > dr - 20 and r < dr + N + 20 and c + n > dc - 20 and c < dc + N + 20
        return not touches and not demo

    def pick(self, site, n, split, g, clean=False):
        H, W = self.ok[site].shape
        for _ in range(3000):
            r, c = int(torch.randint(0, H - n, (1,), generator=g)), int(torch.randint(0, W - n, (1,), generator=g))
            if self.allowed(site, r, c, n, split) and not (clean and any(
                    r + n > a and r < b and c + n > p and c < q for a, b, p, q in MINED.get(site, []))):
                return r, c
        raise RuntimeError(f"no room for a {n}px patch in {site} ({split})")


def u(g, a, b):
    return a + (b - a) * float(torch.rand(1, generator=g))


def blob(n, cy, cx, radius, g, dev, square=False):
    """Soft irregular outline (0..1) and the depth inside it in pixels."""
    y, x = torch.meshgrid(torch.arange(n, device=dev), torch.arange(n, device=dev), indexing="ij")
    ang, asp = u(g, 0, math.pi), u(g, .6, 1)
    dy, dx = y - cy, x - cx
    p, q = (dx * math.cos(ang) + dy * math.sin(ang)), (-dx * math.sin(ang) + dy * math.cos(ang)) / asp
    if square:
        d = radius * .85 - torch.maximum(p.abs(), q.abs())
    else:
        th = torch.atan2(q, p)
        edge = 1 + sum(u(g, .02, .16) / k ** .5 * torch.sin(k * th + u(g, 0, 6.28)) for k in (2, 3, 5, 8))
        d = radius * edge - torch.hypot(p, q)
    return torch.sigmoid(d * 1.6), d


def paint(x, src, soft, depth, g, benches):
    """Cover x with the ground in src (rotated, scaled, mirrored) inside the outline."""
    n, (sh, sw) = x.shape[-1], src.shape[-2:]
    a, s = u(g, 0, 6.28), u(g, .8, 1.25)
    ca, sa = math.cos(a) * s * n, math.sin(a) * s * n
    th = torch.tensor([[ca / sw, -sa / sw, u(g, -.5, .5)], [sa / sh, ca / sh, u(g, -.5, .5)]], device=x.device)
    t = F.grid_sample(src[None], F.affine_grid(th[None], (1, 1, n, n), align_corners=False),
                      padding_mode="reflection", align_corners=False)[0] * u(g, .88, 1.12)
    if benches:                                        # steps of an opencast pit: thin dark and light rims
        w, wob = u(g, 9, 16), F.interpolate(torch.randn(1, 1, 7, 7, generator=g).to(x.device), size=(n, n), mode="bicubic")[0, 0]
        step = torch.sin((depth + 3.5 * wob) / w * 2 * math.pi)
        t = t * (1 + u(g, .02, .07) * step * (depth > 3) - u(g, .05, .22) * (depth / 35).clamp(0, 1))
        dust = torch.exp(-((depth.clamp(max=0) / u(g, 3, 8)) ** 2)) * (depth <= 0)      # dust and wheel marks round the edge
        x = x * (1 - u(g, .05, .25) * dust * (.7 + .3 * wob).clamp(0, 1.3))
    return x * (1 - soft) + t * soft


def nuisance(x, g, strength=1.0):
    b = x.shape[0]
    knots = torch.tensor([[[u(g, -.09, .09) * strength for _ in range(5)]]], device=x.device)
    gain = 1 + F.interpolate(knots, size=b, mode="linear", align_corners=True)[0, 0] + u(g, -.08, .08) * strength
    th = torch.tensor([[[1, 0, u(g, -1.4, 1.4) * strength / x.shape[2]], [0, 1, u(g, -1.4, 1.4) * strength / x.shape[1]]]],
                      device=x.device, dtype=torch.float32)
    x = F.grid_sample(x[None], F.affine_grid(th, (1, 1, *x.shape[1:]), align_corners=False), padding_mode="border",
                      align_corners=False)[0]
    x = x * gain[:, None, None]
    noise = torch.randn(x.shape, generator=torch.Generator(x.device).manual_seed(int(u(g, 0, 2 ** 31 - 1))), device=x.device)
    return (x + noise * (.0025 + .01 * x) * strength).clamp(0, 1.5)


def add_mine(S, x, site, g, split, cy=None, cx=None, radius=None):
    n = x.shape[-1]
    box = (MINE_TRAIN if split == "train" else MINE_TEST)[KIND.get(site, "coal")]
    s, r0, r1, c0, c1 = box[int(torch.randint(0, len(box), (1,), generator=g))]
    soft, d = blob(n, u(g, 0, n) if cy is None else cy, u(g, 0, n) if cx is None else cx, radius or u(g, 7, 42), g, x.device)
    return paint(x, S.x[s][:, r0:r1, c0:c1].to(S.dev).float().clamp(min=0) / h.SCALE, soft, d, g, True), d > 0


def add_harmless(S, x, site, g, split, cy=None, cx=None, radius=None):
    n = x.shape[-1]
    src_site = site if site != "JH_Jharia_coal" and u(g, 0, 1) < .7 else "MH_Chandrapur_coal"
    r, c = S.pick(src_site, 48, "train", g, clean=True)
    soft, d = blob(n, u(g, 0, n) if cy is None else cy, u(g, 0, n) if cx is None else cx, radius or u(g, 7, 36), g, x.device,
                   square=u(g, 0, 1) < .6)
    return paint(x, S.cut(src_site, r, c, 48), soft, d, g, False), d > 0


def sample(S, site, n, split, g):
    """before, after, truth (new digging only) for one training or scoring patch."""
    r, c = S.pick(site, n, split, g)
    before = S.cut(site, r, c, n)
    after, y = before, torch.zeros(n, n, dtype=torch.bool, device=S.dev)
    for _ in range(int(torch.randint(0, 4, (1,), generator=g))):
        after, m = add_harmless(S, after, site, g, split)
    for _ in range(int(torch.tensor([0, 1, 1, 2])[torch.randint(0, 4, (1,), generator=g)])):
        after, m = add_mine(S, after, site, g, split)
        y |= m
    return nuisance(before, g, .4), nuisance(after, g), y
