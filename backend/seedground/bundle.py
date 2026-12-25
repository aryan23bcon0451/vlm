"""Zips a whole dataset for people to look at: every photo, labelled copies with a colour key, and spreadsheets."""
import csv
import io
import json
import re
import zipfile

from PIL import Image, ImageDraw, ImageFont

from .classes import GROUP_STYLE
from .db import image_path
from .quality import bounds

STATUS = {"todo": "To annotate", "in_review": "In review", "needs_fix": "Needs fix", "gold": "Gold"}


def _font(size):
    for name in ("segoeui.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    return ImageFont.load_default(size)


def _key(classes, numbers, size, title, everything=False):
    """Draws the colour key. `numbers` maps a class name to its region numbers."""
    font, small = _font(size), _font(round(size * 0.85))
    pad, line, width = size, round(size * 1.45), size * 24
    rows = [(title, font, "#101828", None, 0)]
    for group, style in GROUP_STYLE.items():
        names = [c["name"] for c in classes if c["group"] == group] if group else [""] if "" in numbers else []
        shown = [n for n in names if everything or n in numbers]
        if not shown and not everything:
            continue
        rows.append(("", small, "", None, 0))
        rows.append((f"{style['color_name']} = {style['title']}", font, "#101828", style["color"], 0))
        texts = [style["meaning"]]
        for n in shown:
            if n and everything:
                texts.append(f"• {n}")
            elif n:
                texts.append(f"• {n} ({len(numbers[n])}): no. {', '.join(map(str, numbers[n]))}")
            elif numbers.get(n):
                texts.append(f"{len(numbers[n])}: no. {', '.join(map(str, numbers[n]))}")
        for text in texts:
            current = ""
            for word in text.split(" "):
                if current and small.getlength(f"{current} {word}") > width - 2 * pad - size * 1.6:
                    rows.append((current, small, "#475467", None, 1))
                    current = "   " + word
                else:
                    current = f"{current} {word}" if current else word
            rows.append((current, small, "#475467", None, 1))
    im = Image.new("RGB", (width, 2 * pad + line * len(rows)), "white")
    d = ImageDraw.Draw(im)
    for i, (text, f, fill, swatch, indent) in enumerate(rows):
        y = pad + i * line
        if swatch:
            d.rounded_rectangle([pad, y + size * 0.15, pad + size, y + size * 1.15], size // 5, fill=swatch)
        if text:
            d.text((pad + (size * 1.6 if swatch or indent else 0), y), text, font=f, fill=fill)
    return im


def draw_labelled(img, regions, classes, title):
    """Copy of the photo with numbered outlines in group colours, and the key beside it."""
    img = img.convert("RGB")
    if max(img.size) < 1200:  # small photos would leave no room for readable numbers
        k = 1200 / max(img.size)
        img = img.resize((round(img.width * k), round(img.height * k)), Image.Resampling.LANCZOS)
    else:
        k = 1.0
    d = ImageDraw.Draw(img)
    unit = max(img.size)
    stroke, size = max(2, round(unit / 450)), max(14, round(unit / 75))
    font = _font(size)
    group = {c["name"]: c["group"] for c in classes}
    numbers = {}
    for n, r in enumerate(regions, 1):
        color = GROUP_STYLE[group.get(r["label"], "")]["color"]
        numbers.setdefault(r["label"] if r["label"] in group else "", []).append(n)
        pts = [c * k for c in r["coords"]]
        x1, y1, x2, y2 = (v * k for v in bounds(r))
        if r["type"] == "box":
            d.rectangle([x1, y1, x2, y2], outline=color, width=stroke)
        elif r["type"] == "polygon":
            d.line(pts + pts[:4], fill=color, width=stroke, joint="curve")
        else:
            d.ellipse([x1 - size / 3, y1 - size / 3, x1 + size / 3, y1 + size / 3], fill=color, outline="white", width=2)
        w, h = font.getlength(str(n)) + size * 0.5, size * 1.25
        gap = size / 3 if r["type"] == "point" else 0
        tx = min(max(0, x1), img.width - w)
        ty = y1 - gap - h if y1 - gap >= h else min(y2 + gap, img.height - h)
        d.rectangle([tx, ty, tx + w, ty + h], fill=color)
        d.text((tx + w / 2, ty + h / 2), str(n), font=font, fill="white", anchor="mm")
    key = _key(classes, numbers, size, title)
    out = Image.new("RGB", (img.width + key.width, max(img.height, key.height)), "white")
    out.paste(img, (0, 0))
    out.paste(key, (img.width, 0))
    return out


def build(path, dataset, rows):
    classes = json.loads(dataset["classes"])
    group = {c["name"]: c["group"] for c in classes}
    images = [["photo", "original_name", "lot", "status", "seeds_outlined", "annotated_by", "reviewed_by", "source", "licence", "labelled_photo"]]
    labels = [["photo", "number", "class", "group", "colour", "shape", "x1", "y1", "x2", "y2"]]
    raw, missing = [], []

    def table(rows):
        out = io.StringIO()
        csv.writer(out, lineterminator="\r\n").writerows(rows)
        return "\ufeff" + out.getvalue()  # lets Excel recognise UTF-8

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for row in rows:
            ann = json.loads(row["annotation"])
            stem = re.sub(r"[^\w.-]+", "_", row["filename"].rsplit(".", 1)[0])[:80]
            name = f"{row['id']:04}_{stem}{row['ext']}"  # the id keeps two photos with the same name apart
            source = image_path(row)
            if not source.exists():
                missing.append(row["filename"])
                continue
            z.write(source, f"photos/{name}", zipfile.ZIP_STORED)
            labelled = ""
            if ann["regions"]:
                labelled = f"labelled/{name.rsplit('.', 1)[0]}.jpg"
                with Image.open(source) as img:
                    pic = draw_labelled(img, ann["regions"], classes, f"{row['filename']} ({STATUS[row['status']]})")
                buf = io.BytesIO()
                pic.save(buf, "JPEG", quality=90)
                z.writestr(labelled, buf.getvalue(), zipfile.ZIP_STORED)
            images.append([name, row["filename"], row["lot"], STATUS[row["status"]], len(ann["regions"]), row["annotated_by"],
                           row["reviewed_by"], row["source"], row["licence"], labelled])
            for n, r in enumerate(ann["regions"], 1):
                g = group.get(r["label"], "")
                labels.append([name, n, r["label"], GROUP_STYLE[g]["title"], GROUP_STYLE[g]["color_name"], r["type"],
                               *(round(v, 1) for v in bounds(r))])
            raw.append({"photo": name, "width": row["width"], "height": row["height"], "lot": row["lot"], "status": row["status"], **ann})
        buf = io.BytesIO()
        _key(classes, {}, 24, "What the colours mean", everything=True).save(buf, "PNG")
        z.writestr("colour-key.png", buf.getvalue())
        z.writestr("photos.csv", table(images))
        z.writestr("labels.csv", table(labels))
        z.writestr("annotations.json", json.dumps({"dataset": dataset["name"], "crop": dataset["crop"], "classes": classes, "images": raw},
                                                  indent=1, ensure_ascii=False))
        colours = "\r\n".join(f"  {s['color_name']:<7}{s['title']}: {s['meaning']}" for s in GROUP_STYLE.values())
        warning = f"\r\nMissing from the data folder and left out: {', '.join(missing)}\r\n" if missing else ""
        z.writestr("README.txt", "\ufeff" + f"""{dataset['name']}\r
\r
What the colours mean\r
{colours}\r
\r
labelled/         photos with coloured, numbered outlines and a key (only photos with outlines)\r
photos/           every original photo\r
colour-key.png    all classes and their colours\r
photos.csv        one row per photo\r
labels.csv        one row per outlined seed; "number" matches the labelled photo\r
annotations.json  all outlines and texts\r
{warning}\r
This contains the whole dataset, including unfinished and unreviewed photos.\r
For model training, use Export in SeedGround, which includes only approved Gold samples.\r
""")
