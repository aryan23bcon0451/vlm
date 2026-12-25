"""Draws simple wheat samples whose seed positions and classes are known exactly, for trying the app."""
import io
import random

from PIL import Image, ImageDraw, ImageFilter

S = 4  # draw large, then shrink for smooth edges


def draw_seed(name, rnd):
    """One seed on a transparent tile, long axis horizontal."""
    im = Image.new("RGBA", (110 * S, 70 * S))
    d = ImageDraw.Draw(im)

    def box(x1, y1, x2, y2):
        return [x1 * S, y1 * S, x2 * S, y2 * S]
    tan = rnd.choice([(214, 170, 104), (205, 158, 92), (222, 180, 118)])
    edge = tuple(c - 60 for c in tan)
    if name == "weed seed":
        d.ellipse(box(42, 24, 66, 47), fill=(38, 32, 30), outline=(15, 12, 12), width=S)
    elif name == "inert matter":
        pts = [(38, 30), (50, 18), (68, 22), (75, 38), (62, 50), (44, 47)]
        d.polygon([(x * S, y * S) for x, y in pts], fill=(142, 142, 146), outline=(85, 85, 90))
    else:
        half = 10 if name == "shrivelled seed" else 17
        if name == "shrivelled seed":
            tan, edge = (158, 112, 66), (95, 62, 34)
        if name == "sprouted seed":
            d.line([(82 * S, 35 * S), (94 * S, 26 * S), (103 * S, 28 * S)], fill=(240, 240, 214), width=5 * S)
        d.ellipse(box(20, 35 - half, 88, 35 + half), fill=tan, outline=edge, width=S)
        d.line([(28 * S, 35 * S), (80 * S, 35 * S)], fill=edge, width=2 * S)
        if name == "discoloured seed":
            d.pieslice(box(20, 18, 88, 52), 120, 240, fill=(74, 48, 34))
        if name == "mouldy seed":
            for _ in range(16):
                x, y = rnd.randint(34, 72), rnd.randint(24, 44)
                d.ellipse(box(x, y, x + 8, y + 6), fill=rnd.choice([(126, 146, 128), (168, 182, 168), (96, 116, 104)]))
        if name == "insect-damaged seed":
            d.ellipse(box(55, 23, 66, 33), fill=(35, 22, 14))
        if name == "cracked seed":
            d.line([(52 * S, 18 * S), (57 * S, 28 * S), (49 * S, 38 * S), (55 * S, 52 * S)], fill=(50, 28, 14), width=2 * S)
        if name == "broken seed":
            d.polygon([(x * S, y * S) for x, y in [(52, 0), (58, 22), (50, 34), (59, 46), (53, 70), (110, 70), (110, 0)]], fill=(0, 0, 0, 0))
    return im.rotate(rnd.uniform(0, 360), expand=True, resample=Image.Resampling.BICUBIC)


def scene(seed):
    rnd = random.Random(seed)
    W, H = 960, 640
    img = Image.new("RGB", (W, H), rnd.choice([(47, 92, 140), (40, 84, 128), (58, 100, 146)]))
    faults = ["broken seed", "cracked seed", "shrivelled seed", "discoloured seed", "mouldy seed",
              "insect-damaged seed", "sprouted seed", "weed seed", "inert matter"]
    names = ["healthy seed"] * 11 + rnd.choices(faults, k=7)
    rnd.shuffle(names)
    cells = [(c, r) for r in range(4) for c in range(6)]
    objects = []
    for name, (c, r) in zip(names, rnd.sample(cells, len(names))):
        tile = draw_seed(name, rnd)
        tile = tile.crop(tile.getbbox())
        tile = tile.resize((max(1, tile.width // S), max(1, tile.height // S)), Image.Resampling.LANCZOS)
        x = c * 158 + 10 + rnd.randint(0, max(1, 140 - tile.width))
        y = r * 156 + 10 + rnd.randint(0, max(1, 140 - tile.height))
        img.paste(tile, (x, y), tile)
        objects.append((name, [x, y, x + tile.width, y + tile.height]))
    return img, objects


def annotation(objects):
    regions = [{"id": f"r{i}", "type": "box", "label": n, "coords": c} for i, (n, c) in enumerate(objects)]
    texts = []

    def add(kind, text, ids=(), answer="", links=()):
        texts.append({"id": f"t{len(texts)}", "kind": kind, "text": text, "answer": answer, "region_ids": list(ids), "links": list(links)})
    present = sorted({n for n, _ in objects})
    for n in present:
        ids = [r["id"] for r in regions if r["label"] == n]
        plural = n + "s" if n.endswith("seed") else n
        add("referring", plural, ids)
        if n.endswith("seed"):
            add("qa", f"How many {plural} are there?", ids, str(len(ids)))
    add("negative", "other crop seeds")
    return {"regions": regions, "texts": texts}


def samples():
    """Yields (filename, png bytes, lot, annotation or None, target status)."""
    plan = ["gold", "gold", "gold", "in_review", "in_review", "needs_fix", "todo", "todo", "todo"]
    for i, status in enumerate(plan):
        img, objects = scene(i)
        if i == 8:
            img = img.filter(ImageFilter.GaussianBlur(9))
        buf = io.BytesIO()
        img.save(buf, "PNG")
        ann = annotation(objects) if status != "todo" else None
        if status == "needs_fix":
            next(t for t in ann["texts"] if t["text"] == "healthy seeds")["region_ids"].pop()
        yield f"wheat-{i + 1:02}.png", buf.getvalue(), f"LOT-{'ABC'[i % 3]}", ann, status
