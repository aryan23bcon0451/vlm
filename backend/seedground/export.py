"""Builds a frozen, versioned release zip from Gold samples."""
import hashlib
import json
import zipfile

import numpy as np

from .db import image_path
from .quality import bounds

SPLITS = {"train": 0.8, "val": 0.1, "test": 0.1}


def assign_splits(rows, dup_distance):
    """Images of one seed lot, and near-duplicates, share a split so test data never leaks into training."""
    parent = {r["id"]: r["id"] for r in rows}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    hashes = np.array([int(r["phash"], 16) for r in rows], dtype=np.uint64)
    lots = {}
    for i, a in enumerate(rows):
        if a["lot"]:
            parent[find(a["id"])] = find(lots.setdefault(a["lot"].lower(), a["id"]))
        for j in np.flatnonzero(np.bitwise_count(hashes[i + 1:] ^ hashes[i]) <= dup_distance):
            parent[find(a["id"])] = find(rows[i + 1 + j]["id"])
    groups = {}
    for r in rows:
        groups.setdefault(find(r["id"]), []).append(r)
    order = sorted(groups.values(), key=lambda g: (-len(g), hashlib.sha256(min(r["sha256"] for r in g).encode()).hexdigest()))
    sizes, out = dict.fromkeys(SPLITS, 0), {}
    # With few lots, a plain 80/10/10 fill would leave val and test empty, so reserve the two smallest groups.
    reserved = {len(order) - 1: "test", len(order) - 2: "val"} if len(order) >= 3 else {}
    for i, group in sorted(enumerate(order), key=lambda g: g[0] not in reserved):
        split = reserved.get(i) or max(SPLITS, key=lambda s: SPLITS[s] * len(rows) - sizes[s])
        sizes[split] += len(group)
        for r in group:
            out[r["id"]] = split
    return out


def convert(coords, w, h, mode):
    if mode == "absolute":
        return [round(c) for c in coords]
    return [min(1000, max(0, round(c * 1000 / (h if i % 2 else w)))) for i, c in enumerate(coords)]


def target(region, w, h, mode, label=None):
    item = {"label": label or region["label"].strip()}
    if region["type"] == "point":
        item["point_2d"] = convert(region["coords"], w, h, mode)
    else:
        item["bbox_2d"] = convert(bounds(region), w, h, mode)
    if region["type"] == "polygon":
        item["polygon_2d"] = convert(region["coords"], w, h, mode)
    return item


def sample_records(row, mode):
    ann = json.loads(row["annotation"])
    regions = {r["id"]: r for r in ann["regions"]}
    w, h = row["width"], row["height"]
    for t in ann["texts"]:
        def targets(ids, label=None):
            return [target(regions[i], w, h, mode, label) for i in ids]
        text = t["text"].strip()
        if t["kind"] in ("referring", "negative"):
            prompt = f"Locate every region matching this description: {text}\nReply with a JSON list, or [] if it is not in the image."
            reply = targets(t["region_ids"], text) if t["kind"] == "referring" else []
        elif t["kind"] == "qa":
            prompt = f"{text}\nReply with JSON containing the answer and its evidence regions."
            reply = {"answer": t["answer"].strip(), "evidence": targets(t["region_ids"])}
        else:
            prompt = "Describe the image. Reply with JSON containing the caption and the regions for each phrase."
            reply = {"caption": t["text"], "phrases": [
                {"phrase": t["text"][k["start"]:k["end"]], "start": k["start"], "end": k["end"],
                 "regions": targets(k["region_ids"])} for k in t["links"]]}
        name = f"images/{row['id']}{row['ext']}"
        yield {
            "id": f"{row['id']}-{t['id']}", "image": name, "width": w, "height": h,
            "task": t["kind"], "coordinates": mode,
            "messages": [
                {"role": "user", "content": [{"type": "image", "image": name}, {"type": "text", "text": prompt}]},
                {"role": "assistant", "content": [{"type": "text", "text": json.dumps(reply, ensure_ascii=False)}]},
            ],
        }


