# KhanijDrishti web app (Developer)

React 19 + TypeScript + Vite + CesiumJS. No login for the POC; pick a role in the top bar.

## Develop (hot reload)

```powershell
docker compose up db api        # from the repo root: database + API on :8000
cd frontend
npm install
npm run dev                     # http://localhost:5173/app/  (/api is proxied to :8000)
```

## Production build (what the demo uses)

`docker compose up --build` builds this folder into the `web` container: http://localhost:8080/app/ (the landing page from `../landing` is at `/`)

## Where things are

| File | What |
|---|---|
| `src/api.ts` | typed API client (endpoints in `../DATA_CONTRACT.md` section 6) |
| `src/App.tsx` | page layout and state: filters, selected area / alert, imagery |
| `src/components/MapView.tsx` | CesiumJS operations globe: AOIs, permits, alerts and Sentinel image overlay |
| `src/components/CesiumTerrainView.tsx` | CesiumJS globe with georeferenced DEM/DSM mesh and cut/fill colour batches |
| `src/components/TerrainWorkbench.tsx` | DEM upload, analysis controls, heatmap modes, metrics and export actions |
| `src/components/AlertList.tsx` | alert queue with filters and Simulated tags |
| `src/components/ImageryPanel.tsx` | base map, layer toggles, imagery date picker (shows cloud %) |
| `src/components/KpiStrip.tsx` | dashboard KPI tiles |
| `src/i18n/en.json`, `mr.json` | English / Marathi labels; add every new label to both |

## Day 2 next

Case view (before/after images, m³ ± error, permit vs e-TP, penalty) opened from "Open case"; layer switcher for S1 and heat maps; Collector dashboard.
