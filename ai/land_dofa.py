"""Challenger land model: DOFA ViT-B (CC-BY-4.0) with a light decoder, scored on the same folds as train_land.py.

DOFA builds its first layer from each band's wavelength and was partly pre-trained on hyperspectral images, so
it can take any band set. Missing bands are left out instead of being set to 0.

    python ai/land_dofa.py --fold 0      # writes data/ai_cache/folds/dofa_fold0.json

Architecture follows torchgeo's DOFA (MIT) / github.com/zhu-xlab/DOFA; weights: huggingface.co/torchgeo/dofa.
"""
import argparse
import json
import time
from functools import partial

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

import common as c
import train_land as tl

DEV, CROP, UP = "cuda", 224, 2                # 224 px crops shown at 2x, so one ViT patch covers 80 m
WAVES = [w / 1000 for w in c.CENTRES_NM]      # micrometres
MEAN = torch.tensor([.06, .08, .10, .22, .24, .25, .18]).view(1, 7, 1, 1)
STD = torch.tensor([.04, .05, .07, .08, .08, .10, .10]).view(1, 7, 1, 1)


class Generator(nn.Module):
    def __init__(self, d=128, k=16, e=768):
        super().__init__()
        layer = nn.TransformerEncoderLayer(d, 4, activation="gelu", dropout=0.)
        self.transformer_encoder = nn.TransformerEncoder(layer, 1, enable_nested_tensor=False)
        self.fc_weight, self.fc_bias = nn.Linear(d, k * k * e), nn.Linear(d, e)
        self.weight_tokens, self.bias_token = nn.Parameter(torch.zeros(128, d)), nn.Parameter(torch.zeros(1, d))

    def forward(self, w):
        t = self.transformer_encoder(torch.cat([self.weight_tokens, w, self.bias_token])[:, None])[:, 0]
        return self.fc_weight(t[128:-1] + w), self.fc_bias(t[-1])


class Residual(nn.Module):
    def __init__(self, d=128):
        super().__init__()
        self.w1, self.w2 = nn.Linear(d, d), nn.Linear(d, d)

    def forward(self, x):
        return x + F.relu(self.w2(F.relu(self.w1(x))))


class Embed(nn.Module):
    def __init__(self):
        super().__init__()
        self.weight_generator, self.fclayer = Generator(), Residual()

    def forward(self, x, waves):
        om = 1. / 10000 ** (torch.arange(64, device=x.device).float() / 64)
        p = (waves * 1000)[:, None] * om
        w, b = self.weight_generator(self.fclayer(torch.cat([p.sin(), p.cos()], 1)))
        w = w.view(len(waves), 16, 16, 768).permute(3, 0, 1, 2) * .01
        return F.conv2d(x, w, b * .01, stride=16)


class DofaLand(nn.Module):
    def __init__(self):
        super().__init__()
        from timm.models.vision_transformer import Block
        self.patch_embed = Embed()
        self.cls_token = nn.Parameter(torch.zeros(1, 1, 768))
        self.pos_embed = nn.Parameter(torch.zeros(1, 197, 768), requires_grad=False)
        self.blocks = nn.ModuleList(Block(768, 12, 4., qkv_bias=True, norm_layer=partial(nn.LayerNorm, eps=1e-6))
                                    for _ in range(12))
        conv = lambda i, o: nn.Sequential(nn.Conv2d(i, o, 3, padding=1, bias=False), nn.BatchNorm2d(o), nn.GELU())
        self.lateral = nn.ModuleList(nn.Conv2d(768, 128, 1) for _ in range(4))
        self.fuse = conv(512, 256)
        self.up1, self.up2, self.up3 = conv(256 + 64, 128), conv(128 + 48, 96), conv(96 + 32, 64)
        self.s1 = nn.Sequential(conv(7, 32), conv(32, 32))      # full-resolution detail the ViT loses
        self.s2 = nn.Sequential(nn.MaxPool2d(2), conv(32, 48))
        self.s4 = nn.Sequential(nn.MaxPool2d(2), conv(48, 64))
        self.out = nn.Conv2d(64, 4, 1)
        self.register_buffer("mean", MEAN)
        self.register_buffer("std", STD)

    def forward(self, x, keep=range(7)):
        keep = list(keep)
        z = (x - self.mean) / self.std
        full = torch.zeros_like(z)
        full[:, keep] = z[:, keep]
        a = self.s1(full)
        b = self.s2(a)
        d = self.s4(b)
        t = F.interpolate(z[:, keep], scale_factor=UP, mode="bilinear", align_corners=False)
        t = self.patch_embed(t, torch.tensor(WAVES, device=x.device)[keep])
        h, w = t.shape[-2:]
        pos = self.pos_embed[:, 1:].reshape(1, 14, 14, 768).permute(0, 3, 1, 2)
        t = (t + F.interpolate(pos, size=(h, w), mode="bicubic", align_corners=False)).flatten(2).transpose(1, 2)
        t = torch.cat([(self.cls_token + self.pos_embed[:, :1]).expand(len(t), -1, -1), t], 1)
        f = []
        for i, blk in enumerate(self.blocks):
            t = blk(t)
            if i in (2, 5, 8, 11):
                f.append(self.lateral[len(f)](t[:, 1:].transpose(1, 2).reshape(-1, 768, h, w)))
        up = lambda v, r: F.interpolate(v, size=r.shape[-2:], mode="bilinear", align_corners=False)
        y = self.fuse(torch.cat(f, 1))
        for lay, skip in ((self.up1, d), (self.up2, b), (self.up3, a)):
            y = lay(torch.cat([up(y, skip), skip], 1))
        return self.out(y)


