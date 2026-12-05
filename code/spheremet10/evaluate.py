"""Write a canonical evaluation receipt for a pinned validation or test fold."""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path
from dataclasses import asdict

import numpy as np
import torch

from met10min_lakehouse.lake import Lakehouse, sha256
from met10min_lakehouse.gold import gold_root
from .adapters import LinearImputer, ProbabilisticB1, SphereMetImputer, SplineImputer
from .data import prepare
from .evaluator import EvalIdentity, Evaluator
from .model import ModelConfig, SphereMet10
from .flow import BridgeFlowTrajectoryHead


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", choices=("solar", "wind"), required=True)
    parser.add_argument("--snapshot-id", default="s0001")
    parser.add_argument("--split-name", default="spatial_block_10deg",
                        help="spatial_block_10deg or leave_one_source_out/<source>")
    parser.add_argument("--cv-fold", type=int, choices=range(5))
    parser.add_argument("--fold", choices=("validation", "test"), default="validation")
    parser.add_argument("--validation-windows-per-station", type=int,
                        help="Deterministic per-station cap for validation smoke checks")
    parser.add_argument("--checkpoint", type=Path, help="Optional SphereMet point checkpoint")
    parser.add_argument("--prob-b1", action="store_true", help="Fit Prob-B1 on the declared training fold")
    parser.add_argument("--with-flow", action="store_true",
                        help="Use the joint Flow head stored in the same checkpoint")
    parser.add_argument("--seed", type=int, default=143)
    parser.add_argument("--sample-count", type=int, default=16)
    parser.add_argument("--station-sidecar", type=Path)
    parser.add_argument("--reference-receipt", type=Path)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--batch-size", type=int, default=256)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.with_flow and (not args.checkpoint or args.sample_count < 2):
        parser.error("--with-flow requires a joint checkpoint and at least two samples")
    if args.batch_size < 1:
        parser.error("--batch-size must be positive")
    if args.validation_windows_per_station is not None and (
            args.fold!="validation" or args.validation_windows_per_station<1):
        parser.error("A positive per-station cap is only supported on validation")
    if args.output.exists():
        parser.error("--output already exists")
    methods = {"B0": LinearImputer(), "B1": LinearImputer(clear_sky=True), "B2": SplineImputer()}
    cfg = ModelConfig()
    checkpoint_hash = None
    if args.checkpoint:
        checkpoint_hash = sha256(args.checkpoint)
        state = torch.load(args.checkpoint, map_location="cpu", weights_only=True)
        identity = state.get("identity", {})
        if identity.get("dev_only"):
            parser.error("Development checkpoints require the protected v2 development workflow")
        saved_snapshot = identity.get("snapshot", state.get("snapshot"))
        if saved_snapshot != args.snapshot_id:
            parser.error("Checkpoint snapshot differs from requested snapshot")
        model_cfg = identity.get("model", state.get("config"))
        cfg = ModelConfig(**({"linear_dni_dhi":False} | model_cfg))
        model = SphereMet10(cfg).to(args.device).eval()
        model.load_state_dict(state["model"] if "model" in state else state["weights"])
        flow = None
        if args.with_flow:
            if not isinstance(identity.get("flow_start"),int) or state.get("epoch",-1)<identity["flow_start"]:
                parser.error("Flow checkpoint precedes its training start")
            if "flow" not in state:
                parser.error("Joint checkpoint has no Flow weights")
            flow = BridgeFlowTrajectoryHead(cfg.width).to(args.device).eval()
            flow.load_state_dict(state["flow"])
        methods["SphereMet-10"] = SphereMetImputer(model, flow, seed=args.seed, sample_count=args.sample_count)
    data, split_id = prepare(args.task, args.fold, cfg.hours, np.random.default_rng(42),
                            cap=args.validation_windows_per_station,
                            snapshot_id=args.snapshot_id, split_name=args.split_name,
                            cv_fold=args.cv_fold, station_sidecar=args.station_sidecar)
    if args.checkpoint and identity.get("split_id", state.get("split_id")) != split_id:
        parser.error("Checkpoint split differs from requested split")
    if args.prob_b1:
        train, _ = prepare(args.task,"train",cfg.hours,np.random.default_rng(42),
                           snapshot_id=args.snapshot_id,split_name=args.split_name,
                           cv_fold=args.cv_fold,station_sidecar=args.station_sidecar)
        methods["Prob-B1"] = ProbabilisticB1.fit(train,cfg.hours,fold="train")
    package = Path(__file__).resolve().parent
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"],cwd=package,text=True).strip()
    dirty = bool(subprocess.check_output(["git","status","--porcelain","--",".","../met10min_lakehouse"],
                                         cwd=package,text=True).strip())
    modules = sorted((*package.glob("*.py"), *package.glob("adapters/*.py")))
    source_hash = hashlib.sha256("".join(sha256(path) for path in modules).encode()).hexdigest()
    sidecar = args.station_sidecar or package / f"station_koppen_{args.snapshot_id}.parquet"
    lake=Lakehouse()
    gold=gold_root(lake,args.snapshot_id)
    config = dict(git_dirty=dirty,silver_manifest_sha256=sha256(lake.path(args.snapshot_id)/"snapshot_manifest.json"),
                  gold_manifest_sha256=sha256(gold/"feature_manifest.json"),
                  split_manifest_sha256=sha256(gold/"splits.json"),
                  validation_windows_per_station=args.validation_windows_per_station, window_sampling_seed=42,
                  flow_seed=args.seed if args.with_flow else None,
                  sample_count=args.sample_count if args.with_flow else None,
                  method_checkpoints={method:(checkpoint_hash if method=="SphereMet-10" else None)
                                      for method in methods},task=args.task, snapshot=args.snapshot_id, split_name=args.split_name,
                  cv_fold=args.cv_fold, fold=args.fold, model=asdict(cfg), source_hash=source_hash,
                  station_sidecar_sha256=sha256(sidecar), mesh_sha256=sha256(package / "mesh_climate.npy"),
                  device=args.device, batch_size=args.batch_size, methods=list(methods))
    evaluator = Evaluator(cfg.hours, args.task, args.device, args.batch_size)
    channels = (0, 1, 2) if args.task == "solar" else (3,)
    reference = None
    if args.reference_receipt:
        document = json.loads(args.reference_receipt.read_text())
        if ((document["snapshot_id"], document["split_id"]) != (args.snapshot_id, split_id)
                or document["config"]["fold"] != args.fold):
            parser.error("Reference receipt snapshot or split differs")
        reference = document["support"]
    if args.fold == "test" and args.snapshot_id == "s0001" and not args.split_name.startswith("leave_one_source_out"):
        config["test_exposure"] = "snapshot_contains_historically_exposed_development_holdout"
    config_hash = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
    metrics, support = evaluator.evaluate(data, methods, channels, expected_support=reference)
    evaluator.write_receipt(args.output, EvalIdentity(commit, args.snapshot_id, split_id, config_hash,
                                                     checkpoint_hash), metrics, support, config=config)


if __name__ == "__main__":
    main()
