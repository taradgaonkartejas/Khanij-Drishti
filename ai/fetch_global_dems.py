"""Fetch free global DEMs (Copernicus GLO-30, SRTM GL1) for the AOIs the data pack lacks (two DGM demo AOIs + Zawar) into data/04_dem/<aoi>/.

Both come from AWS open data (no login). Same grid and naming as the data pack: EPSG:4326, 1 arc-second,
AOI centre +/- 0.06 deg, float32, nodata -9999. Usage: python ai/fetch_global_dems.py
"""
import os, gzip, pathlib, numpy as np, rasterio, urllib.request, io
from rasterio.windows import from_bounds
from rasterio.transform import from_origin
from rasterio.io import MemoryFile
os.environ["GDAL_DISABLE_READDIR_ON_OPEN"]="EMPTY_DIR"
AOIS={"MH_Nagpur_manganese":(79.270,21.410),"MH_Surjagarh_Gadchiroli_iron":(80.370,19.630),"RJ_Zawar_zinc":(73.715,24.355)}
H=0.06; R=1/3600; OUT=os.environ.get("DEM_OUT") or str(pathlib.Path(__file__).resolve().parents[1]/"data"/"04_dem")
def write(path,a,b):
    prof=dict(driver="GTiff",dtype="float32",count=1,crs="EPSG:4326",nodata=-9999.0,compress="deflate",
              width=a.shape[1],height=a.shape[0],transform=from_origin(b[0],b[3],R,R))
    with rasterio.open(path,"w",**prof) as d: d.write(a.astype("float32"),1); d.update_tags(AREA_OR_POINT="Area")
for aoi,(lon,lat) in AOIS.items():
    if os.environ.get("DEM_AOI") and aoi!=os.environ["DEM_AOI"]: continue
    b=(round(lon-H,4),round(lat-H,4),round(lon+H,4),round(lat+H,4)); n=round(2*H/R)
    os.makedirs(f"{OUT}/{aoi}",exist_ok=True)
    la,lo=int(np.floor(lat)),int(np.floor(lon))
    # Copernicus GLO-30 (1 arcsec, pixel-is-point grid shifted half a cell; resample with nearest on our area grid)
    url=f"/vsicurl/https://copernicus-dem-30m.s3.amazonaws.com/Copernicus_DSM_COG_10_N{la:02d}_00_E{lo:03d}_00_DEM/Copernicus_DSM_COG_10_N{la:02d}_00_E{lo:03d}_00_DEM.tif"
    with rasterio.open(url) as s:
        a=s.read(1,window=from_bounds(*b,s.transform),out_shape=(n,n),boundless=True,fill_value=-9999)
    write(f"{OUT}/{aoi}/{aoi}_COPDEM30_DSM_2011-2015.tif",a,b); print(aoi,"cop",a.shape,np.nanmin(a),np.nanmax(a))
    # SRTM GL1 2000 from the AWS open terrain tiles (skadi .hgt, 1 arcsec, pixel centres on whole seconds)
    raw=gzip.decompress(urllib.request.urlopen(f"https://s3.amazonaws.com/elevation-tiles-prod/skadi/N{la:02d}/N{la:02d}E{lo:03d}.hgt.gz",timeout=120).read())
    t=np.frombuffer(raw,">i2").reshape(3601,3601).astype("float32"); t[t==-32768]=-9999
    r0=int(round((la+1-b[3])/R)); c0=int(round((b[0]-lo)/R)); a=t[r0:r0+n,c0:c0+n]
    write(f"{OUT}/{aoi}/{aoi}_SRTMGL1_DSM_2000.tif",a,b); print(aoi,"srtm",a.shape,a.min(),a.max())
