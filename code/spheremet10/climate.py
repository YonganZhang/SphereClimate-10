"""Create the station climate sidecar from read-only climatology assets."""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
from rasterio.windows import Window
from scipy.interpolate import RegularGridInterpolator
from scipy.spatial import cKDTree

from met10min_lakehouse.lake import Lakehouse, sha256, write_json
from .koppen_primitives import _compute_koppen_margins_9ch, build_icosahedral_multimesh

OUT=Path(__file__).resolve().parent

def xyz(lat,lon):
    lat,lon=np.deg2rad(lat),np.deg2rad(lon)
    return np.stack((np.cos(lat)*np.cos(lon),np.cos(lat)*np.sin(lon),np.sin(lat)),axis=-1)

def build(source):
    directory=source/"_outputs/annual_koppen_urban_coupling/spatial_baselines"
    normal=directory/"worldclim_0p1_diagnostic.npz"
    beck=source/"data/climate/koppen-beck/1991_2020/koppen_geiger_0p00833333.tif"
    lake=Lakehouse()
    stations=pd.read_csv(lake.path("s0001")/"stations.csv",dtype={"station_id":str})
    mesh,*_=build_icosahedral_multimesh(2)
    mesh_lat=np.rad2deg(np.arcsin(mesh[:,2]))
    mesh_lon=np.rad2deg(np.arctan2(mesh[:,1],mesh[:,0]))
    with np.load(normal) as data:
        mask=data["valid"]
        lat,lon=data["latitude"],data["longitude"]
        station_points=stations[["lat","lon"]].to_numpy()
        points=np.concatenate((station_points,np.column_stack((mesh_lat,mesh_lon))))
        # Bilinear interpolation of valid land values, with nearest valid fallback for shore cells.
        grid_weights=RegularGridInterpolator((lat,lon),mask.astype(float),bounds_error=False,fill_value=0)(points)
        ij=np.argwhere(mask)
        distances,nearest=cKDTree(xyz(lat[ij[:,0]],lon[ij[:,1]])).query(xyz(points[:,0],points[:,1]))
        nearest=ij[nearest]
        results=[]
        for field in ("temperature_C","precipitation_mm"):
            output=[]
            for layer in data[field]:
                interpolated=RegularGridInterpolator((lat,lon),np.where(mask,layer,0),bounds_error=False,fill_value=0)(points)
                output.append(np.divide(interpolated,grid_weights,out=layer[nearest[:,0],nearest[:,1]].astype(float),where=grid_weights>0))
            results.append(np.stack(output,axis=1))
    terrestrial=(grid_weights>0)|(distances*6371<25)
    terrestrial[:len(stations)]=stations.surface.ne("ocean")
    margins=_compute_koppen_margins_9ch(results[0].T[None,:,:,None],results[1].T[None,:,:,None],terrestrial[:,None])[0,:,:,0].T
    for i,m in enumerate(margins[:len(stations)].T):
        stations[f"margin_{i}"]=m
    stations["margin_land_distance_km"]=distances[:len(stations)]*6371
    classes,entropy,fallback,beck_distance=[],[],[],[]
    with rasterio.open(beck) as raster:
        for row in stations.itertuples():
            if row.surface=="ocean":
                classes.append(0); entropy.append(0.); fallback.append(False); beck_distance.append(0.)
                continue
            y,x=raster.index(row.lon,row.lat)
            values=raster.read(1,window=Window(x-12,y-12,25,25),boundless=True,fill_value=0)
            ok=(values>=1)&(values<=30)
            ids=values[ok]
            mid=values[12,12]
            radius=12
            match_distance=0.
            if 1<=mid<=30:
                chosen=int(mid)
            else:
                if not len(ids):
                    radius=90
                    values=raster.read(1,window=Window(x-radius,y-radius,2*radius+1,2*radius+1),boundless=True,fill_value=0)
                    ok=(values>=1)&(values<=30)
                offsets=np.argwhere(ok)-radius
                if len(offsets):
                    distance=offsets[:,0]**2+(offsets[:,1]*np.cos(np.deg2rad(row.lat)))**2
                    i=distance.argmin()
                    chosen=int(values[ok][i])
                    match_distance=float(np.sqrt(distance[i])*111.195/120)
                else:
                    chosen=0
                    match_distance=float("nan")
            beck_distance.append(match_distance)
            classes.append(chosen if chosen else -1)
            fallback.append(int(mid)!=chosen)
            probabilities=np.unique(ids,return_counts=True)[1]/max(len(ids),1)
            entropy.append(float(-(probabilities*np.log(probabilities)).sum()))
    stations["koppen_id"]=classes
    stations["koppen_entropy"]=entropy
    stations["beck_nearby_land_fallback"]=fallback
    stations["beck_fallback_distance_km"]=beck_distance
    if len(stations)!=87:
        raise ValueError("Expected all 87 s0001 stations")
    stations.drop(columns=["url"]).to_parquet(OUT/"station_koppen_s0001.parquet",index=False)
    np.save(OUT/"mesh_climate.npy",margins[len(stations):])
    write_json(OUT/"climate_provenance.json",{"snapshot":"s0001","worldclim":{"path":str(normal),"sha256":sha256(normal)},
          "beck":{"path":str(beck),"sha256":sha256(beck)},"missing_land_classes":int((stations.koppen_id<0).sum()),
          "marine":int(stations.surface.eq("ocean").sum())})
    print(stations.groupby("surface").koppen_id.agg(["count","min","max"]).to_string())

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("source",type=Path)
    build(parser.parse_args().source)
