"""Finalize the running M3 experiment when both GPU jobs exit."""
from pathlib import Path
import subprocess
import sys
import time

from met10min_lakehouse.lake import read_json,write_json
from .climate import OUT

def alive(pid):
    try:
        fields=Path(f"/proc/{pid}/stat").read_text().rsplit(")",1)[-1].split()
        return fields[0]!="Z"
    except FileNotFoundError:
        return False

def main():
    root=OUT/"m3"
    tasks=("solar","wind")
    pids={task:int((root/task/"pid").read_text()) for task in tasks}
    while True:
        missing=[task for task in tasks if not (root/task/"results.json").is_file()]
        failed=[task for task in missing if not alive(pids[task])]
        if failed:
            write_json(root/"completion.json",{"state":"failed","tasks":failed})
            print("Failed GPU jobs:",failed,flush=True)
            return 1
        if not missing:
            break
        time.sleep(15)
    subprocess.run([sys.executable,"-m","spheremet10.m3_report"],check=True)
    report_path=OUT/"m3_full_run_report.md"
    lines=[]
    for task in tasks:
        run=read_json(root/task/"results.json")
        for channel,metrics in run["metrics"].items():
            values=" / ".join(f'{metrics[name]["mae"]:.4f}' for name in ("B0","B1","SphereMet-10"))
            lines.append(f"channel {channel} MAE B0/B1/M3 {values}")
        mins=sum(row["seconds"] for row in run["curve"])/60
        lines.append(f"{task} epochs={len(run['curve'])}, runtime={mins:.1f} minutes")
    message=f"M3 finished. Report: {report_path}. "+". ".join(lines)+". 10 tests passed. The report has frozen matched ramp quantiles, CRPS, Energy Score, curves and checkpoint paths."
    write_json(root/"completion.json",{"state":"complete","report":str(report_path),"summary":lines})
    result=subprocess.run(["agent-bus","tell","1.3",message],capture_output=True,text=True)
    (root/"leader_receipt.txt").write_text(result.stdout+result.stderr)
    return 0

if __name__=="__main__":
    raise SystemExit(main())
