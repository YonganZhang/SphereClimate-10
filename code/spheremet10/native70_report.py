"""Arm the frozen test and export auditable paper metrics and figure."""
import argparse
from collections import defaultdict
import json
from pathlib import Path

import numpy as np
import pandas as pd

from met10min_lakehouse.lake import sha256
from .native70 import outputs, read_protocol, write
from .native70_split import SEEDS, TASKS

CORE = ["B0 Linear","B2 Cubic","MLP","DLinear","PatchTST","TimesNet","iTransformer","SAITS","CSDI"]
EXTRA = ["B1 Clear-sky linear","Prob-B1"]
FINAL = "SphereClimate-10"
METHODS = [*CORE,*EXTRA,FINAL]
UNITS = {"solar":"W/m²","wind":"m/s"}


def arm(root):
    doc=read_protocol(root)
    hashes={}
    for task in TASKS:
        for seed in SEEDS:
            _,record=outputs(root,task,seed,"cpu")
            hashes[f"{task}/{seed}"]=record["paths"]
    with (root/"BLIND_ARMED.json").open("x") as f:
        json.dump(dict(split_sha256=sha256(root/"split.json"),checkpoints=hashes,
                       code_sha256={n:sha256(Path(__file__).with_name(n)) for n in
                                    ("native70.py","native70_split.py","native70_report.py","data.py")}),
                  f,indent=2)
    print("Armed six frozen task-seed evaluations",doc["split_id"])


def intervals(grouped, values, rng):
    groups=list(grouped.values())
    totals=np.array([values[ix].sum(axis=0) for ix in groups])
    counts=np.array([len(ix) for ix in groups])
    picks=rng.integers(0,len(groups),(2000,len(groups)))
    means=totals[picks].sum(axis=1)/counts[picks].sum(axis=1)[:,None]
    paired=(1-means[:,1]/means[:,0])*100
    return [float(x) for x in np.quantile(paired,[.025,.975])]


def figures(summary, root):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update({"font.family":"DejaVu Sans","font.size":7,
                         "axes.spines.top":False,"axes.spines.right":False,
                         "pdf.fonttype":42,"axes.titleweight":"bold"})
    fig,axes=plt.subplots(2,4,figsize=(11.2,6.7),layout="constrained")
    for row,(task,data) in enumerate(summary["results"].items()):
        y=np.arange(len(METHODS))
        df=pd.DataFrame(data["models"]).set_index("method").loc[METHODS]
        colors=["#246B81" if m==FINAL else "#708497" for m in METHODS]
        ax=axes[row,0]
        ax.barh(y,df.mae,color=colors)
        ax.set(yticks=y,yticklabels=METHODS,title=f"{'GHI' if task=='solar' else 'Wind speed'} · MAE",
               xlabel=f"Station-macro MAE ({UNITS[task]})")
        ax.invert_yaxis()
        ax=axes[row,1]
        ax.barh(y,df.gain_vs_core_baselines_pct,color=colors)
        ax.axvline(0,color="#3D5160",lw=.6)
        ax.set(title="Relative MAE gain",xlabel="Gain vs. core baseline mean (%)")
        ax.set_ylim(len(y)-.5,-.5)
        ax.set_yticks([])
        ax=axes[row,2]
        ax.scatter(df.q95_ramp_recovery_pct,y,marker="o",s=15,color="#248482",label="Q95")
        ax.scatter(df.q99_ramp_recovery_pct,y,marker="s",s=13,color="#CE7427",label="Q99")
        ax.axvline(100,color="#6F7D88",ls="--",lw=.7)
        ax.set(title="Ramp recovery",xlabel="Station mean predicted / observed (%)")
        ax.set_ylim(len(y)-.5,-.5)
        ax.set_yticks([])
        ax.legend(loc="upper right",frameon=False)
        ax=axes[row,3]
        twin=ax.twiny()
        ax.scatter(df.crps,y,color="#246B81",s=15,label="CRPS")
        twin.scatter(df.coverage90*100,y,marker="D",color="#CE7427",s=16)
        twin.axvline(90,color="#CE7427",ls=":",lw=.8)
        twin.set(xlim=(0,100))
        twin.tick_params(axis="x",colors="#A45A20",labelsize=6)
        twin.set_xlabel("90% interval coverage (%)",color="#A45A20")
        ax.set(title="Predictive uncertainty",xlabel=f"CRPS ({UNITS[task]})")
        ax.set_ylim(len(y)-.5,-.5)
        ax.set_yticks([])
        for col in range(4):
            axes[row,col].text(-.06,1.13,chr(97+row*4+col),
                               transform=axes[row,col].transAxes,fontweight="bold")
    fig.suptitle("Native 10-minute spatial holdout · observed hourly anchors",fontweight="bold")
    fig.savefig(root/"ED_native10_spatial_holdout.png",dpi=300,facecolor="white")
    fig.savefig(root/"ED_native10_spatial_holdout.pdf",facecolor="white")
    plt.close(fig)


