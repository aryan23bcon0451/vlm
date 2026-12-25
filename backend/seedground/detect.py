"""Finds seeds on a fairly plain background with classical image processing. It does not classify them."""
import cv2
import numpy as np

MAX_SIDE = 1600


def _background_distance(rgb):
    """Colour distance of every pixel from a smooth background, which may be unevenly lit."""
    lab = cv2.cvtColor(np.float32(rgb) / 255, cv2.COLOR_RGB2LAB)
    lab = cv2.GaussianBlur(lab, (0, 0), 1.2)
    lab[..., 0] *= 0.6  # shadows change lightness far more than colour
    h, w = lab.shape[:2]
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    x, y = x / w - 0.5, y / h - 0.5
    terms = np.stack([np.ones_like(x), x, y, x * y, x * x, y * y], -1)
    step = max(1, int((h * w / 12000) ** 0.5))
    T, L = terms[::step, ::step].reshape(-1, 6), lab[::step, ::step].reshape(-1, 3)
    # Start from the most common colour, then alternate between fitting a surface and dropping pixels far from it.
    bins = np.round(L / 6).astype(int)
    values, counts = np.unique(bins, axis=0, return_counts=True)
    dist = np.linalg.norm(L - values[counts.argmax()] * 6, axis=1)
    keep = dist <= max(12, np.percentile(dist, 25))
    for _ in range(8):
        coef = np.linalg.lstsq(T[keep], L[keep], rcond=None)[0]
        dist = np.linalg.norm(L - T @ coef, axis=1)
        keep = dist <= max(5, 3 * np.median(dist[keep]))
    noise = float(np.median(dist[keep]))
    base = terms @ np.float32(coef)
    diff = lab - base
    ratio = lab[..., 0] / np.maximum(base[..., 0], 1)
    # A shadow is darker than the background but has nearly the same colour.
    neutral = np.linalg.norm(diff[..., 1:], axis=2) < max(4, 3 * noise)
    return np.linalg.norm(diff, axis=2), noise, neutral & (ratio > 0.55) & (ratio < 1), neutral & (ratio <= 0.55), ratio > 1.15


def _split(mask, typical):
    """Separates touching seeds in one blob. Returns the blob unchanged when it looks like a single seed."""
    contour = max(cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0], key=cv2.contourArea)
    area, hull = cv2.contourArea(contour), cv2.contourArea(cv2.convexHull(contour))
    if area < 1.15 * typical or area > 0.93 * hull:
        return [mask]
    depth = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
    best = [mask]
    for level in (0.45, 0.55, 0.65, 0.75, 0.85):
        n, markers = cv2.connectedComponents(np.uint8(depth > level * depth.max()))
        if n <= 2:
            continue
        # Give every pixel to its nearest seed core, then drop fragments cut off from that core.
        away = [cv2.distanceTransform(np.uint8(markers != k), cv2.DIST_L2, 5) for k in range(1, n)]
        owner = np.argmin(away, axis=0) + 1
        parts = []
        for k in range(1, n):
            _, pieces = cv2.connectedComponents(np.uint8((owner == k) & (mask > 0)))
            parts.append(np.uint8(pieces == pieces[markers == k][0]))
        if len(parts) > len(best) and all(p.sum() > 0.15 * typical for p in parts):
            best = parts
    return best


def detect_seeds(rgb: np.ndarray, min_side: float):
    """Returns boxes [x1, y1, x2, y2] in pixels of `rgb`. Raises ValueError if the background is unsuitable."""
    H, W = rgb.shape[:2]
    scale = min(1.0, MAX_SIDE / max(H, W))
    small = cv2.resize(rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else rgb
    dist, noise, shadow, deep, bright = _background_distance(small)
    otsu, _ = cv2.threshold(np.uint8(np.clip(dist * 2, 0, 255)), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    mask = np.uint8(dist > max(8, 4 * noise, 0.6 * otsu / 2))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
    # Trim shadows from seeds, but keep objects that are shadow-coloured all over, such as grey stones.
    n, parts = cv2.connectedComponents(mask)
    size = np.maximum(1, np.bincount(parts.ravel(), minlength=n))
    solid = np.bincount(parts.ravel(), weights=(~shadow).ravel(), minlength=n) / size
    mask[shadow & (solid[parts] > 0.3)] = 0
    # Beside a seed lighter than the background, a very dark area is its shadow too. Dark spots inside the seed are kept,
    # because only the outline is used. For dark seeds the same area could be the seed itself.
    light = np.bincount(parts.ravel(), weights=bright.ravel(), minlength=n) / size
    mask[deep & (light[parts] > 0.4)] = 0
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
    unsuitable = ValueError("Seeds could not be told apart. The background is too busy, or the seeds are piled up. Draw them by hand.")
    if noise > 8 or mask.mean() > 0.5:
        raise unsuitable
    contours = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]
    h, w = mask.shape
    blobs = [(c, cv2.contourArea(c)) for c in contours]
    # Anything covering a fifth of the photo is a tray edge or a label, unless it lies clear of the border: then it is a close-up.
    def plausible(c, a):
        x, y, bw, bh = cv2.boundingRect(c)
        inside = x > 1 and y > 1 and x + bw < w - 1 and y + bh < h - 1
        return a < (0.45 if inside else 0.2) * h * w and min(bw, bh) >= max(4, min_side * scale)
    blobs = [(c, a) for c, a in blobs if plausible(c, a)]
    if not blobs:
        return []
    # Seeds are compact. Ragged shapes mean we picked up gaps or texture, for example in a full pile of seeds.
    if np.median([a / max(1, cv2.contourArea(cv2.convexHull(c))) for c, a in blobs]) < 0.8:
        raise unsuitable
    typical = float(np.median([a for _, a in blobs]))
    boxes = []
    for c, area in blobs:
        if area < 0.08 * typical:
            continue
        x, y, bw, bh = cv2.boundingRect(c)
        blob = np.zeros((bh + 2, bw + 2), np.uint8)
        cv2.drawContours(blob, [c], -1, 1, -1, offset=(1 - x, 1 - y))
        for part in _split(blob, typical):
            px, py, pw, ph = cv2.boundingRect(part)
            box = [(x + px - 1) / scale, (y + py - 1) / scale, (x + px - 1 + pw) / scale, (y + py - 1 + ph) / scale]
            box = [max(0, box[0]), max(0, box[1]), min(W, box[2]), min(H, box[3])]
            if min(box[2] - box[0], box[3] - box[1]) >= min_side:
                boxes.append([round(float(v), 1) for v in box])
    row = typical ** 0.5 / scale * 1.5  # number seeds roughly in reading order
    return sorted(boxes, key=lambda b: (int(b[1] // row), b[0]))
