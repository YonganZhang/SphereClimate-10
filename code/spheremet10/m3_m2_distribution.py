"""Recover ramp-amplitude and joint-ramp scores from the untouched M2 checkpoints."""
import numpy as np
import torch

from met10min_lakehouse.lake import read_json,sha256,write_json
from .climate import OUT
from .data import prepare
from .model import ModelConfig,SphereMet10
from .adapters import SphereMetImputer
from .evaluator import Evaluator

@torch.no_grad()
def main():
    torch.set_num_threads(4)
    result={}
    for task,indexes in (("solar",(0,1,2)),("wind",(3,))):
        stored=read_json(OUT/f"{task}_benchmark.json")
        path=OUT/stored["checkpoint"]
        if sha256(path)!=stored["checkpoint_sha256"]:
            raise ValueError("Frozen M2 checkpoint hash differs")
        state=torch.load(path,map_location="cpu",weights_only=True)
        model=SphereMet10(ModelConfig(**({"linear_dni_dhi":False}|state["config"]))).eval()
        model.load_state_dict(state["weights"])
        data,split=prepare(task,"validation",model.cfg.hours,np.random.default_rng(42))
        if split!=stored["split_id"]:
            raise ValueError("Frozen M2 split differs")
        scores, _ = Evaluator(model.cfg.hours,task).evaluate(data,{"M2":SphereMetImputer(model)},indexes)
        for i, row in scores["M2"].items():
            result[i]={**row["point_ramp"], "energy":row["point_energy"],"ramp_count":row["ramps"]}
    target=OUT/"runs_m3_9"/"m2_ramp_distribution.json"
    target.parent.mkdir(parents=True,exist_ok=True)
    write_json(target,result)

if __name__=="__main__":
    main()
