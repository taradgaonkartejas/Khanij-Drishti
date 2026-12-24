"""Collect every metrics CSV into docs/metrics-sheet.md."""
import pandas as pd

import common as c

d = pd.concat([pd.read_csv(p) for p in sorted((c.APP_DATA / "metrics").glob("*.csv"))], ignore_index=True)
get = lambda model, aoi, metric: d[(d.model == model) & (d.aoi == aoi) & (d.metric == metric)].value.iloc[0]
val = lambda *a: f"{get(*a) + 1e-9:.2f}"
strict = pd.read_csv(c.APP_DATA / "metrics" / "m1_land_strict.csv")
s = strict[(strict.aoi == "all") & strict.metric.str.startswith("F1")]
m2 = d[d.model == "M2"].set_index("metric")
rng = lambda k: f"{m2.value[k]:.2f} ({m2.notes[k].split(';')[0].replace('90% range ', '')})"
m4 = d[d.model == "M4"]
m5 = d[(d.model == "M5")]
l2 = d[(d.model == "L2") & d.metric.str.endswith("raised")]
out = f"""# Metrics sheet

Made by `ai/metrics_sheet.py` from `14_app_data/metrics/`. 1.0 is perfect. "Unseen" means the network never trained on that site.

## Measured on real satellite images

| Model | Test | Score | Compare |
|---|---|---|---|
| M1 mines | 11 sites, each unseen; doubtful ground skipped | F1 {val('M1', 'all', 'F1_full')} | Per-pixel baseline 0.37 |
| M1 mines | Same, doubtful ground counted as "not a mine" | F1 {s.value.iloc[0]:.2f} | |
| M1 mines | Same as the first row, without short-wave bands (like Pixxel Firefly) | F1 {val('M1', 'all', 'F1_vnir')} | |
| M1 mines | Gadchiroli (Surjagarh), new unseen site | F1 {val('M1', 'MH_Surjagarh_Gadchiroli_iron', 'F1_full')}, recall {val('M1', 'MH_Surjagarh_Gadchiroli_iron', 'recall_full')} | OpenStreetMap outline |
| M1 mines | Nagpur manganese, new unseen site | **{val('M1', 'MH_Nagpur_manganese', 'F1_full')}: misses all 36 ha of small pits** | |
| M3 exposed river sand | 5 river sites, each unseen | F1 {val('M3', 'all', 'F1_full')} | Per-pixel baseline 0.15 |
| M4 machines | xView test tiles | {', '.join(f'{r.metric} {r.value:.2f}' for r in m4.itertuples() if 'mAP50' in r.metric and '95' not in r.metric) or 'see m4_machines.csv'} | Not run on our sites: needs 0.3 to 0.5 m images |

## M2: is this new mining ground?

{int(m2.n.iloc[0])} random points at 8 mining sites, January 2024 against December 2025, weighted by area. 90 % ranges in brackets.

| Method | Precision | Recall | False alarms |
|---|---|---|---|
""" + "\n".join(f"| {n} | {rng(f'precision [{k}]')} | {rng(f'recall [{k}]')} | {m2.value[f'false_alarm_ha [{k}]']:,.0f} ha |"
                for n, k in (("Rule only (dBSI/dNDVI)", "rule dBSI/dNDVI"), ("AI model only", "AI land model"), ("**Both agree (what the app uses for `method=ai`)**", "both agree"))) + f"""

- The points were judged by eye by the AI assistant from 10 m images, with the detectors' answers hidden. They were **not** checked by a
  person or in the field. A person should re-label a sample before these figures go in front of DGM.
- "Both agree" was picked on this same test, so expect it to do a little worse elsewhere. All 36 agreed points were right, which
  still allows a true precision of about 0.92.
- Nearly all real new mining in the test is at Gadchiroli and Joda, so it says little about coal sites.
- It misses mining that starts on ground that was already bare.

## Second model tried: DOFA (not used in the app)

DOFA is an open model that accepts any set of colour bands. Both models were scored on the same 11 sites, each unseen.

| Job | DOFA | Current U-Net |
|---|---|---|
| M1 mines, F1 | {val('M1_DOFA', 'all', 'F1_full')} | {val('M1_UNet', 'all', 'F1_full')} |
| M3 river sand, F1 (river sites only) | {val('M3_DOFA', 'all', 'F1_full')} | {val('M3_UNet', 'all', 'F1_full')} |
| New mining found, together with the colour rule | 28 to 47 % | 48 to 51 % |

The last row is a range because Gadchiroli and Nagpur were judged by each of the four test networks in turn. Neither model raised a
false alarm there. DOFA outlines mines better but is worse at river sand and no better at new mining, so the U-Net stays.
Run `python ai/compare_dofa.py` to repeat this.

## Checks on simulated records (they show the software works, not real-world accuracy)

| Check | Result |
|---|---|
| L2 planted cases raised by the app | {int(l2.value.sum())} of {len(l2)} leases behave as planned |
| M5 volume against the planted pit | within {m5.value.abs().max():.1f} % (survey-grade 5 m models with 0.15 m noise) |
| M6 odd passes, sand permits | ROC AUC {val('M6', 'all', 'ROC_AUC_vs_any_rule_flag')}; rapid repeats only {val('M6', 'all', 'ROC_AUC_vs_flag_rapid_repeat')}, so keep the rule for those |
"""
(c.ROOT / "docs" / "metrics-sheet.md").write_text(out, encoding="utf-8", newline="\n")
print(out)
