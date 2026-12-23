# KhanijDrishti AI models

Three networks, trained on this PC's GPU from the data pack.

| File in `models/` | Model | Job | Runs on |
|---|---|---|---|
| `khanij_land.pt` (`.ts.pt`, `.onnx`) | U-Net, ResNet-50 encoder pre-trained on Sentinel-2 (SSL4EO-S12 MoCo) | M1 mines, M2 new mine area, M3 exposed river sand | Sentinel-2 today; Pixxel after resampling |
| `khanij_machines.pt` | YOLO11s fine-tuned on xView | M4 excavators, dump trucks, loaders, trucks, boats | overhead images of 0.3 to 0.5 m only |
| `khanij_etp.pt` | small autoencoder | M6 odd e-Transit Pass trips | e-TP records |

`.pt` is the PyTorch checkpoint. `.ts.pt` is TorchScript and runs without this repo. `.onnx` is what the app's worker uses,
on the GPU when `COMPOSE_FILE` in `.env` includes `docker-compose.gpu.yml` and on the CPU otherwise.
Model files are not in git; share the `models/` folder separately.

## Set up and run

```powershell
conda env create -f ai/environment.yml
conda activate khanij
python ai/prepare_land.py                                  # scenes + labels -> data/ai_cache
0..3 | ForEach-Object { python ai/train_land.py --fold $_ }  # scores on sites the network never saw
python ai/baseline_land.py; python ai/strict_land.py       # simple baseline, harsh score
python ai/train_land.py --final                            # models/khanij_land.pt
python ai/export_onnx.py                                   # .onnx and .ts.pt
python ai/infer_land.py                                    # maps + metrics -> 14_app_data
python ai/fetch_sites.py                                   # Gadchiroli and Nagpur images, radar, terrain
python ai/unseen_sites.py                                  # M1 score on those two unseen sites
python ai/change_test.py score                             # M2 score on the labelled points
python ai/prepare_xview.py; python ai/train_machines.py    # M4
python ai/train_etp.py                                     # M6
python ai/make_dispatch.py; python ai/env_change.py        # simulated dispatch records; real environmental change
docker compose exec api python -m app.load                 # show the new maps in the app
docker compose restart api worker                          # they read l2/ and l5/ once, at start
python ai/make_surveys.py --upload                         # simulated surveys -> volume series
python ai/land_dofa.py; python ai/compare_dofa.py          # second model, tried and not used
python ai/metrics_sheet.py                                 # docs/metrics-sheet.md
python ai/fetch_liss4.py download; python ai/prepare_liss4.py  # optional ISRO LISS-IV 5.8 m scenes (Bhoonidhi account)
```

Set `KHANIJ_DATA` if the data pack is not in `data/Data` or `data`.

## Scores (F1, 1.0 is perfect; every site unseen in training)

| | All 7 bands | Pixxel Firefly bands only | Simple per-pixel baseline |
|---|---|---|---|
| M1 mines, doubtful ground skipped | 0.84 | 0.84 | 0.37 |
| M1 mines, doubtful ground counted as "not a mine" | 0.71 | 0.71 | not run |
| M3 exposed river sand | 0.63 | 0.64 | 0.15 |

The true M1 score lies between the two rows. By site, M1 ranges from 0.98 (Korba) to 0.12 (Goa), and M3 from 0.74 (Chambal)
to 0.23 (Godavari) among the river sites. "Firefly bands only" was simulated by blanking the two short-wave Sentinel-2 bands.
M4 on unseen xView tiles (AP50): excavator 0.63, boat 0.60, dump truck 0.47, truck 0.39, loader/dozer 0.27; mean 0.47.
M6 on held-out permits: ROC AUC 0.84 against the rule flags overall, but only 0.66 for rapid repeats, so keep the rule for those.
Full tables: `14_app_data/metrics/`.

## Using it on Pixxel images

Firefly records about 470 to 900 nm, with no short-wave infrared. The land model was trained with the two short-wave bands
removed half the time, so it also works without them; the `_vnir` rows in the metrics show that mode.

1. Convert to surface reflectance (0 to 1) and resample to 10 m pixels.
2. `bands, have = common.hyperspectral_to_model_bands(cube, wavelengths_nm)`
3. `land_model.predict(land_model.load("models/khanij_land.pt", "cuda"), bands)`

No Pixxel image is in the data pack, so this path has not been tested on real Pixxel data.

## ISRO LISS-IV images (optional, 5.8 m)

