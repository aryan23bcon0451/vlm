"""Automatic checks. A sample can only become Gold with zero 'fail' results."""
import re

import cv2
import numpy as np


def image_metrics(rgb: np.ndarray):
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    # Measure blur at a fixed scale so the threshold means the same for all image sizes.
    scale = 768 / max(gray.shape)
    small = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else gray
    # Score only the most detailed tenth of 32 px tiles: seeds often cover little of a plain tray,
    # and the empty background would make every sharp photo look blurry.
    lap = cv2.Laplacian(small, cv2.CV_64F)
    h, w = (max(32, n // 32 * 32) for n in lap.shape)
    lap = cv2.resize(lap, (w, h), interpolation=cv2.INTER_NEAREST) if min(lap.shape) < 32 else lap[:h, :w]
    tiles = lap.reshape(h // 32, 32, w // 32, 32).var(axis=(1, 3)).ravel()
    blur = float(np.sort(tiles)[-max(1, tiles.size // 10):].mean())
    dct = cv2.dct(np.float32(cv2.resize(gray, (32, 32), interpolation=cv2.INTER_AREA)))[:8, :8].flatten()
    bits = dct > np.median(dct[1:])
    phash = f"{int(''.join('1' if b else '0' for b in bits), 2):016x}"
    return blur, phash


def bounds(region):
    c = region["coords"]
    return min(c[0::2]), min(c[1::2]), max(c[0::2]), max(c[1::2])


def iou(a, b):
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    inter = w * h
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter)


def norm(s):
    s = re.sub(r"[^\w\s]", " ", s.lower())
    return re.sub(r"^(a|an|the)\s+", "", " ".join(s.split()))


def class_named(text, classes):
    """The class a text names exactly, singular or plural, e.g. 'the broken seeds'."""
    t = norm(text)
    return next((c for c in classes if t in (norm(c), norm(c) + "s")), None)


def run_checks(image, ann, settings, near_dups=(), classes=()):
    out = []

    def add(layer, severity, code, message, ref=None):
        out.append(dict(layer=layer, severity=severity, code=code, message=message, ref=ref))

    W, H = image["width"], image["height"]
    if min(W, H) < settings["min_side"]:
        add("Image", "warn", "low_resolution", f"Shortest side is {min(W, H)} px (minimum {settings['min_side']})")
    if image["blur"] < settings["min_blur"]:
        add("Image", "warn", "blurry", f"Image looks blurry (sharpness {image['blur']:.0f}, minimum {settings['min_blur']:g})")
    if near_dups:
        add("Image", "warn", "near_duplicate", "Nearly identical to " + ", ".join(near_dups[:3]))

    regions, texts = ann["regions"], ann["texts"]
    by_id = {r["id"]: r for r in regions}
    if not regions and not any(t["kind"] == "negative" for t in texts):
        add("Geometry", "fail", "no_regions", "No regions drawn yet")
    for r in regions:
        name = r["label"].strip() or "Unlabelled region"
        x1, y1, x2, y2 = bounds(r)
        if r["label"].strip() and r["label"] not in classes:
            add("Class", "fail", "unknown_class", f"{name}: not one of this dataset's classes", r["id"])
        if x1 < -0.5 or y1 < -0.5 or x2 > W + 0.5 or y2 > H + 0.5:
            add("Geometry", "fail", "out_of_bounds", f"{name}: outside the image", r["id"])
        if r["type"] != "point" and min(x2 - x1, y2 - y1) < settings["min_box_side"]:
            add("Geometry", "fail", "tiny_region", f"{name}: smaller than {settings['min_box_side']} px", r["id"])
    unlabelled = [r["id"] for r in regions if not r["label"].strip()]
    if unlabelled:
        add("Class", "fail", "no_label", f"{len(unlabelled)} region(s) have no class", unlabelled[0])
    boxes = [r for r in regions if r["type"] != "point"]
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            if norm(a["label"]) == norm(b["label"]) and iou(bounds(a), bounds(b)) > settings["dup_region_iou"]:
                add("Geometry", "fail", "duplicate_region", f"{a['label'] or 'Region'}: drawn twice", b["id"])

    if not texts:
        add("Text", "fail", "no_text", "No grounded text yet")
    labels = [norm(r["label"]) for r in regions]
    used, seen = set(), {}
    for t in texts:
        text, kind = t["text"].strip(), t["kind"]
        short = text if len(text) <= 40 else text[:39] + "…"
        if not text:
            add("Text", "fail", "empty_text", f"Empty {kind} text", t["id"])
            continue
        linked = list(t["region_ids"]) if kind in ("referring", "qa") else []
        if kind == "caption":
            for link in t["links"]:
                linked += link["region_ids"]
                if not (0 <= link["start"] < link["end"] <= len(t["text"])) or not link["region_ids"]:
                    add("Text", "fail", "broken_link", f"“{short}”: a phrase link is broken", t["id"])
        if any(x not in by_id for x in linked):
            add("Text", "fail", "missing_region", f"“{short}”: linked to a deleted region", t["id"])
        used.update(linked)
        if kind != "negative" and not linked:
            add("Text", "fail", "not_grounded", f"“{short}”: not linked to any region", t["id"])
        if kind == "qa" and not t["answer"].strip():
            add("Text", "fail", "no_answer", f"“{short}”: has no answer", t["id"])
        # A text that names a class must cover every region of that class, and nothing else.
        named = class_named(text, classes)
        if named and kind == "negative" and norm(named) in labels:
            add("Text", "fail", "false_negative", f"“{short}”: marked absent, but a region has this class", t["id"])
        if named and kind == "referring" and linked:
            expected = {r["id"] for r in regions if norm(r["label"]) == norm(named)}
            if expected - set(linked):
                add("Text", "fail", "incomplete", f"“{short}”: links {len(expected & set(linked))} of {len(expected)}", t["id"])
            if set(linked) - expected:
                add("Text", "fail", "wrong_class", f"“{short}”: links a region of another class", t["id"])
        if kind == "qa" and re.match(r"how many\b", text, re.I) and t["answer"].strip().isdecimal() and linked:
            if int(t["answer"]) != len(set(linked)):
                add("Text", "fail", "count_mismatch", f"“{short}”: answer is {t['answer'].strip()}, but {len(set(linked))} region(s) are linked", t["id"])
        if kind in ("referring", "negative"):
            target = frozenset(linked)
            if norm(text) in seen:
                same = seen[norm(text)] == target
                add("Text", "warn" if same else "fail", "repeated_text" if same else "contradiction",
                    f"“{short}”: " + ("written twice" if same else "used for different targets"), t["id"])
            seen[norm(text)] = target
    unused = [r["id"] for r in regions if r["id"] not in used]
    if unused:
        add("Text", "warn", "unused_region", f"{len(unused)} region(s) not mentioned in any text", unused[0])
    return out


def score(checks):
    fails = sum(c["severity"] == "fail" for c in checks)
    return max(0, 100 - 25 * fails - 8 * (len(checks) - fails))
