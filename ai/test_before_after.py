"""Quick checks of the simulated before/after scenes (CPU, no data pack needed)."""
import numpy as np
import torch

import hyper as h
import hyper_synth as hs
import sand_scene as s


def test_bands_leave_out_the_water_vapour_gaps():
    assert not ((h.BANDS_NM > 1340) & (h.BANDS_NM < 1460)).any()
    assert abs(h.BANDS_NM[h.band(650)] - 650) < 13


def test_paint_changes_only_the_marked_ground_and_its_rim():
    g = torch.Generator().manual_seed(0)
    x, src = torch.full((68, 96, 96), .2), torch.full((68, 40, 40), .05)
    soft, depth = hs.blob(96, 48, 48, 20, g, "cpu")
    y = hs.paint(x, src, soft, depth, g, True)
    assert y[:, 48, 48].mean() < .1
    assert torch.allclose(y[:, 0, 0], x[:, 0, 0], atol=1e-3)
    assert 600 < int((depth > 0).sum()) < 2200


def test_training_ground_never_touches_test_or_app_ground():
    S = object.__new__(hs.Scenes)
    S.ok = {"JH_Jharia_coal": torch.ones(2992, 801, dtype=torch.bool)}
    r, c = hs.DEMO["JH_Jharia_coal"]
    assert not S.allowed("JH_Jharia_coal", r + 50, c + 50, 128, "train")
    assert not S.allowed("JH_Jharia_coal", 2100, 100, 128, "train")
    assert S.allowed("JH_Jharia_coal", 2100, 100, 128, "test")
    for k in hs.MINE_TRAIN:
        for a in hs.MINE_TRAIN[k]:
            for b in hs.MINE_TEST[k]:
                assert a[2] <= b[1] or b[2] <= a[1] or a[4] <= b[3] or b[4] <= a[3]


def test_digging_stays_on_sand():
    rng = np.random.default_rng(0)
    sand = np.zeros((400, 400), "f4"); sand[:, 150:] = 1
    im = np.full((400, 400, 3), .6, "f4")
    out, dug, dry, spots, _ = s.dig(im, 1 - sand, sand, rng, 2)
    assert spots and dug.any() and not dug[:, :140].any()
    assert out[dug].mean() < .6 and (dry <= sand).all()


def test_liss4_paint_for_scoring_is_not_used_in_training():
    import train_liss4_change as t
    for a in t.MINE["train"]:
        for b in t.MINE["test"]:
            assert a[0] != b[0] or a[3] <= b[1] or b[3] <= a[1] or a[4] <= b[2] or b[4] <= a[2]


def test_liss4_change_network_takes_three_bands():
    from train_hyper_change import HyperChange
    assert HyperChange(3)(torch.zeros(1, 3, 64, 64), torch.zeros(1, 3, 64, 64)).shape == (1, 64, 64)
