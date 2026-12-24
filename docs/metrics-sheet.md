# Metrics sheet

Made by `ai/metrics_sheet.py` from `14_app_data/metrics/`. 1.0 is perfect. "Unseen" means the network never trained on that site.

## Measured on real satellite images

| Model | Test | Score | Compare |
|---|---|---|---|
| M1 mines | 11 sites, each unseen; doubtful ground skipped | F1 0.84 | Per-pixel baseline 0.37 |
| M1 mines | Same, doubtful ground counted as "not a mine" | F1 0.71 | |
| M1 mines | Same as the first row, without short-wave bands (like Pixxel Firefly) | F1 0.84 | |
| M1 mines | Gadchiroli (Surjagarh), new unseen site | F1 0.77, recall 0.96 | OpenStreetMap outline |
| M1 mines | Nagpur manganese, new unseen site | **0.00: misses all 36 ha of small pits** | |
| M3 exposed river sand | 5 river sites, each unseen | F1 0.63 | Per-pixel baseline 0.15 |
| M4 machines | xView test tiles | mAP50_all 0.47 | Not run on our sites: needs 0.3 to 0.5 m images |

## M2: is this new mining ground?

201 random points at 8 mining sites, January 2024 against December 2025, weighted by area. 90 % ranges in brackets.

| Method | Precision | Recall | False alarms |
|---|---|---|---|
| Rule only (dBSI/dNDVI) | 0.12 (0.08-0.18) | 0.76 (0.57-1.00) | 1,361 ha |
| AI model only | 0.10 (0.06-0.14) | 0.62 (0.40-0.87) | 1,265 ha |
| **Both agree (what the app uses for `method=ai`)** | 1.00 (1.00-1.00) | 0.38 (0.26-0.61) | 0 ha |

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
| M1 mines, F1 | 0.88 | 0.84 |
| M3 river sand, F1 (river sites only) | 0.50 | 0.65 |
| New mining found, together with the colour rule | 28 to 47 % | 48 to 51 % |

The last row is a range because Gadchiroli and Nagpur were judged by each of the four test networks in turn. Neither model raised a
false alarm there. DOFA outlines mines better but is worse at river sand and no better at new mining, so the U-Net stays.
Run `python ai/compare_dofa.py` to repeat this.

## Checks on simulated records (they show the software works, not real-world accuracy)

| Check | Result |
|---|---|
| L2 planted cases raised by the app | 9 of 9 leases behave as planned |
| M5 volume against the planted pit | within 0.5 % (survey-grade 5 m models with 0.15 m noise) |
| M6 odd passes, sand permits | ROC AUC 0.84; rapid repeats only 0.66, so keep the rule for those |