`ai/fetch_liss4.py` searches ISRO's Bhoonidhi for ResourceSat-2/2A LISS-IV scenes over every AOI and downloads the
clearest one per month (default 4 per AOI, 2024 to 2025). Imagery of 5 m and coarser is free under India's 2023 space
policy, but you need a free account at https://bhoonidhi.nrsc.gov.in. Set `BHOONIDHI_USER` (and `BHOONIDHI_PASS`, or type
it when asked); the login token is cached in `ai/.auth/` (gitignored), the password is never saved.

```powershell
python ai/fetch_liss4.py list-collections     # confirm the LISS-IV collection ids on the live API
python ai/fetch_liss4.py search               # what exists, no download
python ai/fetch_liss4.py download --max-per-aoi 4 --max-cloud 20
python ai/prepare_liss4.py                    # data/05b_liss4/<aoi>/L4_<date>_<id>.tif + quicklooks + index.json
python -m pytest ai/test_liss4.py -q          # offline checks (fake API, synthetic scene)
```

Prepared files have green, red and near-infrared at 5 m on the AOI's Sentinel-2 UTM grid (pixel edges line up with the
10 m S2 pixels), as raw sensor DN. Only scenes marked online can be downloaded; others must be ordered on the website.
Not yet used by the models: they need reflectance (not DN) and were trained at 10 m. Next steps are to convert to
top-of-atmosphere reflectance from the product metadata, then score M1 on Nagpur's small pits at 5 m against the
current 0.00. The API endpoints and limits were taken from Bhoonidhi's public API description and have not been run
against the live service from this repo yet.

## In the app

- **Alerts & map**, "AI results": M1, M2 and M3 maps for each site.
- `POST /change/detect` with `method=ai` keeps only ground where the land model and the dBSI/dNDVI rule agree. Results keep the
  `change.detect/1` shape, so the lease audit and change review use them unchanged.

## Limits

- Goa is weak: its few labelled pits are small, old and partly flooded or overgrown, and a building site was taken for a mine.
- M3 finds exposed river sand and where the radar signal moved. That is not proof of digging. It needs hand-labelled pits.
- Mine labels were drawn around 2019 and the images are from 2024-25, so some "false alarms" are real new mines.
- Sentinel-2 cannot show single machines. M4 needs 0.3 to 0.5 m images, which the pack does not have for the 11 sites.
- The e-TP records are simulated, so M6 scores do not describe real-world accuracy.
- Licences: YOLO11 (Ultralytics) is AGPL-3.0, so a closed-source product needs their commercial licence. The xView dataset is
  for non-commercial use; check both before any commercial release.

## Before and after (hyperspectral mines, sand banks with vehicles)

```powershell
python ai/train_hyper_change.py       # GPU, about 5 minutes -> models/khanij_hyper_change.pt
python ai/train_sand_machines.py      # GPU -> models/khanij_sand_machines.pt
python ai/make_before_after.py        # pictures and marks for the app
```

- **Mines** use only the hyperspectral cubes in `data/new data/<site>/` (`.tif` plus `.json` with `wavelength_nm` and `date`).
  "Before" is the real AVIRIS-NG image. "After" is SIMULATED: real mine ground from another place is painted in, plus
  harmless changes (fields, scrub) that the AI must ignore. New site folders are picked up on the next run; retrain to
  include them, and add a plain name in `hyper.PLACES` and a paint area in `hyper_synth.py` if the mineral is new.
- **Sand** starts from the real Sentinel-2 river scenes. The fine detail, pits and tracks are SIMULATED; vehicles are
  real xView cut-outs. Vehicles need about 0.3 m pictures. They cannot be seen in Sentinel-2, AVIRIS-NG or Pixxel images.
- **Scores** (`14_app_data/metrics/hyper_change.csv`, `m4_sand_machines.csv`) are on simulated scenes with ground and
  vehicles kept out of training. They are not proof for real pairs. That needs two real flights of one place.
- The Chandrapur strip covers mostly the city and farmland, not a mine, so its "digging" is on open land.
- Lease lines and the infrared and ground-type pictures come from `hyper_panel.py`. The lines are drawn for the demo; add one in
  `LEASES` for a new place, then run `python ai/hyper_panel.py`.
- **Real pairs (LISS-IV, 5 m):** `python ai/train_liss4_change.py` trains `models/khanij_liss4_change.pt` on real dates from
  `data/new data/05b_liss4/`, then `python ai/real_places.py` adds the real places to the app (today: Durgapur coal mine,
  January 2024 and December 2025). The training digging is painted in; no real digging has been checked by hand. Not used:
  Nagpur (most marks fell on farm fields), Surjagarh (the first date does not reach the mine), Joda and Zawar (previews only).
- Training pairs for other models: `data/15_synthetic_before_after/` (68-band GeoTIFFs and truth masks; vehicle boxes).
