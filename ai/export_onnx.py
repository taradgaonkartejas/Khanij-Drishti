"""models/khanij_land.pt -> TorchScript (.ts.pt, runs without this repo) and ONNX (used by the API worker)."""
import numpy as np
import onnxruntime as ort
import torch

import common as c
import land_model as lm

if __name__ == "__main__":
    m = lm.load(c.MODELS / "khanij_land.pt")
    m.probabilities = True
    x = torch.rand(1, 7, 512, 512) * .4
    torch.jit.trace(m, x).save(str(c.MODELS / "khanij_land.ts.pt"))
    torch.onnx.export(m, x, str(c.MODELS / "khanij_land.onnx"), input_names=["reflectance"],
                      output_names=["probabilities"], opset_version=17, dynamo=False,
                      dynamic_axes={"reflectance": {0: "batch"}, "probabilities": {0: "batch"}})
    s = ort.InferenceSession(str(c.MODELS / "khanij_land.onnx"), providers=["CPUExecutionProvider"])
    site = c.TRAIN_SITES[0]
    r = c.load_scene(c.scenes(site)[-1][1])[0][None, :, 300:812, 300:812]
    with torch.no_grad():
        a = m(torch.from_numpy(r)).numpy()
        t = torch.jit.load(str(c.MODELS / "khanij_land.ts.pt"))(torch.from_numpy(r)).numpy()
    b = s.run(None, {"reflectance": r})[0]
    print("max difference  onnx", np.abs(a - b).max(), " torchscript", np.abs(a - t).max())
    assert np.abs(a - b).max() < 1e-3 and np.abs(a - t).max() < 1e-3
