"""SIMULATED dispatch records for the 9 demo leases (DATA_CONTRACT.md section 11, plan Phase 6 item 2).

Writes one e-TP and one weighbridge ticket per truck trip, then adds them up into the monthly CSVs the app reads.
Monthly e-TP tonnes match the app's existing mock e-TP records, so the demo story stays the same. Planted cases:

  under_declared  MH-GAD-ML-201  MCDR returns leave out 38 % of dispatch in 2025
  transit_fraud   MH-NGP-ML-301  from April 2025 most trucks weigh far more than their pass; many run at night
  over_quota      MH-CHD-ML-102, MH-NGP-ML-303  2025 extraction about 35 % above quota
  outside / expired leases: a quarter of the removal, or all of it after expiry, has no pass

    python ai/make_dispatch.py     # 14_app_data/l2/*.csv, l2/tickets/*.parquet, metrics/l2_planted_cases.csv
"""
import calendar
import tempfile

import numpy as np
import pandas as pd

import common as c
from app.connectors import MONTHS, MockStateSystems
from app.leases import lease_features
from app.minerals import MINERALS
from app.reconcile import reconcile

OUT = c.APP_DATA / "l2"
RAPID_MIN = 40          # same rule as the data pack: the same truck again in under 40 minutes
DAY = (6, 18)
SEEN = "SIMULATED"
# flags app.reconcile must raise for Jan 2024 - Dec 2025 (boundary change comes from the satellite, not from here)
EXPECT = {"under_declared": {"under_declaration"}, "transit_fraud": {"transit_mismatch", "etp_night_passes"},
          "over_quota": {"over_quota"}, "outside_boundary": {"unaccounted_removal"},
          "expired": {"activity_after_expiry", "lease_validity"}, "compliant": set()}


def trips(lid, scenario, month, tonnes, n, rng):
    """One row per pass. Each truck makes up to 6 day trips, 2 hours apart."""
    y, m = map(int, month.split("-"))
    days = calendar.monthrange(y, m)[1]
    fleet = int(np.ceil(n / (days * 4)))
    slot = rng.choice(days * fleet * 6, n, replace=False)
    day, truck, k = slot // (fleet * 6), slot // 6 % fleet, slot % 6
    minute = (DAY[0] + 2 * k) * 60 + rng.integers(0, 60, n)
    fraud = scenario == "transit_fraud" and month >= "2025-04"
    kind = np.full(n, "", object)
    order = rng.permutation(n)
    n_night, n_rapid = int(n * (.18 if fraud else .01)), int(n * (.03 if fraud else .005))
    night, rapid = order[:n_night], order[n_night:n_night + n_rapid]
    minute[night] = (20 * 60 + rng.integers(0, 480, n_night)) % 1440
    kind[night] = "night"
    free = order[n_night + n_rapid:]
    src = free[:n_rapid]                               # copy an ordinary trip's truck and day, minutes later
    day[rapid[:len(src)]], truck[rapid[:len(src)]] = day[src], truck[src]
    minute[rapid[:len(src)]] = minute[src] + rng.integers(5, 36, len(src))
    kind[rapid[:len(src)]] = "rapid_repeat"
    w = rng.normal(1, .04, n).clip(.85, 1.12)
    w = np.round(w / w.sum() * tonnes, 2)
    weighed = w * rng.normal(1, .004, n)
    heavy = np.zeros(n, bool)
    if fraud:
        heavy = rng.random(n) < .7
        weighed[heavy] *= 1 + .22 / .7 * rng.normal(1, .15, heavy.sum())
    t = pd.Timestamp(f"{month}-01") + pd.to_timedelta(day * 1440 + minute, unit="min")
    d = pd.DataFrame(dict(lease_id=lid, issue_ts=t, vehicle=[f"SIM-{lid[3:6]}-{v:04d}" for v in truck], etp_t=w,
                          weighed_t=weighed.round(2), planted=kind, planted_overweight=heavy)).sort_values("issue_ts", ignore_index=True)
    d.insert(0, "etp_no", [f"SIM-ETP-{lid}-{month}-{i:06d}" for i in range(n)])
    d.insert(1, "ticket_no", [f"SIM-WB-{lid}-{month}-{i:06d}" for i in range(n)])
    return d


def m6_flags(d, annual_quota):
    h = d.issue_ts.dt.hour
    d["flag_night"] = (h < DAY[0]) | (h >= DAY[1])
    s = d.sort_values(["vehicle", "issue_ts"])
    d["flag_rapid_repeat"] = s.groupby("vehicle").issue_ts.diff().dt.total_seconds().lt(RAPID_MIN * 60).reindex(d.index)
    d["flag_over_permit"] = d.groupby(d.issue_ts.dt.year).etp_t.cumsum() > annual_quota
    d["flag_overweight"] = d.weighed_t > d.etp_t * 1.05
    return d


