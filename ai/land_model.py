"""The land segmentation network (M1 mine finder + M3 riverbed sand): U-Net on a Sentinel-2 ResNet-50."""
from __future__ import annotations

import numpy as np
import segmentation_models_pytorch as smp
import torch
from torch import nn

import common as c

MOCO_REPO, MOCO_FILE = "torchgeo/resnet50_sentinel2_all_moco", "resnet50_sentinel2_all_moco-df8b932e.pth"
# position of our 7 bands inside the 13 Sentinel-2 bands the encoder was pre-trained on
IN13 = [1, 2, 3, 7, 8, 11, 12]


class LandNet(nn.Module):
    """Input: reflectance 0..1, bands B02 B03 B04 B08 B8A B11 B12 (missing band = 0). Output: class probabilities
    when exported, logits in training."""

    def __init__(self):
        super().__init__()
        self.net = smp.Unet("resnet50", encoder_weights=None, in_channels=7, classes=len(c.CLASSES))
        self.probabilities = False

    def forward(self, x):
        y = self.net(x)
        return y.softmax(1) if self.probabilities else y


def pretrained() -> LandNet:
    local = c.CACHE / "resnet50_moco.pth"
    if not local.is_file():
        from huggingface_hub import hf_hub_download
        local = hf_hub_download(MOCO_REPO, MOCO_FILE)
    m = LandNet()
    sd = torch.load(local, map_location="cpu", weights_only=True)
    sd["conv1.weight"] = sd["conv1.weight"][:, IN13] * (13 / 7)
    sd = {k: v for k, v in sd.items() if not k.startswith("fc.")}
    r = nn.Module.load_state_dict(m.net.encoder, sd, strict=False)
    if r.missing_keys:
        raise RuntimeError(f"encoder weights missing: {r.missing_keys[:5]}")
    return m


def load(path, device="cpu") -> LandNet:
    ck = torch.load(path, map_location=device, weights_only=True)
    m = LandNet().to(device)
    m.load_state_dict(ck["state_dict"])
    return m.eval()


@torch.no_grad()
def predict(m: nn.Module, x: np.ndarray, device="cuda", drop_swir=False) -> np.ndarray:
    """Class probabilities (4, H, W) for one scene of any size."""
    t = torch.from_numpy(np.ascontiguousarray(x)).float()[None].to(device)
    if drop_swir:
        t[:, list(c.SWIR)] = 0
    h, w = t.shape[-2:]
    t = nn.functional.pad(t, (0, -w % 32, 0, -h % 32), mode="reflect")
    with torch.autocast(device_type=device.split(":")[0], enabled=device.startswith("cuda")):
        y = m(t)
    return y.float().softmax(1)[0, :, :h, :w].cpu().numpy()
