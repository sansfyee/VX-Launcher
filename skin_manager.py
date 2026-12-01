"""Skin importálása, előnézete és verzióhoz illő erőforráscsomag."""

import io
import json
import os
import re
import tempfile
import zipfile
from pathlib import Path

from PIL import Image

PACK = "OfflineLauncher-Skin.zip"
BASE = "assets/minecraft/textures/entity/"


def png(image):
    with io.BytesIO() as stream:
        image.save(stream, "PNG")
        return stream.getvalue()


def normalize(path):
    if path.stat().st_size > 2_000_000:
        raise ValueError("A skin fájl túl nagy.")
    with Image.open(path) as src:
        if src.format != "PNG" or src.size not in ((64, 32), (64, 64)):
            raise ValueError("64×64 vagy 64×32 képpontos PNG szükséges.")
        img = src.convert("RGBA")
    if img.height == 64:
        return png(img)
    full = Image.new("RGBA", (64, 64))
    full.paste(img, (0, 0))
    # Az ellentétes végtag hat lapját külön kell tükrözni.
    for sx, dx in ((0, 16), (40, 32)):
        for x, y, w, h, target in (
            (4, 0, 4, 4, 4),
            (8, 0, 4, 4, 8),
            (0, 4, 4, 12, 8),
            (4, 4, 4, 12, 4),
            (8, 4, 4, 12, 0),
            (12, 4, 4, 12, 12),
        ):
            face = img.crop((sx + x, 16 + y, sx + x + w, 16 + y + h))
            full.paste(
                face.transpose(Image.Transpose.FLIP_LEFT_RIGHT), (dx + target, 48 + y)
            )
    return png(full)


def stored_image(data):
    try:
        with Image.open(io.BytesIO(data)) as src:
            if src.format != "PNG" or src.size != (64, 64):
                raise ValueError("Érvénytelen tárolt skin.")
            return src.convert("RGBA")
    except Image.DecompressionBombError as exc:
        raise ValueError("Túl nagy tárolt skin.") from exc


def preview(data, model):
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QPixmap

    src = stored_image(data)
    arm = 3 if model == "slim" else 4
    out = Image.new("RGBA", (16, 32))
    for x, y, w, h, ox, oy, dx, dy in (
        (8, 8, 8, 8, 40, 8, 4, 0),
        (20, 20, 8, 12, 20, 36, 4, 8),
        (44, 20, arm, 12, 44, 36, 4 - arm, 8),
        (36, 52, arm, 12, 52, 52, 12, 8),
        (4, 20, 4, 12, 4, 36, 4, 20),
        (20, 52, 4, 12, 4, 52, 8, 20),
    ):
        for left, top in ((x, y), (ox, oy)):
            out.alpha_composite(src.crop((left, top, left + w, top + h)), (dx, dy))
    pix = QPixmap()
    pix.loadFromData(png(out), "PNG")
    return pix.scaledToHeight(192, Qt.TransformationMode.FastTransformation)


def arms(image, source, target):
    if source == target:
        return image
    result = image.copy()
    for left, top in ((40, 16), (40, 32), (32, 48), (48, 48)):
        result.paste((0, 0, 0, 0), (left, top, left + 16, top + 16))
        for sx, dx, y, sw, dw, h in (
            (4, 4, 0, source, target, 4),
            (4 + source, 4 + target, 0, source, target, 4),
            (0, 0, 4, 4, 4, 12),
            (4, 4, 4, source, target, 12),
            (4 + source, 4 + target, 4, 4, 4, 12),
            (8 + source, 8 + target, 4, source, target, 12),
        ):
            face = image.crop((left + sx, top + y, left + sx + sw, top + y + h))
            result.paste(
                face.resize((dw, h), Image.Resampling.NEAREST), (left + dx, top + y)
            )
    return result


def options(game, identifier):
    path = game / "options.txt"
    lines = path.read_text("utf-8").splitlines() if path.exists() else []
    key = "resourcePacks:"
    index = next((i for i, s in enumerate(lines) if s.startswith(key)), len(lines))
    packs = json.loads(lines[index][len(key) :]) if index < len(lines) else []
    if not isinstance(packs, list):
        raise ValueError("Az options.txt resourcePacks mezője sérült.")
    updated = [p for p in packs if p not in (PACK, "file/" + PACK)]
    if identifier:
        updated.append(identifier)
    if updated == packs:
        return
    lines[index : index + 1] = [key + json.dumps(updated, ensure_ascii=False)]
    with tempfile.NamedTemporaryFile(dir=game, delete=False) as tmp:
        tmp.write(("\n".join(lines) + "\n").encode())
    try:
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def activate(game, jar, profile):
    if not profile["skin"]:
        options(game, None)
        return ""
    try:
        image = stored_image(profile["skin"])
    except (OSError, ValueError, TypeError):
        options(game, None)
        return "A tárolt skin sérült. A játék az alapértelmezett skinnel indul."

    with zipfile.ZipFile(jar) as client:
        names = [
            n
            for n in client.namelist()
            if re.fullmatch(
                BASE + r"(?:steve|alex|player/(?:slim|wide)/[a-z_]+)\.png", n
            )
        ]
        if not names:
            options(game, None)
            return "Ez a kliens nem tartalmaz felülírható játékostextúrát."
        if "version.json" in client.namelist():
            fmt = json.loads(client.read("version.json"))["pack_version"]
        elif "pack.mcmeta" in client.namelist():
            fmt = json.loads(client.read("pack.mcmeta"))["pack"]["pack_format"]
        else:
            match = re.match(r"1\.(\d+)", jar.stem)
            minor = int(match[1]) if match else 8
            fmt = 4 if minor >= 13 else 3 if minor >= 11 else 2 if minor >= 9 else 1
        meta = {"description": "Helyi offline skin"}
        if isinstance(fmt, dict):
            major = (
                fmt["resource_major"] if "resource_major" in fmt else fmt["resource"]
            )
            minor = fmt.get("resource_minor", 0)
        else:
            major, minor = fmt, 0
        meta["pack_format"] = major
        if major >= 65:
            meta.update(min_format=[major, minor], max_format=[major, minor])
        packdir = game / "resourcepacks"
        packdir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=packdir, delete=False) as tmp:
            temp = Path(tmp.name)
        try:
            with zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED) as pack:
                pack.writestr("pack.mcmeta", json.dumps({"pack": meta}))
                for name in names:
                    narrow = "/slim/" in name or name == BASE + "alex.png"
                    target = arms(
                        image,
                        3 if profile["model"] == "slim" else 4,
                        3 if narrow else 4,
                    )
                    with Image.open(io.BytesIO(client.read(name))) as original:
                        if original.size == (64, 32):
                            target = target.crop((0, 0, 64, 32))
                    pack.writestr(name, png(target))
            os.replace(temp, packdir / PACK)
        finally:
            temp.unlink(missing_ok=True)
    options(game, ("file/" if major >= 4 else "") + PACK)
    return ""
