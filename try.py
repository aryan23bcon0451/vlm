"""Download Project-AgML/wheat_seed_variety_classification from Hugging Face.

Run:  python3 download_wheat_seeds.py
Needs only Python 3 and curl. Safe to re-run: finished images are skipped.
Output: wheat_seed_dataset/<variety>/<row>_<seed_id>.<ext> and labels.csv
"""
import csv
import json
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse

API = ("https://datasets-server.huggingface.co/rows"
       "?dataset=Project-AgML%2Fwheat_seed_variety_classification"
       "&config=default&split=train&offset={}&length=100")
OUT = Path("wheat_seed_dataset")


def curl(url, tries=6):
    err = ""
    for i in range(tries):
        r = subprocess.run(["curl", "-fsSL", "--max-time", "90", url],
                           capture_output=True)
        if r.returncode == 0 and r.stdout:
            return r.stdout
        err = r.stderr.decode(errors="replace").strip()
        if i < tries - 1:
            time.sleep(2 ** i)
    raise RuntimeError(err or "empty response")


def safe(text):
    return re.sub(r"[^A-Za-z0-9_-]+", "_", str(text))


def save(item, names):
    row = item["row"]
    variety = names[row["label"]]
    src = row["image"]["src"]
    ext = Path(urlparse(src).path).suffix or ".jpg"
    rel = Path(safe(variety)) / f"{item['row_idx']:05d}_{safe(row['seed_id'])}{ext}"
    dest = OUT / rel
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_name(dest.name + ".part")
        part.write_bytes(curl(src))
        part.replace(dest)
    return [rel.as_posix(), row["label"], variety, row["seed_id"]]


def main():
    OUT.mkdir(exist_ok=True)
    records, failed, offset, total = [], 0, 0, 1
    with ThreadPoolExecutor(8) as pool:
        while offset < total:
            # Image links expire, so fetch each page just before its images.
            page = json.loads(curl(API.format(offset)))
            total = page["num_rows_total"]
            names = next(f["type"]["names"] for f in page["features"]
                         if f["name"] == "label")
            if not page["rows"]:
                break
            for job in [pool.submit(save, r, names) for r in page["rows"]]:
                try:
                    records.append(job.result())
                except Exception as e:
                    failed += 1
                    print("  failed:", e)
            offset += len(page["rows"])
            print(f"{offset}/{total}")
    with open(OUT / "labels.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["file", "label", "variety", "seed_id"])
        w.writerows(records)
    print(f"Saved {len(records)} of {total} images in {OUT.resolve()}")
    if len(records) != total:
        sys.exit("Some images are missing. Run the script again to get them.")


if __name__ == "__main__":
    main()
