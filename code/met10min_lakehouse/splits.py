"""Reproducible station-group holdouts for snapshot-pinned training views."""
import hashlib
import itertools
import json
import math

from .gold import FEATURE_VIEW_VERSION, gold_manifest, gold_root
from .lake import Lakehouse, read_json, sha256, write_json

ENTITY_DISTANCE_KM = 5
SPATIAL_BUFFER_KM = 25
SEED = "met10min-s0001-v1"
FOLDS = ("train","validation","test")

def key(row):
    return row["source"]+"/"+row["station_id"]

def distance(a,b):
    lat1,lat2=map(math.radians,(a["lat"],b["lat"]))
    dlat=lat2-lat1
    dlon=math.radians(b["lon"]-a["lon"])
    h=math.sin(dlat/2)**2+math.cos(lat1)*math.cos(lat2)*math.sin(dlon/2)**2
    return 6371.0088*2*math.asin(math.sqrt(min(1,h)))

def block(row):
    lat=min(row["lat"],89.9999999)
    lon=((row["lon"]+180)%360)-180
    return math.floor((lat+90)/10),math.floor((lon+180)/10)

def ordered(values):
    return sorted(values,key=lambda value:hashlib.sha256(f"{SEED}:{value}".encode()).hexdigest())

def group(rows, *, spatial=False):
    keyed={key(row):row for row in rows}
    roots={station:station for station in keyed}
    def root(station):
        while roots[station]!=station:
            station=roots[station]
        return station
    for a,b in itertools.combinations(sorted(keyed),2):
        if distance(keyed[a],keyed[b])<=ENTITY_DISTANCE_KM or (spatial and block(keyed[a])==block(keyed[b])):
            low,high=sorted((root(a),root(b)))
            roots[high]=low
    return {station:root(station) for station in keyed}

def build_split(parts,task,kind,holdout=None):
    # Group on the complete station catalog, even if an intermediate station
    # contributes only to the other task.
    groups=group(parts,spatial=kind=="spatial_block_10deg")
    selected={key(row):row for row in parts if row["targets"][task]>0}
    pool=ordered(set(groups[station] for station in selected))
    if kind=="leave_one_source_out":
        test={groups[station] for station,row in selected.items() if row["source"]==holdout}
    else:
        test=set(pool[:max(1,round(len(pool)*.2))])
    remaining=[g for g in pool if g not in test]
    validation=set(remaining[:max(1,round(len(remaining)*.15))])
    assignments={station:"test" if groups[station] in test else "validation" if groups[station] in validation else "train"
                 for station in selected}
    if kind=="spatial_block_10deg":
        def near(candidate, fold):
            members=[s for s,f in assignments.items() if f==fold]
            return any(distance(selected[s],selected[t])<SPATIAL_BUFFER_KM
                       for s in selected if groups[s]==candidate for t in members)
        remove=set()
        for station,fold in assignments.items():
            candidate=groups[station]
            if (fold=="validation" and near(candidate,"test")
                    or fold=="train" and (near(candidate,"test") or near(candidate,"validation"))):
                remove.add(candidate)
        for station in assignments:
            if groups[station] in remove:
                assignments[station]="buffer_excluded"
    folds={fold:sorted(station for station,value in assignments.items() if value==fold)
           for fold in (*FOLDS,"buffer_excluded")}
    if any(not folds[name] for name in FOLDS):
        raise ValueError(f"Empty fold in {task}/{kind}/{holdout}")
    fold_groups={name:{groups[station] for station in folds[name]} for name in FOLDS}
    if any(a & b for a,b in itertools.combinations(fold_groups.values(),2)):
        raise ValueError("Station groups overlap folds")
    return dict(kind=kind,task=task,held_source=holdout,folds=folds,groups={s:groups[s] for s in selected},
                blocks={s:block(row) for s,row in selected.items()},
                buffer_km=SPATIAL_BUFFER_KM if kind=="spatial_block_10deg" else 0)

def build_splits(lake,snapshot="s0001"):
    manifest=gold_manifest(lake,snapshot)
    root=gold_root(lake,snapshot)
    splits={}
    for task,sources in (("solar",("surfrad","bsrn")),("wind",("jma","ndbc"))):
        for kind,holdout in [("leave_one_source_out",source) for source in sources]+[("spatial_block_10deg",None)]:
            entry=build_split(manifest["partitions"],task,kind,holdout)
            entry.update(snapshot_id=snapshot,feature_view_version=FEATURE_VIEW_VERSION,seed=SEED)
            digest=hashlib.sha256(json.dumps(entry,sort_keys=True).encode()).hexdigest()[:16]
            name=f"{task}/{kind}"+(f"/{holdout}" if holdout else "")
            splits[name]={**entry,"split_id":digest}
    document=dict(snapshot_id=snapshot,feature_view_version=FEATURE_VIEW_VERSION,
                  feature_manifest_sha256=sha256(root/"feature_manifest.json"),
                  entity_radius_km=ENTITY_DISTANCE_KM,splits=splits)
    with lake.writer():
        target=root/"splits.json"
        # Use JSON-normalized values when comparing tuple-valued block locations.
        document=json.loads(json.dumps(document))
        if target.exists() and read_json(target)!=document:
            raise FileExistsError("Existing pinned split manifest differs")
        if not target.exists():
            write_json(target,document)
    return document

if __name__=="__main__":
    manifest=build_splits(Lakehouse())
    for name,entry in manifest["splits"].items():
        print(name,entry["split_id"],{f:len(v) for f,v in entry["folds"].items()})
