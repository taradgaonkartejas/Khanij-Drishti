# Demo rehearsal checklist

Run this twice, end to end, before each demo (plan 15.6). Chandrapur and Nagpur show REAL mines (OpenStreetMap
outlines, real satellite change, no records). Gadchiroli keeps SIMULATED leases and records so the halt and order
steps can be shown; say so out loud once at the start.

## Before the rehearsal (10 minutes)

1. `./scripts/demo_up.sh --fresh` in WSL. It must end with **Demo ready.** Every line must be `[ok]`.
2. Open http://localhost:8080/app/ and http://localhost:8000/docs. Check the seed printed `[ok]` for the mining officer,
   flying squad and Collector inboxes.
3. `./scripts/backup_demo.sh` so a clean state can be restored in one minute if a step goes wrong.
4. Laptop: power plugged in, notifications off, browser zoom 100 %, second tab with the backup video.

## Guided flow: what the seed leaves in each inbox

The app opens on the inbox for the role picked in **Preview role** (top bar). No sidebar is needed; **All tools**
brings the old screens back if someone asks.

| Role | Inbox holds | What you do live |
|---|---|---|
| Mining officer | MH-GAD-ML-202 (simulated, digging outside the lease) and the real Nagpur quarries | Open GAD-202, walk the six steps with **Next**: Alert, Boundary (3D height view), Volume, Records, Environment, Decide. Recommend a halt with a one-line note. Then open a real Nagpur quarry: Records is skipped, the officer can close or send the squad. |
| Flying squad | The real Chandrapur mine with the most change outside its mapped outline (usually WCL Durgapur) | Open it, show **Open in Google Maps**, tick the checklist, answer "illegal activity seen", take a photo, submit. It goes back to the officer with the report. |
| District Collector | MH-GAD-ML-201 (under-declared) under **Awaiting decision**; the quietest alert under **Closed by officer** | Open 201: Evidence, then **Approve halt order**, then show the English and Marathi drafts and **Sign and issue order**. Then open the closed tab and agree with the officer's closure. |

If you recommend a halt on GAD-202 as well, it reaches the Collector after the officer's step, which makes a good second pass.

## Hackathon (5 minutes)

| Time | Step | What to show |
|---|---|---|
| 0:00 | Problem | 958 MSS triggers, 51 % inspected; July optical image all cloud |
| 0:40 | Officer inbox | Role = Mining officer, Gadchiroli. Open MH-GAD-ML-202: real Sentinel-2 change, lease drawn on top; Boundary step in 3D |
| 1:40 | Volume and records | Volume step ("30 m DSM, preliminary"), then Records: royalty at risk on placeholder rates |
| 2:30 | Decide | Recommend a halt with a note; the alert leaves the inbox |
| 2:50 | Flying squad | Role = Flying squad. Open the real Chandrapur mine, Google Maps link, checklist, photo, submit |
| 3:40 | Collector | Role = District Collector. Open GAD-201, approve, sign the Marathi order |
| 4:30 | Oversight + ask | Closed-by-officer tab, district PDF button; six-month pilot |

## DGM Nagpur (10–12 minutes)

| Step | What DGM sees |
|---|---|
| 1 | Collector inbox for Chandrapur, then Nagpur (district picker): what needs a decision, what the officer closed, orders issued |
| 2 | District report PDF from the Collector inbox |
| 3 | Officer inbox: real Chandrapur and Nagpur mines (OSM outlines, records not connected) next to simulated Gadchiroli leases, each tagged |
| 4 | Flying squad on a phone-sized window: site, ground check, photos with GPS and SHA-256 |
| 5 | Collector approves a halt; EN/MR order drafted only from approved facts; evidence manifest hash on the case |
| 6 | **All tools**: Alerts & map with OSM mine footprints, SAR layers, Measure volume, for questions |
| 7 | Roadmap: L3 vehicle tracking, L4 grade authentication, IoT/ICCC hardware |

## Things to say every time

- Chandrapur and Nagpur mines and their satellite change are real; their outlines are mapped pits, not lease deeds.
  Gadchiroli leases, all records, rates and environmental clearances are SIMULATED.
- Satellite change is a candidate for review, not a finding. The system only recommends a halt; an officer decides.
- Royalty figures use placeholder rates until DGM supplies the GR values.

## If something breaks

| Symptom | Fix |
|---|---|
| API not healthy | `docker compose logs api --tail 80`, then `docker compose restart api` |
| Job stuck in queued | `docker compose restart worker` |
| Wrong state after a mistake | `./scripts/restore_demo.sh backups/<stamp>` (about a minute) |
| Anything else | Switch to the backup video; keep talking |

## After each rehearsal

Write down the time per step, any wrong number, and any wording that confused the audience. Fix before the next run.