def pretrained():
    m = DofaLand()
    sd = torch.load(c.CACHE / "dofa_base.pth", map_location="cpu", weights_only=True)
    r = m.load_state_dict(sd, strict=False)
    lost = [k for k in r.missing_keys if k.startswith(("patch_embed", "blocks", "cls", "pos"))]
    if lost:
        raise RuntimeError(f"encoder weights missing: {lost[:5]}")
    print("unused weights:", r.unexpected_keys)
    return m


@torch.no_grad()
def predict(m, x, drop_swir=False):
    """(7, H, W) reflectance -> (4, H, W) probabilities from overlapping tiles."""
    keep = [i for i in range(7) if not (drop_swir and i in c.SWIR)]
    t = torch.from_numpy(np.ascontiguousarray(x)).float().to(DEV)
    _, h, w = t.shape
    at = lambda n: sorted({*range(0, n - CROP, CROP - 64), n - CROP})
    ramp = (torch.minimum(torch.arange(CROP) + 1, CROP - torch.arange(CROP)).clamp(max=48) / 48).to(DEV)
    win = ramp[:, None] * ramp
    tot, norm = torch.zeros(4, h, w, device=DEV), torch.zeros(h, w, device=DEV)
    pos = [(r, q) for r in at(h) for q in at(w)]
    for i in range(0, len(pos), 16):
        with torch.autocast("cuda"):
            y = m(torch.stack([t[:, r:r + CROP, q:q + CROP] for r, q in pos[i:i + 16]]), keep)
        for (r, q), p in zip(pos[i:i + 16], y.float().softmax(1)):
            tot[:, r:r + CROP, q:q + CROP] += p * win
            norm[r:r + CROP, q:q + CROP] += win
    return (tot / norm).cpu().numpy()


def train(sites, steps, seed):
    torch.manual_seed(seed)
    tl.CROP = CROP
    s = tl.Sampler(tl.load_sites(sites), np.random.default_rng(seed), drop_swir=False)
    m = pretrained().to(DEV)
    enc = [p for n, p in m.named_parameters() if n.startswith(("patch_embed", "blocks", "cls")) and p.requires_grad]
    ids = {id(p) for p in enc}
    opt = torch.optim.AdamW([{"params": enc}, {"params": [p for p in m.parameters() if id(p) not in ids and p.requires_grad]}],
                            weight_decay=.05)
    sch = torch.optim.lr_scheduler.OneCycleLR(opt, [4e-5, 6e-4], total_steps=steps, pct_start=.1)
    ce = nn.CrossEntropyLoss(weight=torch.tensor([1., 2., 1., 3.], device=DEV), ignore_index=c.IGNORE, label_smoothing=.05)
    scaler, t0 = torch.amp.GradScaler(), time.time()
    m.train()
    for i in range(1, steps + 1):
        x, y = s.batch()
        keep = [b for b in range(7) if i % 2 or b not in c.SWIR]
        with torch.autocast("cuda"):
            o = m(x, keep)
            loss = ce(o, y) + tl.dice(o.float(), y)
        opt.zero_grad(set_to_none=True)
        scaler.scale(loss).backward()
        scaler.unscale_(opt)
        nn.utils.clip_grad_norm_(m.parameters(), 1.)
        scaler.step(opt)
        scaler.update()
        sch.step()
        if i % 100 == 0:
            print(f"step {i}/{steps} loss {loss.item():.3f} {time.time() - t0:.0f}s", flush=True)
    return m.eval()


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--fold", type=int, nargs="+", default=[0, 1, 2, 3])
    a.add_argument("--steps", type=int, default=1500)
    a = a.parse_args()
    for k in a.fold:
        held = tl.FOLDS[k]
        m = train([s for s in c.TRAIN_SITES if s not in held], a.steps, k)
        res = {}
        for s in held:
            z = np.load(c.CACHE / "land" / f"{s}.npz")
            zx, zy, res[s] = z["x"], z["y"], {}
            for mode in ("full", "vnir"):
                cm = np.zeros((4, 4), "int64")
                for x, y in zip(zx, zy):
                    p, v = predict(m, x.astype("float32") / 1e4, mode == "vnir").argmax(0), y != c.IGNORE
                    cm += np.bincount(y[v].astype(int) * 4 + p[v], minlength=16).reshape(4, 4)
                res[s][mode] = cm.tolist()
                print(k, s, mode, {c.CLASSES[j]: round(float(tl.scores(cm, j)["F1"]), 3) for j in (1, 3) if cm[j].sum()}, flush=True)
        (c.CACHE / "folds" / f"dofa_fold{k}.json").write_text(json.dumps(res))
        torch.save(m.state_dict(), c.CACHE / "folds" / f"dofa_fold{k}.pt")
