import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from api.app import land_ai
from api.app.change import ChangeInputError, detect_change, validate_change_result
from api.tests.test_change import SIZE, scene


def fake_model(tile):
    """Calls bright red pixels a mine, so the test does not need the trained file."""
    mine = (tile[:, 2] > 0.2).astype("float32")
    out = np.zeros((tile.shape[0], 4, *tile.shape[2:]), "float32")
    out[:, 1], out[:, 0] = mine, 1 - mine
    return out


class TilingTests(unittest.TestCase):
    def test_tiles_blend_back_to_the_same_image(self):
        x = np.random.default_rng(0).random((7, 700, 1300), "float32")
        out = land_ai.probabilities(x, lambda t: t[:, :4])
        self.assertEqual(out.shape, (4, 700, 1300))
        np.testing.assert_allclose(out, x[:4], atol=1e-5)

    def test_small_scene_is_padded(self):
        x = np.random.default_rng(0).random((7, 90, 130), "float32")
        np.testing.assert_allclose(land_ai.probabilities(x, lambda t: t[:, :4]), x[:4], atol=1e-5)

    def test_existing_mine_is_not_new(self):
        x = np.full((7, 64, 64), 0.3, "float32")
        mask, gain, _ = land_ai.new_mine_mask(x, x, fake_model)
        self.assertFalse(mask.any())
        self.assertEqual(float(gain.max()), 0.0)


class AiDetectorTests(unittest.TestCase):
    def test_ai_result_follows_the_contract(self):
        blank = np.zeros((SIZE, SIZE), bool)
        mask = blank.copy()
        mask[20:50, 30:60] = True
        gain = np.where(mask, 0.8, 0.0)
        with patch.object(land_ai, "new_mine_mask", return_value=(mask, gain, gain)), \
             patch.object(land_ai, "model_sha256", return_value="d" * 64), \
             patch.object(land_ai, "device", return_value="cpu"):
            result = detect_change(scene(), scene(bare_box=(20, 50, 30, 60)), {"method": "ai"}, "CG_Korba_Gevra_coal")
            unchanged_ground = detect_change(scene(), scene(), {"method": "ai"}, "CG_Korba_Gevra_coal")
        self.assertEqual(unchanged_ground["summary"]["candidate_count"], 0)     # the model alone is not enough
        validate_change_result(result)
        self.assertEqual(result["method"]["name"], "khanij_land_unet")
        self.assertEqual(result["method"]["model_sha256"], "d" * 64)
        self.assertEqual(result["method"]["parameters"]["reflectance_offset"], -1000.0)
        self.assertEqual(result["summary"]["candidate_count"], 1)
        p = result["candidates"]["features"][0]["properties"]
        self.assertEqual((p["pixel_count"], p["change_score"], p["confidence"]), (900, 0.8, None))

    def test_unknown_detector_is_rejected(self):
        with self.assertRaises(ChangeInputError):
            detect_change(scene(), scene(), {"method": "magic"})

    def test_missing_model_is_reported(self):
        land_ai._session.cache_clear()
        with patch.object(land_ai, "MODEL_PATH", Path("does-not-exist.onnx")), \
             self.assertRaises(land_ai.LandModelUnavailable):
            land_ai.probabilities(np.zeros((7, 8, 8), "float32"))


if __name__ == "__main__":
    unittest.main()
