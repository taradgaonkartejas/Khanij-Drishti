"""M4: fine-tune YOLO11s on xView overhead tiles (excavator, dump truck, loader/dozer, truck, boat).

Works on 0.3-0.5 m imagery only. Sentinel-2 (10 m) and Pixxel (about 5 m) cannot show single machines.
"""
import argparse
import csv
import shutil

import common as c

if __name__ == "__main__":
    from ultralytics import YOLO
    a = argparse.ArgumentParser()
    a.add_argument("--epochs", type=int, default=30)
    a.add_argument("--batch", type=int, default=24)
    a = a.parse_args()
    data = str(c.CACHE / "xview" / "data.yaml")
    runs = c.CACHE / "yolo"
    weights = c.CACHE / "yolo11s.pt"
    m = YOLO(str(weights) if weights.is_file() else "yolo11s.pt")
    m.train(data=data, epochs=a.epochs, imgsz=640, batch=a.batch, device=0, workers=4, project=str(runs), name="m4",
            exist_ok=True, flipud=.5, degrees=90, mosaic=1.0, close_mosaic=5, patience=10, cos_lr=True, plots=False,
            verbose=True, seed=0)
    c.MODELS.mkdir(exist_ok=True)
    shutil.copy(runs / "m4" / "weights" / "best.pt", c.MODELS / "khanij_machines.pt")
    r = YOLO(str(c.MODELS / "khanij_machines.pt")).val(data=data, split="test", imgsz=640, batch=a.batch, workers=4,
                                                       project=str(runs), name="m4_test", exist_ok=True, plots=False)
    out = c.APP_DATA / "metrics" / "m4_machines.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    note = "xView test split, 0.3 m overhead tiles (not the 11 sites)"
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["model", "aoi", "metric", "value", "n", "notes"])
        w.writerow(["M4", "xView_test", "mAP50_all", round(float(r.box.map50), 3), int(r.nt_per_class.sum()), note])
        w.writerow(["M4", "xView_test", "mAP50-95_all", round(float(r.box.map), 3), int(r.nt_per_class.sum()), note])
        for i, k in enumerate(r.box.ap_class_index):
            w.writerow(["M4", "xView_test", f"AP50_{r.names[int(k)]}", round(float(r.box.ap50[i]), 3),
                        int(r.nt_per_class[int(k)]), note])
    print(out.read_text())