def coco(rows, classes):
    # All classes, in dataset order, so ids match between splits.
    cats = {c["name"]: i + 1 for i, c in enumerate(classes)}
    images, anns = [], []
    for row in rows:
        images.append({"id": row["id"], "file_name": f"{row['id']}{row['ext']}", "width": row["width"], "height": row["height"]})
        for r in json.loads(row["annotation"])["regions"]:
            if r["type"] == "point":
                continue
            x1, y1, x2, y2 = bounds(r)
            c = r["coords"]
            area = (x2 - x1) * (y2 - y1)
            if r["type"] == "polygon":
                area = abs(sum(c[i] * c[(i + 3) % len(c)] - c[(i + 2) % len(c)] * c[i + 1] for i in range(0, len(c), 2))) / 2
            anns.append({"id": len(anns) + 1, "image_id": row["id"], "category_id": cats[r["label"].strip()],
                         "bbox": [x1, y1, x2 - x1, y2 - y1], "area": area, "iscrowd": 0,
                         "segmentation": [c] if r["type"] == "polygon" else [[x1, y1, x2, y1, x2, y2, x1, y2]]})
    return {"images": images, "annotations": anns, "categories": [{"id": cats[c["name"]], "name": c["name"], "supercategory": c["group"]} for c in classes]}


def build(path, dataset, version, rows, mode, settings, created):
    classes = json.loads(dataset["classes"])
    splits = assign_splits(rows, settings["dup_distance"])
    provisional = sum(r["annotated_by"] == r["reviewed_by"] for r in rows)
    counts = {"images": len(rows), "records": 0, "provisional": provisional, "splits": {}}
    tmp = path.with_suffix(".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for split in SPLITS:
            part = [r for r in rows if splits[r["id"]] == split]
            lines = [json.dumps(rec, ensure_ascii=False) for r in part for rec in sample_records(r, mode)]
            z.writestr(f"{split}.jsonl", "".join(x + "\n" for x in lines))
            z.writestr(f"coco_{split}.json", json.dumps(coco(part, classes), ensure_ascii=False))
            counts["splits"][split] = {"images": len(part), "records": len(lines)}
            counts["records"] += len(lines)
        for r in rows:
            z.write(image_path(r), f"images/{r['id']}{r['ext']}", zipfile.ZIP_STORED)
        sources = [{"image": f"{r['id']}{r['ext']}", "original_name": r["filename"], "sha256": r["sha256"], "source": r["source"],
                    "licence": r["licence"], "lot": r["lot"], "annotated_by": r["annotated_by"], "reviewed_by": r["reviewed_by"]} for r in rows]
        z.writestr("provenance.json", json.dumps(sources, indent=2, ensure_ascii=False))
        table = "\n".join(f"| {s} | {c['images']} | {c['records']} |" for s, c in counts["splits"].items())
        coords = "original image pixels" if mode == "absolute" else "0-1000, relative to image width and height"
        missing = sum(not r["licence"].strip() for r in rows)
        seen = {}
        for r in rows:
            for g in json.loads(r["annotation"])["regions"]:
                seen[g["label"]] = seen.get(g["label"], 0) + 1
        class_table = "\n".join(f"| {c['name']} | {c['group']} | {seen.get(c['name'], 0)} |" for c in classes)
        no_lot = sum(not r["lot"] for r in rows)
        z.writestr("README.md", f"""# {dataset["name"]} v{version}

Crop: {dataset["crop"] or "not specified"}

Created {created}. Contains only samples approved as Gold.

| Split | Images | Records |
|---|---|---|
{table}

| Class | Group | Regions |
|---|---|---|
{class_table}

- **JSONL coordinates:** {coords}, as x1, y1, x2, y2.
- **COCO files:** always original pixels, boxes as x, y, width, height. Point regions are only in the JSONL files.
- **Provisional samples:** {provisional} of {len(rows)} were approved by the person who annotated them.
- **Missing licence:** {missing} of {len(rows)} images. See provenance.json.
- **Quality settings:** `{json.dumps(settings)}`
- **Splits:** images from one seed lot, and near-duplicate images, are kept in the same split. {no_lot} of {len(rows)} images have no lot recorded.
- Classes describe what is visible in the image. They do not measure germination, moisture or vigour.
""")
    tmp.replace(path)
    return counts
