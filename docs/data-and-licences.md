# Data sources and licences

Licences marked "check" could not be confirmed from the files in the data pack. This is a working list, not legal advice.

| Source | Used for | Licence | What it means for us |
|---|---|---|---|
| Copernicus Sentinel-1 and Sentinel-2 | All satellite change and AI maps | Free and open; credit required | Credit: "Contains modified Copernicus Sentinel data 2024-2025" |
| Copernicus DEM GLO-30 | Terrain, base of the simulated surveys | Free licence; credit required (check wording) | Keep the credit line on terrain screens |
| NASADEM, ALOS AW3D30 | Older terrain | Check NASA and JAXA terms | Credit both |
| ESA WorldCover 2021 | Training labels, forest and farmland classes | CC BY 4.0 (check) | Credit |
| JRC Global Surface Water | Training labels | Free with credit (check) | Credit |
| Mine polygons: Maus 2022 | Training labels | Check at PANGAEA 942325 | May be share-alike; settle before selling the model |
| Mine polygons: Tang & Werner 2023 | Training labels | CC BY 4.0 | Credit |
| Tropical mine predictions 2016-2024 | Only to skip doubtful ground | None stated on Zenodo | Ask the authors, or drop it |
| OpenStreetMap | Rivers, quarries, checking Surjagarh | ODbL | Credit; share-alike for derived databases |
| geoBoundaries | Districts | CC BY 4.0 | Use Survey of India maps for official work |
| ResourceSat-2/2A LISS-IV (Bhoonidhi, NRSC/ISRO) | Optional 5.8 m images for small pits and sand (`ai/fetch_liss4.py`) | Free for 5 m and coarser under India's 2023 space policy; NRSC terms (check) | Credit "Data: NRSC/ISRO"; sub-metre Cartosat is paid |
| AVIRIS-NG (NASA JPL / ISRO SAC, ORNL DAAC) | Real hyperspectral "before" images | Check NASA and ISRO terms; credit required | Credit: "AVIRIS-NG, NASA JPL / ISRO SAC, ORNL DAAC" |
| ResNet-50 Sentinel-2 weights (SSL4EO-S12) | Start of the land model | CC BY 4.0 | Credit |
| DOFA weights | Challenger land model | CC BY 4.0 | Credit |
| YOLO11 (Ultralytics) | Machine detector | AGPL-3.0 | A closed product needs their paid licence |
| xView | Machine detector training | Non-commercial (check) | Do not sell a product using `khanij_machines.pt` until settled |
| Leases, passes, weighbridge, MCDR, surveys | Dispatch and case screens | Our own, SIMULATED | Always show the Simulated tag |

The images and terrain for all sites came through the Microsoft Planetary Computer.
