"""Areas of Interest (centre +/- 0.06 deg).

The first 11 mirror scripts/aoi_config.py in the data pack. The two DGM Nagpur demo AOIs at the end
(Gadchiroli iron ore, Nagpur manganese) were added in Phase 5. Centres checked against mapped mines on
22 December 2026: Gadchiroli was moved 7.8 km south, because the first box missed the Surjagarh mine
(OpenStreetMap: 80.368 E, 19.628 N). ai/fetch_sites.py downloads their scenes.
"""

AOIS = {
    "MH_Wainganga_Bhandara_sand": dict(state="Maharashtra", district="Bhandara", commodity="river sand", center=(79.650, 21.170)),
    "MH_Godavari_Nanded_sand":    dict(state="Maharashtra", district="Nanded", commodity="river sand", center=(77.320, 19.140)),
    "MH_Tapi_Jalgaon_sand":       dict(state="Maharashtra", district="Jalgaon", commodity="river sand", center=(75.560, 21.080)),
    "MH_Chandrapur_coal":         dict(state="Maharashtra", district="Chandrapur", commodity="coal (opencast)", center=(79.280, 19.990)),
    "OD_Joda_Barbil_iron":        dict(state="Odisha", district="Keonjhar", commodity="iron ore / manganese", center=(85.400, 22.050)),
    "JH_Jharia_coal":             dict(state="Jharkhand", district="Dhanbad", commodity="coal (opencast + fires)", center=(86.400, 23.760)),
    "CG_Korba_Gevra_coal":        dict(state="Chhattisgarh", district="Korba", commodity="coal (mega opencast)", center=(82.590, 22.330)),
    "KA_Bellary_Sandur_iron":     dict(state="Karnataka", district="Ballari", commodity="iron ore", center=(76.520, 15.100)),
    "GA_Bicholim_iron":           dict(state="Goa", district="North Goa", commodity="iron ore", center=(74.000, 15.600)),
    "MP_Chambal_Morena_sand":     dict(state="Madhya Pradesh / Rajasthan", district="Morena / Dholpur", commodity="river sand (Chambal)", center=(77.900, 26.680)),
    "BR_Son_Koilwar_sand":        dict(state="Bihar", district="Bhojpur / Patna", commodity="river sand (Son)", center=(84.800, 25.560)),
    # DGM Nagpur district demo (Phase 5).
    "MH_Surjagarh_Gadchiroli_iron": dict(state="Maharashtra", district="Gadchiroli", commodity="iron ore", center=(80.370, 19.630)),
    "MH_Nagpur_manganese":        dict(state="Maharashtra", district="Nagpur", commodity="manganese ore", center=(79.270, 21.410)),
    # Hyperspectral reference belt (23 Dec 2026): Hindustan Zinc's Zawar mines, flown by AVIRIS-NG on 2 Feb 2016.
    "RJ_Zawar_zinc":              dict(state="Rajasthan", district="Udaipur", commodity="zinc-lead ore", center=(73.715, 24.355)),
}
HALF = 0.06


def bbox(aoi_id: str) -> list[float]:
    lon, lat = AOIS[aoi_id]["center"]
    return [round(lon - HALF, 4), round(lat - HALF, 4), round(lon + HALF, 4), round(lat + HALF, 4)]
