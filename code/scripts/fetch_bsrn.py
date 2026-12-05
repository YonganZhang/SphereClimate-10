"""Fetch pinned PANGAEA bytes for local BSRN reproduction under WRMC terms."""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile
import time
from urllib.parse import urlsplit
from urllib.request import urlopen

ROOT=Path(__file__).resolve().parent
TERMS="https://bsrn.awi.de/data/conditions-of-data-release/"


def file_digest(path):
    h=hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda:handle.read(1024*1024),b""):
            h.update(block)
    return h.hexdigest()


def fetch(entries,dest):
    dest.mkdir(parents=True,exist_ok=True)
    for entry in entries:
        url=entry["url"]
        if urlsplit(url).hostname!="doi.pangaea.de":
            raise ValueError("Unexpected BSRN source host")
        filename=entry["file"]
        if Path(filename).name!=filename:
            raise ValueError("Invalid BSRN source filename")
        out=dest/filename
        if out.exists() and file_digest(out)==entry["sha256"]:
            continue
        h=hashlib.sha256()
        with tempfile.NamedTemporaryFile(dir=dest,delete=False) as tmp:
            path=Path(tmp.name)
            try:
                with urlopen(url,timeout=60) as response:
                    for block in iter(lambda:response.read(1024*1024),b""):
                        h.update(block)
                        tmp.write(block)
                tmp.flush()
                if h.hexdigest()!=entry["sha256"] or path.stat().st_size!=entry["bytes"]:
                    raise ValueError(f"Upstream content drift for {filename}")
                tmp.flush()
                path.replace(out)
            finally:
                path.unlink(missing_ok=True)
        time.sleep(.15)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--accept-bsrn-terms",action="store_true")
    p.add_argument("--station",nargs="+")
    args=p.parse_args()
    if not args.accept_bsrn_terms:
        p.error(f"confirm the WRMC terms at {TERMS} with --accept-bsrn-terms")
    entries=json.loads((ROOT/"bsrn_pangaea_manifest.json").read_text())["files"]
    if args.station:
        chosen=set(args.station)
        entries=[row for row in entries if row["station_id"] in chosen]
        if {row["station_id"] for row in entries}!=chosen:
            p.error("unknown BSRN station")
    fetch(entries,args.output)
    print(f"Verified {len(entries)} PANGAEA downloads.")


if __name__=="__main__":
    main()
