"""Historical M3 report field names backed by the canonical evaluator."""
import torch

from .adapters import LinearImputer, SphereMetImputer
from .evaluator import Evaluator, ensemble_crps


def distributions(data,model,flow,root,task,device,indexes):
    selected=torch.load(root/"best_flow.pt",map_location=device,weights_only=True)
    model.load_state_dict(selected["model"])
    flow.load_state_dict(selected["flow"])
    methods={"b0":LinearImputer(), "b1":LinearImputer(clear_sky=True),
             "median":SphereMetImputer(model,flow)}
    scores, _ = Evaluator(model.cfg.hours,task,device).evaluate(data,methods,indexes)
    result = {}
    for index in map(str,indexes):
        forecast=scores["median"][index]
        result[index]={key:forecast[key] for key in ("observed","flow","flow_error","ramp_crps","energy","energy_windows")}
        result[index]["crps"]=forecast["flow_crps"]
        for method in methods:
            result[index][method]=scores[method][index]["point_ramp"]
            result[index][method+"_energy"]=scores[method][index]["point_energy"]
    return result