def summarize(root):
    manifest=read_protocol(root)
    blocks={r["key"]:tuple(r["block"]) for r in manifest["stations"]}
    summary=dict(split_sha256=sha256(root/"split.json"),counts=manifest["counts"],
                 core_baselines=CORE,notes="Station-macro, first average seeds. Ramp recovery uses the point "
                 "series for deterministic methods and pooled ensemble trajectories within each station for "
                 "probabilistic methods. Deterministic CRPS equals MAE; deterministic coverage is undefined. "
                 "GHI accuracy and ramp support exclude night. Regional split uses observed hourly anchors.",
                 results={})
    flat=[]
    for task in TASKS:
        rows=[]
        durations=[]
        keys_by_station={}
        excluded=set()
        for seed in SEEDS:
            record=json.loads((root/"blind"/task/str(seed)/"metrics.json").read_text())
            if record["split_sha256"]!=summary["split_sha256"]:
                raise ValueError("Inconsistent split")
            durations.append(record["seconds"])
            for r in record["rows"]:
                if not r.get("method") or not r["targets"]:
                    excluded.add(r["station"])
                    continue
                station=r["station"]
                if keys_by_station.setdefault(station,r["support"])!=r["support"]:
                    raise ValueError("Scoring support changed")
                point=r["flow_ramp"] if r["flow_ramp"]["q95"] is not None else r["point_ramp"]
                transformed={k:v for k,v in r.items() if k not in
                             ("observed","point_ramp","flow_ramp","support")}
                for q in ("q95","q99"):
                    obs=r["observed"][q]
                    transformed[q+"_observed"]=obs
                    transformed[q+"_predicted"]=point[q]
                    transformed[q+"_ramp_recovery_pct"]=100*point[q]/obs if obs and obs>1e-6 else None
                transformed["support_sha256"]=r["support"]["points"]["sha256"]
                rows.append(transformed)
        station=pd.DataFrame(rows)
        station.to_csv(root/f"station_metrics_{task}.csv",index=False)
        wide=station.pivot(index="station",columns=["seed","method"],values="mae")
        if wide.shape[1]!=len(SEEDS)*len(METHODS) or wide.isna().any().any():
            raise ValueError(f"Missing common scoring support for {task}")
        paired=wide.T.groupby(level="method").mean().T
        base=paired[CORE].mean(axis=1).to_numpy()
        linear=paired["B0 Linear"].to_numpy()
        by_block=defaultdict(list)
        for index,key in enumerate(paired.index):
            by_block[blocks[key]].append(index)
        metrics=["mae","rmse","crps","coverage90","interval_width","q95_ramp_recovery_pct",
                 "q99_ramp_recovery_pct","q95_observed","q99_observed","q95_predicted","q99_predicted",
                 "night_abs","bias"]
        station[metrics]=station[metrics].apply(pd.to_numeric,errors="raise")
        by_station=station.groupby(["station","method"]).mean(numeric_only=True).reset_index()
        models=[]
        for method in METHODS:
            values=by_station[by_station.method==method]
            m={k:(float(values[k].mean()) if values[k].notna().any() else None) for k in metrics}
            v=paired[method].to_numpy()
            item=dict(task=task,method=method,stations=len(values),
                      targets=int(values.targets.sum()),ramps=int(values.ramps.sum()),**m,
                      gain_vs_core_baselines_pct=float(100*(1-v.mean()/base.mean())),
                      gain_vs_linear_pct=float(100*(1-v.mean()/linear.mean())),
                      gain_vs_linear_ci95=intervals(by_block,np.column_stack([linear,v]),np.random.default_rng(881)),
                      gain_vs_baselines_ci95=intervals(by_block,np.column_stack([base,v]),np.random.default_rng(881)))
            models.append(item)
            flat.append(item)
        summary["results"][task]=dict(unit=UNITS[task],models=models,score_seconds=durations,
                                      no_support_stations=sorted(excluded),blocks=len(by_block))
    write(root/"metrics.json",summary)
    pd.DataFrame(flat).to_csv(root/"metrics.csv",index=False)
    figures(summary,root)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage",choices=("arm","summarize"))
    parser.add_argument("root",type=Path)
    args=parser.parse_args()
    (arm if args.stage=="arm" else summarize)(args.root)


if __name__=="__main__":
    main()
