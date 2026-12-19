#!/usr/bin/env python3
"""Puts the SlateOS logo where a picture of Raye's logo was, at the same
place and size: PNG files, and PNGs embedded in SVG (data:image/png;base64).

    python3 slate-tools/replace_logo.py <logo-cutout.png> <file>...

The old picture's ink box (alpha > 8) is measured, and the new logo is
fitted into that box, centred, keeping its own proportions.
"""
import base64
import io
import re
import sys

from PIL import Image

logo = Image.open(sys.argv[1]).convert("RGBA")
logo = logo.crop(logo.getchannel("A").point(lambda a: 255 if a > 8 else 0).getbbox())


def redo(old):
    old = old.convert("RGBA")
    bb = old.getchannel("A").point(lambda a: 255 if a > 8 else 0).getbbox() or (0, 0) + old.size
    bw, bh = bb[2] - bb[0], bb[3] - bb[1]
    k = min(bw / logo.width, bh / logo.height)
    im = logo.resize((max(1, round(logo.width * k)), max(1, round(logo.height * k))), Image.LANCZOS)
    out = Image.new("RGBA", old.size, (0, 0, 0, 0))
    out.alpha_composite(im, (bb[0] + (bw - im.width) // 2, bb[1] + (bh - im.height) // 2))
    return out


for path in sys.argv[2:]:
    if path.lower().endswith((".png", ".webp", ".jpg", ".jpeg")):
        old = Image.open(path)
        new = redo(old)
        if path.lower().endswith((".jpg", ".jpeg")):
            bg = Image.new("RGBA", new.size, (255, 255, 255, 255)); bg.alpha_composite(new); new = bg.convert("RGB")
        new.save(path, **({"lossless": True} if path.lower().endswith(".webp") else {"optimize": True}))
        print("pic ", path)
        continue
    text = open(path, encoding="utf-8").read()

    def sub(m):
        im = redo(Image.open(io.BytesIO(base64.b64decode(m.group(1)))))
        buf = io.BytesIO()
        im.save(buf, "PNG", optimize=True)
        return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")

    new, n = re.subn(r"data:image/png;base64,([A-Za-z0-9+/=]+)", sub, text)
    open(path, "w", encoding="utf-8").write(new)
    print("svg ", n, path)
