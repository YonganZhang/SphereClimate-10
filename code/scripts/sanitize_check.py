"""Reject private paths and binary payloads in the public release index."""
import argparse
from pathlib import Path
import re
import subprocess

METADATA = {".json", ".jsonl", ".csv", ".toml", ".yaml", ".yml", ".md", ".txt", ".ini"}
PAYLOADS = {".pt", ".pth", ".ckpt", ".safetensors", ".parquet", ".nc", ".grib2"}
PRIVATE = re.compile(
    r"""(?:/(?:mnt|home|Users|root|private)/|\b[A-Za-z]:[\\/](?:Users|Documents and Settings)[\\/]|"""
    r"""file://|\b(?:localhost|127\.0\.0\.1)(?=[:/]))""", re.I
)


def check(paths):
    problems = []
    for path in paths:
        if path.suffix.lower() in PAYLOADS or path.is_symlink():
            problems.append(f"{path.name}: binary payload or symlink")
        elif path.suffix.lower() in METADATA:
            for no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if PRIVATE.search(line):
                    problems.append(f"{path.name}:{no}: private location")
    return problems


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--receipts", type=Path, action="append", default=[])
    args = parser.parse_args()
    root = Path(__file__).resolve().parent.parent
    names = subprocess.check_output(["git", "ls-files", "-z", "--", "."], cwd=root)
    paths = [root / name.decode() for name in names.split(b"\0") if name]
    for directory in args.receipts:
        for pattern in ("receipt.json", "predict_log.jsonl", "*_fp32.json",
                        "technical_validation.json", "stations.csv"):
            paths.extend(p for p in directory.rglob(pattern) if p.is_file())
    findings = check(paths)
    for finding in findings:
        print(finding)
    print(f"Checked {len(paths)} paths, {len(findings)} findings")
    return bool(findings)


if __name__ == "__main__":
    raise SystemExit(main())
