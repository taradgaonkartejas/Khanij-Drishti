# How the lease risk score works

The score ranks leases for an officer to review. It is not a finding, and the system never halts a lease.
Code: `api/app/risk.py`. The AI Engineer reviewed the weights on 22 December 2026 and changed none of them.

Each factor gets a value from 0 to 1, multiplied by its weight. The points are added and capped at 100.
High is 50 or more, medium 25 or more. The weights are set so that one serious, fully developed problem is enough for "high".

| Factor | Weight | How the value is worked out | Reaches 1.0 at | Real or simulated input |
|---|---|---|---|---|
| Change outside the lease | 60 | Satellite change in the 500 m ring | 5 ha | Real images, simulated lease outline |
| Activity after expiry | 60 | Any removal after the lease end date | Any | Simulated |
| Over quota | 50 | The larger of measured and dispatched tonnes, against quota | 10 % over | Simulated |
| Removal without passes | 50 | Measured minus dispatched, once above 5 % and twice the survey error | 10 % | Simulated |
| Under-declaration | 50 | Dispatched minus declared in MCDR returns, once above 5 % | 15 % | Simulated |
| Weighbridge above pass | 30 | Weighed minus dispatched, once above 5 % | 10 % | Simulated |
| Environment | 20 | Strongest single signal: vegetation loss, water change, lapsed clearance | 5 ha lost, or no valid clearance | Real images, simulated clearances |
| Night passes | 10 | Share of passes issued at night | 20 % | Simulated |

## Things to know

- **Vegetation loss and change outside the lease overlap.** Both see the same cleared ground, so one event can earn up to
  80 points. The environment weight is kept low for that reason.
- **The weights are a judgement, not learned from data.** There are no real, decided cases to learn from yet. Ask DGM to
  review them, then compare the ranking with their inspection results.
- **A halt recommendation needs one of three facts:** over quota, 2 ha or more of change outside, or removal after expiry.
  Environment alone never triggers one.
