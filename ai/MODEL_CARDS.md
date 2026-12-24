# Model cards

Scores and how they were measured: [`docs/metrics-sheet.md`](../docs/metrics-sheet.md). Licences: [`docs/data-and-licences.md`](../docs/data-and-licences.md).
Every output is a prompt for an officer to review, never proof of an offence.

## Land model: `khanij_land.pt` (M1 mines, M2 new mining, M3 river sand)

- **What it is:** U-Net with a ResNet-50 encoder pre-trained on Sentinel-2, trained on 11 Indian sites, 2024-25.
- **Use it for:** large open-cast mines, new mining at an existing mine, exposed river sand.
- **M2 rule in the app (`method=ai`, version 2):** the model must see new mine footprint and the ground must have turned from green to
  bare. Version 1 used the model alone and raised mostly false alarms; for example, most of the 209 ha it
  reported at Korba had not visibly changed.
- **Do not use it for:** small pits (it misses all of Nagpur's manganese pits and most of Goa's), volumes, or proof that sand was dug.
- **Known mistakes:** draws mine outlines too wide; misses new mining on ground that was already bare.
- **Pixxel:** works without short-wave bands in simulation. Never tested on a real Pixxel image.

## Machine detector: `khanij_machines.pt` (M4)

- **What it is:** YOLO11s trained on xView satellite photos at 0.3 m.
- **Use it for:** a first look for excavators, trucks and boats in 0.3 to 0.5 m images.
- **Do not use it for:** Sentinel-2, where a truck is smaller than one pixel. No such detail exists for our sites, so the machine points
  shown in the app are simulated.
- **Licence limits:** AGPL-3.0 code and non-commercial training data.

## Transit-pass model: `khanij_etp.pt` (M6)

- **What it is:** a small autoencoder that learns normal trips and flags odd ones, trained on simulated sand passes.
- **Use it for:** showing the idea. The night, rapid-repeat and over-permit rules do the real work, including on the 9 leases.
- **Do not use it for:** real enforcement until it is retrained on real passes.

## Rule-based steps

| Step | Code | Limits |
|---|---|---|
| Change rule (dBSI/dNDVI) | `api/app/change.py` | Cannot tell a mine from a road, a building site or a fallow field |
| Environment figures (L5) | `ai/env_change.py` | Two dates only; does not say who cleared the ground |
| Volume (M5) | `api/app/lease_volume.py` | Only as good as the surveys; today's recent surveys are simulated |
