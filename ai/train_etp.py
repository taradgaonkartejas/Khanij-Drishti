"""M6: odd e-Transit Passes. A small autoencoder learns trips that break no rule; badly reconstructed trips are odd.

The e-TP records are SIMULATED, so the scores show that the method works, not real-world accuracy. The rule
flags in the file are never model inputs. They pick the clean trips to learn from and check the ranking on
permits that were left out of training.
"""
import json

import numpy as np
import pandas as pd
import torch
from sklearn.metrics import average_precision_score, roc_auc_score
from torch import nn

import common as c

DEV = "cuda" if torch.cuda.is_available() else "cpu"
FEATURES = ["hour_sin", "hour_cos", "log_gap_vehicle_min", "log_trips_vehicle_day", "qty_brass", "permit_used",
            "log_trips_permit_hour", "gps_missing"]


class TripAutoencoder(nn.Module):
    def __init__(self, n=len(FEATURES)):
        super().__init__()
        self.f = nn.Sequential(nn.Linear(n, 32), nn.SiLU(), nn.Linear(32, 3), nn.SiLU(), nn.Linear(3, 32), nn.SiLU(),
                               nn.Linear(32, n))

    def forward(self, x):
        return self.f(x)


def features(d: pd.DataFrame) -> pd.DataFrame:
    import geopandas as gpd
    permits = gpd.read_file(c.DATA / "11_synthetic_records" / "permits_leases_mahakhanij_style.geojson")
    limit = pd.to_numeric(permits.set_index("permit_id")["permitted_qty_brass"], errors="coerce")
    ts = pd.to_datetime(d.issue_ts)
    h = ts.dt.hour + ts.dt.minute / 60
    f = pd.DataFrame(index=d.index)
    f["hour_sin"], f["hour_cos"] = np.sin(h * np.pi / 12), np.cos(h * np.pi / 12)
    order = ts.sort_values().index
    gap = ts.loc[order].groupby(d.vehicle_reg.loc[order]).diff().dt.total_seconds() / 60
    f["log_gap_vehicle_min"] = np.log1p(gap.reindex(d.index).fillna(60 * 24 * 30).clip(0, 60 * 24 * 30))
    f["log_trips_vehicle_day"] = np.log1p(d.groupby([d.vehicle_reg, ts.dt.date]).etp_no.transform("count"))
    f["qty_brass"] = d.qty_brass.astype(float)
    f["permit_used"] = (d.cumulative_brass / d.permit_id.map(limit)).fillna(0).clip(0, 3)
    f["log_trips_permit_hour"] = np.log1p(d.groupby([d.permit_id, ts.dt.floor("h")]).etp_no.transform("count"))
    f["gps_missing"] = (~d.gps_trace_available.astype(bool)).astype(float)
    return f[FEATURES]


if __name__ == "__main__":
    torch.manual_seed(0)
    d = pd.read_csv(c.DATA / "11_synthetic_records" / "etp_transit_passes.csv")
    x = features(d).to_numpy("float32")
    permits = d.permit_id.unique()
    test_permits = set(np.random.default_rng(0).permutation(permits)[: max(1, len(permits) // 4)])
    test = d.permit_id.isin(test_permits).to_numpy()
    flag = d[["flag_night", "flag_over_permit", "flag_rapid_repeat"]].astype(bool)
    clean = ~test & ~flag.any(axis=1).to_numpy()
    mu, sd = x[clean].mean(0), x[clean].std(0).clip(min=0.05)
    z = torch.from_numpy((x - mu) / sd).to(DEV)
    print("training on", DEV)
    m = TripAutoencoder().to(DEV)
    opt = torch.optim.AdamW(m.parameters(), 3e-3)
    tr = z[torch.from_numpy(clean).to(DEV)]
    for _ in range(40):
        for b in torch.randperm(len(tr), device=DEV).split(512):
            loss = nn.functional.huber_loss(m(tr[b]), tr[b])
            opt.zero_grad()
            loss.backward()
            opt.step()
    m.eval()
    with torch.no_grad():
        err = ((m(z) - z) ** 2).mean(1).cpu().numpy()
    thr = float(np.quantile(err[clean], 0.99))
    rows = []
    for name, y in [("any_rule_flag", flag.any(axis=1)), *((k, flag[k]) for k in flag)]:
        y = y.to_numpy()[test]
        if 0 < y.sum() < len(y):
            note = "held-out permits; SIMULATED e-TPs; flags are not model inputs"
            rows += [["M6", "all", f"ROC_AUC_vs_{name}", round(roc_auc_score(y, err[test]), 3), int(test.sum()), note],
                     ["M6", "all", f"avg_precision_vs_{name}", round(average_precision_score(y, err[test]), 3),
                      int(test.sum()), note + f"; base rate {y.mean():.3f}"]]
    pd.DataFrame(rows, columns=["model", "aoi", "metric", "value", "n", "notes"]).to_csv(
        c.APP_DATA / "metrics" / "m6_etp_anomaly.csv", index=False)
    c.MODELS.mkdir(exist_ok=True)
    torch.save({"state_dict": {k: v.cpu() for k, v in m.state_dict().items()}, "mean": torch.from_numpy(mu), "std": torch.from_numpy(sd),
                "threshold": thr, "meta": json.dumps({"name": "khanij_etp", "version": 1, "features": FEATURES})},
               c.MODELS / "khanij_etp.pt")
    out = c.APP_DATA / "etp_anomalies"
    out.mkdir(exist_ok=True)
    d.assign(anomaly_score=np.round(err, 4), anomaly=err > thr, simulated=True).query("anomaly")[
        ["etp_no", "permit_id", "vehicle_reg", "issue_ts", "qty_brass", "anomaly_score", "simulated"]].sort_values(
        "anomaly_score", ascending=False).to_csv(out / "etp_anomalies.csv", index=False)
    for r in rows:
        print(*r[2:5])
    print("flagged", int((err > thr).sum()), "of", len(d))
