"""Turn the xView overhead tiles (0.3 m, 512 px) into a 5-class YOLO dataset for M4.

Keeps every tile with mining machinery or a boat, plus some truck-only and empty tiles as negatives.
"""
import io
import random
from concurrent.futures import ThreadPoolExecutor

import pyarrow.parquet as pq

import common as c

NAMES = ["excavator", "dump_truck", "loader_dozer", "truck", "boat"]
MAP = {43: 0, 39: 1, 40: 1, 41: 2, 42: 2, 45: 2, **{k: 3 for k in range(9, 16)}, **{k: 4 for k in range(23, 30)}}
SRC = c.DATA / "08_object_detection_datasets" / "Overhead_vehicles" / "xView" / "data"
OUT = c.CACHE / "xview"


def convert(path, split, seed=0):
    rng = random.Random(seed)
    (OUT / "images" / split).mkdir(parents=True, exist_ok=True)
    (OUT / "labels" / split).mkdir(parents=True, exist_ok=True)
    counts, ids, kept = [0] * 5, set(), 0
    for bi, batch in enumerate(pq.ParquetFile(path).iter_batches(256)):
        for ri, r in enumerate(batch.to_pylist()):
            lines, cls = [], set()
            for (x, y, w, h), k in zip(r["objects"]["bbox"], r["objects"]["category"]):
                if k in MAP and w >= 4 and h >= 4:
                    k = MAP[k]
                    cls.add(k)
                    lines.append((k, (x + w / 2) / r["width"], (y + h / 2) / r["height"], w / r["width"], h / r["height"]))
            ids.add(r["image_id"])
            keep = cls & {0, 1, 2, 4} or (cls and rng.random() < 0.10) or (not cls and rng.random() < 0.05)
            if not keep:
                continue
            stem = f"{path.stem[:16]}_{bi}_{ri}"
            data = r["image"]["bytes"]
            ext = "png" if data[:4] == b"\x89PNG" else "jpg"
            (OUT / "images" / split / f"{stem}.{ext}").write_bytes(data)
            (OUT / "labels" / split / f"{stem}.txt").write_text(
                "\n".join(f"{k} {a:.6f} {b:.6f} {w:.6f} {h:.6f}" for k, a, b, w, h in lines))
            for l in lines:
                counts[l[0]] += 1
            kept += 1
    return split, path.name, kept, dict(zip(NAMES, counts)), ids


if __name__ == "__main__":
    jobs = [(p, {"train": "train", "validation": "val", "test": "test"}[p.name.split("-")[0]])
            for p in sorted(SRC.glob("*.parquet"))]
    ids = {}
    with ThreadPoolExecutor(4) as ex:
        for split, name, kept, counts, i in ex.map(lambda j: convert(*j), jobs):
            print(split, name, "tiles kept", kept, counts, flush=True)
            ids.setdefault(split, set()).update(i)
    print("image_id overlap train/val:", len(ids["train"] & ids["val"]), "train/test:", len(ids["train"] & ids["test"]),
          "ids:", {k: len(v) for k, v in ids.items()})
    (OUT / "data.yaml").write_text(
        f"path: {OUT.as_posix()}\ntrain: images/train\nval: images/val\ntest: images/test\nnames: {NAMES}\n")
