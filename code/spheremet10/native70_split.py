"""Freeze a target-blind, network-stratified native-station spatial holdout."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

import numpy as np
from scipy.cluster.hierarchy import DisjointSet
from scipy.spatial.distance import cdist

from met10min_lakehouse.gold import gold_root
from met10min_lakehouse.lake import Lakehouse, sha256

SNAPSHOT = "s0002"
NAME = "native70"
SEEDS = (42, 143, 244)
TASKS = {"solar": (0,), "wind": (3,)}
RADIUS = 100.0


def build():
    lake = Lakehouse()
    gold = gold_root(lake, SNAPSHOT)
    existing = json.loads((gold / "splits.json").read_text())
    rows = sorted(json.loads((gold / "feature_manifest.json").read_text())["partitions"],
                  key=lambda row: (row["source"], row["station_id"]))
    keys = np.array([f"{r['source']}/{r['station_id']}" for r in rows])
    source = np.array([r["source"] for r in rows])
    networks = sorted(set(source))
    sealed = np.isin(keys, existing["sealed_station_keys"])
    latlon = np.array([[r["lat"], r["lon"]] for r in rows])
    lat, lon = np.radians(latlon).T
    xyz = np.column_stack([np.cos(lat)*np.cos(lon), np.cos(lat)*np.sin(lon), np.sin(lat)])
    km = 2 * 6371.0088 * np.arcsin(np.clip(cdist(xyz, xyz) / 2, 0, 1))
    blocks = np.floor(latlon / 10).astype(int)
    groups = DisjointSet(range(len(rows)))
    for i, j in zip(*np.where(np.triu(km <= 5, 1))):
        groups.merge(int(i), int(j))
    entities = sorted((sorted(g) for g in groups.subsets()), key=lambda g: g[0])
    for g in entities:
        blocks[g] = blocks[g[0]]
    _, memberships = np.unique(blocks, axis=0, return_inverse=True)
    counts = np.array([(source == tag).sum() for tag in networks])
    desired = len(entities) * .3
    first = np.array([g[0] for g in entities])
    rng = np.random.default_rng(20261211)
    best = None
    near = km < RADIUS
    available = np.array([[r["targets"].get(t,0)>0 for r in rows] for t in TASKS])
    for _ in range(22000):
        test = rng.random(memberships.max()+1)[memberships] < .30
        if abs(test[first].sum() - desired) > 2:
            continue
        remaining = ~test & ~sealed & ~near[:, test].any(1)
        for g in entities:
            if not remaining[g].all():
                remaining[g] = False
        val = remaining & (rng.random(memberships.max()+1)[memberships] < .20)
        train = remaining & ~val
        if min(train.sum(), val.sum()) < 20 or not (available[:,test].sum(1)>=25).all():
            continue
        tn = np.array([(test & (source==tag)).sum() for tag in networks])
        if (tn == 0).any() or (available[:,val].sum(1)<10).any():
            continue
        loss = (test.sum() / (test.sum()+remaining.sum())-.30)**2 * 10
        loss += ((tn / counts - .30)**2).mean()
        loss += (val.sum()/remaining.sum()-.20)**2
        if best is None or loss < best[0]:
            best = (loss,train,val,test)
    if best is None:
        raise ValueError("No feasible split with all seven sources in test")
    _,train,val,test = best
    omit = ~(train | val | test)
    masks = dict(train=train, validation=val, test=test, buffer_excluded=omit)
    doc = dict(snapshot_id=SNAPSHOT, protocol=NAME, seeds=SEEDS,
               feature_manifest_sha256=sha256(gold/"feature_manifest.json"),
               parent_splits_sha256=sha256(gold/"splits.json"),
               snapshot_sha256=sha256(lake.path(SNAPSHOT)/"snapshot_manifest.json"),
               station_sidecar_sha256=sha256(lake.path(SNAPSHOT)/"station_koppen_s0002.parquet"),
               fit_forbidden_legacy_sealed=keys[sealed].tolist(),
               radius_km=RADIUS, minimum_development_to_test_km=float(km[np.ix_(train|val,test)].min()),
               station_entities=len(entities), test_entities=int(test[first].sum()),
               stations=[dict(key=key, lat=r["lat"],lon=r["lon"],block=blocks[i].tolist(),
                              fold=next(k for k,v in masks.items() if v[i]),
                              legacy_sealed=bool(sealed[i]),
                              excluded_reason=("legacy_sealed" if sealed[i] else "buffer_or_linked_entity") if omit[i] else None)
                         for i,(key,r) in enumerate(zip(keys,rows))],
               counts={k:dict(Counter(source[v])) for k,v in masks.items()},
               splits={f"{t}/{NAME}":{"folds":{k:keys[v & eligible].tolist() for k,v in masks.items()}}
                       for t,eligible in zip(TASKS,available)})
    doc["split_id"] = hashlib.sha256(json.dumps(doc,sort_keys=True).encode()).hexdigest()
    for split in doc["splits"].values():
        split["split_id"] = doc["split_id"]
    return doc


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    path=parser.parse_args().manifest
    doc=build()
    with path.open("x") as f:
        json.dump(doc,f,indent=2)
    print({k:sum(v.values()) for k,v in doc["counts"].items()},doc["minimum_development_to_test_km"])


if __name__=="__main__":
    main()
