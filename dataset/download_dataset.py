"""Download the study dataset from Google Drive into this folder.

The dataset is the output of `collect_github_prs.py` (collected from the GitHub API in December 2026, see
decisions/0003-github-api-collection.md). It is too large for git, so it is shared on Google Drive:
  study_prs.csv    ~4.2 GB  one row per PR of the 24,749 study repositories
  study_repos.csv  ~3.3 MB  one row per repository: current name, status, PR counts

Downloads resume if interrupted (run the script again) and are checked against a SHA-256 checksum, so a
corrupted or outdated file is never left in place. Only the Python standard library is needed.

Usage:
  python dataset/download_dataset.py                    # download all files, or verify existing copies
  python dataset/download_dataset.py study_repos.csv    # only the named file(s)
  python dataset/download_dataset.py --force            # download again even if a valid copy exists
"""
from __future__ import annotations

import argparse
import hashlib
import sys
import time
import urllib.request
from pathlib import Path

DATASET_DIR = Path(__file__).resolve().parent
FILES = {
    "study_prs.csv": {
        "drive_id": "1P4nch627Cy1WbhRPYa5z0YpLzUoWxBgv",
        "size": 4_227_720_489,
        "sha256": "44dec9ddac03ce94bf3167a97957dc746519854e59b06f1b7d71a17732bed540",
    },
    "study_repos.csv": {
        "drive_id": "1x46Tzl3VcEQQOy0Ey_iDGVcicDItPc6A",
        "size": 3_331_542,
        "sha256": "912f28e1bdee265912f4b59a295845defab60173ece9e1940abce1f170802c72",
    },
}
# confirm=t skips Drive's "file too large to scan for viruses" page
URL = "https://drive.usercontent.google.com/download?id={id}&export=download&confirm=t"
CHUNK = 8 * 1024 * 1024


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(CHUNK):
            h.update(block)
    return h.hexdigest()


def is_valid(path: Path, spec: dict) -> bool:
    if not path.exists() or path.stat().st_size != spec["size"]:
        return False
    print(f"  checking {path.name} ...", flush=True)
    return sha256(path) == spec["sha256"]


def download(name: str, spec: dict):
    target, part = DATASET_DIR / name, DATASET_DIR / f"{name}.part"
    have = part.stat().st_size if part.exists() else 0
    if have > spec["size"]:
        part.unlink()
        have = 0
    req = urllib.request.Request(URL.format(id=spec["drive_id"]), headers={"User-Agent": "dataset-downloader"})
    if have:
        req.add_header("Range", f"bytes={have}-")
        print(f"  resuming at {have / 1e6:,.0f} MB")
    with urllib.request.urlopen(req, timeout=60) as r:
        if have and r.status != 206:  # server ignored the range: start over
            have = 0
        if "text/html" in r.headers.get("Content-Type", ""):
            sys.exit("Google Drive returned a web page instead of the file. Check that the file is shared as "
                     "'Anyone with the link', or download it by hand from "
                     f"https://drive.google.com/file/d/{spec['drive_id']}/view into {DATASET_DIR}/")
        t0, done, last = time.time(), have, 0.0
        with open(part, "ab" if have else "wb") as f:
            while block := r.read(CHUNK):
                f.write(block)
                done += len(block)
                if time.time() - last > 2:
                    rate = (done - have) / max(time.time() - t0, 1e-9)
                    print(f"\r  {done / 1e6:,.0f} / {spec['size'] / 1e6:,.0f} MB  {rate / 1e6:.1f} MB/s   ",
                          end="", flush=True)
                    last = time.time()
    print()
    if part.stat().st_size != spec["size"]:
        sys.exit(f"Download stopped at {part.stat().st_size:,} of {spec['size']:,} bytes. Run the script again to "
                 "resume.")
    print("  verifying checksum ...", flush=True)
    if sha256(part) != spec["sha256"]:
        part.unlink()
        sys.exit("Checksum mismatch: the file on Drive differs from the expected version. Deleted the download; "
                 "update FILES in this script if the dataset was intentionally replaced.")
    part.replace(target)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("files", nargs="*", metavar="FILE",
                   help=f"files to download (default: all of {', '.join(FILES)})")
    p.add_argument("--force", action="store_true", help="download even if a valid copy already exists")
    args = p.parse_args()
    if unknown := [f for f in args.files if f not in FILES]:
        p.error(f"unknown file(s): {', '.join(unknown)}; choose from {', '.join(FILES)}")
    for name in args.files or FILES:
        spec = FILES[name]
        size = f"{spec['size'] / 1e9:.1f} GB" if spec["size"] >= 1e9 else f"{spec['size'] / 1e6:.1f} MB"
        print(f"{name} ({size})")
        if not args.force and is_valid(DATASET_DIR / name, spec):
            print("  already present and valid")
            continue
        download(name, spec)
        print(f"  saved to {DATASET_DIR / name}")


if __name__ == "__main__":
    main()