def main():
    (OUT / "tickets").mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as empty:
        from pathlib import Path
        mock = MockStateSystems(Path(empty))           # the existing records, not earlier output of this script
    rows = {k: [] for k in ("etp", "weighbridge", "mcdr", "royalty", "survey")}
    planted, score = [], []
    leases = [f["properties"] for f in lease_features()]
    for li, p in enumerate(leases):
        lid, sc, base = p["lease_id"], p["planted_scenario"], mock._generated[p["lease_id"]]
        rng = np.random.default_rng(1000 + li)
        parts = [trips(lid, sc, r["month"], r["dispatched_t"], r["passes"], rng) for r in base["etp"] if r["passes"]]
        d = m6_flags(pd.concat(parts, ignore_index=True), p["approved_annual_quota_t"])
        d["simulated"] = True
        d.to_parquet(OUT / "tickets" / f"{lid}.parquet", index=False)
        g = d.groupby(d.issue_ts.dt.strftime("%Y-%m"))
        for r in base["etp"]:
            m, x = r["month"], g.get_group(r["month"]) if r["passes"] else d.iloc[:0]
            tag = dict(lease_id=lid, month=m)
            disp = round(float(x.etp_t.sum()), 1)
            decl = disp * (.62 if sc == "under_declared" and m >= "2025-01" else 1)
            rows["etp"].append(dict(record_id=f"I3MS-ETP-{lid}-{m}", **tag, source=f"I3MS e-TP ({SEEN})", passes=len(x), dispatched_t=disp,
                                    night_passes=int(x.flag_night.sum()), rapid_repeat_passes=int(x.flag_rapid_repeat.sum()), simulated=True))
            rows["weighbridge"].append(dict(record_id=f"WB-{lid}-{m}", **tag, source=f"Weighbridge tickets ({SEEN})", tickets=len(x),
                                            weighed_t=round(float(x.weighed_t.sum()), 1), simulated=True))
            rows["mcdr"].append(dict(record_id=f"MCDR-{lid}-{m}", **tag, source=f"IBM MCDR return ({SEEN})", production_t=round(decl, 1),
                                     despatch_t=round(decl, 1), simulated=True))
            rows["royalty"].append(dict(record_id=f"I3MS-ROY-{lid}-{m}", **tag, source=f"I3MS royalty ({SEEN})",
                                        royalty_paid_inr=round(decl * MINERALS[p["mineral"]]["royalty_inr_per_t"]), simulated=True))
        for r in base["survey"]:
            rows["survey"].append({**{k: r[k] for k in ("record_id", "lease_id", "month")}, "source": f"Quarterly drone survey ({SEEN})",
                                   **{k: r[k] for k in ("period_start", "volume_m3", "uncertainty_m3_1sigma")}, "simulated": True})
        planted.append(dict(lease_id=lid, planted_scenario=sc, expected_flags=" ".join(sorted(EXPECT[sc])), trips=len(d),
                            planted_night=int((d.planted == "night").sum()), planted_rapid_repeat=int((d.planted == "rapid_repeat").sum()),
                            planted_overweight=int(d.planted_overweight.sum()), simulated=True))
        score.append(d[["planted", "planted_overweight", "flag_night", "flag_rapid_repeat", "flag_overweight"]])
    names = dict(etp="etp_monthly", weighbridge="weighbridge_monthly", mcdr="mcdr_monthly", royalty="royalty_monthly", survey="survey_volumes")
    for k, n in names.items():
        pd.DataFrame(rows[k]).to_csv(OUT / f"{n}.csv", index=False)
    pd.DataFrame(planted).to_csv(OUT / "planted_cases.csv", index=False)

    # Does the app catch each planted case, and nothing on the honest leases?
    out, app = [], MockStateSystems(OUT)
    for p in leases:
        r = reconcile(p, MONTHS[0], MONTHS[-1], app)
        want, got = EXPECT[p["planted_scenario"]], set(r["flags"])
        out.append(["L2", p["aoi_id"], f"{p['lease_id']}_planted_flags_raised", int(want <= got), 1,
                    f"SIMULATED; {p['planted_scenario']}; expected {sorted(want)}; raised {sorted(got)}"])
        print(p["lease_id"], p["planted_scenario"], "want", sorted(want), "got", sorted(got), "OK" if want <= got and (want or not got) else "CHECK")
    s = pd.concat(score)
    for name, truth, flag in (("night", s.planted == "night", s.flag_night), ("rapid_repeat", s.planted == "rapid_repeat", s.flag_rapid_repeat),
                              ("overweight", s.planted_overweight, s.flag_overweight)):
        tp = int((truth & flag).sum())
        out += [["L2", "all", f"rule_{name}_precision", round(tp / max(int(flag.sum()), 1), 4), int(flag.sum()), "SIMULATED trips; rule flag vs planted trip"],
                ["L2", "all", f"rule_{name}_recall", round(tp / max(int(truth.sum()), 1), 4), int(truth.sum()), "SIMULATED trips; rule flag vs planted trip"]]
        print(*out[-2][2:5], "|", *out[-1][2:5])
    pd.DataFrame(out, columns=["model", "aoi", "metric", "value", "n", "notes"]).to_csv(c.APP_DATA / "metrics" / "l2_planted_cases.csv", index=False)
    print("trips", len(s))


if __name__ == "__main__":
    main()
