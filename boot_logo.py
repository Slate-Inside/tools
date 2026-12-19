#!/usr/bin/env python3
"""The SlateOS logo in the boot animation (theme/plymouth/slate).

    python3 slate-tools/boot_logo.py <cutout-dir> [SlateOS-root]

<cutout-dir> is what slate-tools/cutout.py wrote: layer-0..2.png and
layers.json. Raye's animation turned four pieces of its triangle and the
nine letters of "RayeLinux", each on a curve measured from a video; the
curves (art/logo/animation.inc) are kept as they are. SlateOS has three
plates and the seven letters of "SlateOS": plate i rides piece i's curve,
letter j rides letter j's. Writes:

  logo-p<0-2>.png, logo-pw<0-2>.png   the plates, and in white (the sheen)
  logo-l<0-6>.png, logo-lw<0-6>.png   the letters, and in white
  glow.png, glow-tight.png            the halo, in slate
and the geometry between "# BEGIN ANIMATION" and the curves in
slate.script(.in), plus P_N / L_N so the script loops over the right count.
"""
import json
import os
import re
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage as ndi

CUT = sys.argv[1]
ROOT = os.path.abspath(sys.argv[2]) if len(sys.argv) > 2 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
THEME = os.path.join(ROOT, "theme")
OUT = os.path.join(THEME, "plymouth", "slate")
S = 1.35                                    # pieces are stored 1.35x their size (PIECE_SCALE)
WORD = "SlateOS"
FONT = "/usr/share/fonts/opentype/inter/InterDisplay-SemiBold.otf"
LETTER = (96, 97, 101)                      # the grey of Raye's wordmark
FIRST = (164, 166, 173)                     # the S: the logo's top plate
HALO = (120, 126, 140)                      # slate halo

# layout, in video pixels (the frame Raye's curves were measured in, 1080 wide)
CX = 539.0                                  # middle of the block, as before
TOP = 516.0                                 # top of the logo, as before
LOGO_W = 600.0                              # Raye's triangle was 622 wide
CAP = 92.0                                  # cap height of the wordmark
GAP = 96.0                                  # logo bottom to cap top


def save(arr, name):
    Image.fromarray(np.asarray(arr).astype(np.uint8), "RGBA").save(os.path.join(OUT, name), optimize=True)


def white_of(rgba):
    out = np.zeros_like(rgba)
    out[..., :3] = 255
    out[..., 3] = rgba[..., 3]
    return out


def main():
    info = json.load(open(os.path.join(CUT, "layers.json")))
    cw, ch = info["size"]
    k = LOGO_W / cw
    x_off = CX - cw * k / 2
    geo = {"k": k, "pieces": [], "letters": []}
    sil = np.zeros((int(ch * k) + 240, int(cw * k) + 240), np.float32)
    for i, box in enumerate(info["layers"]):
        im = Image.open(os.path.join(CUT, "layer-%d.png" % i)).convert("RGBA").crop(box)
        w, h = round(im.width * k), round(im.height * k)
        big = im.resize((round(w * S), round(h * S)), Image.LANCZOS)
        arr = np.asarray(big)
        save(arr, "logo-p%d.png" % i)
        save(white_of(arr), "logo-pw%d.png" % i)
        x, y = x_off + box[0] * k, TOP + box[1] * k
        geo["pieces"].append([x, y, w, h])
        al = np.asarray(im.resize((w, h), Image.LANCZOS).getchannel("A"), np.float32) / 255
        xx, yy = int(round(box[0] * k)) + 120, int(round(box[1] * k)) + 120
        sil[yy:yy + h, xx:xx + w] = np.maximum(sil[yy:yy + h, xx:xx + w], al)
    logo_bottom = TOP + ch * k

    # the wordmark, one picture per letter, laid out with the font's own advances
    probe = ImageFont.truetype(FONT, 200)
    cap_h = probe.getbbox("H")[3] - probe.getbbox("H")[1]
    size = 200 * CAP / cap_h
    font = ImageFont.truetype(FONT, round(size * 4))      # drawn 4x, scaled down
    adv = [font.getlength(WORD[:j + 1]) / 4 for j in range(len(WORD))]
    starts = [0.0] + adv[:-1]
    total = adv[-1]
    left = CX - total / 2
    asc, desc = font.getmetrics()
    cap_top_in_box = font.getbbox("H")[1] / 4
    box_top = logo_bottom + GAP - cap_top_in_box - 6
    for j, ch_ in enumerate(WORD):
        bb = font.getbbox(ch_)
        pad = 6
        wpx = int(np.ceil((bb[2]) / 4)) + 2 * pad
        hpx = int(np.ceil((asc + desc) / 4)) + 2 * pad
        canvas = Image.new("L", (wpx * 4, hpx * 4), 0)
        ImageDraw.Draw(canvas).text((pad * 4, pad * 4), ch_, font=font, fill=255)
        a = np.asarray(canvas.resize((wpx, hpx), Image.LANCZOS), np.float32)
        col = FIRST if j == 0 else LETTER
        arr = np.dstack([np.full(a.shape, col[0]), np.full(a.shape, col[1]), np.full(a.shape, col[2]), a])
        ys, xs = np.nonzero(a > 4)
        y0, y1 = max(0, ys.min() - 3), min(hpx, ys.max() + 4)
        x0, x1 = max(0, xs.min() - 3), min(wpx, xs.max() + 4)
        arr = arr[y0:y1, x0:x1]
        save(arr, "logo-l%d.png" % j)
        save(white_of(arr), "logo-lw%d.png" % j)
        gx = left + starts[j] - pad + x0
        gy = box_top + y0
        geo["letters"].append([int(round(gx)), int(round(gy)), arr.shape[1], arr.shape[0]])

    # the halo behind the logo, and the tight glow around the plates
    N = 512
    yy, xx = np.mgrid[0:N, 0:N]
    r = np.hypot(xx - N / 2 + 0.5, yy - N / 2 + 0.5) / (N / 2)
    alpha = np.exp(-(r / 0.5) ** 2) * np.clip(1.2 - r, 0, 1)
    save(np.dstack([np.full((N, N), HALO[0]), np.full((N, N), HALO[1]), np.full((N, N), HALO[2]), alpha * 255]),
         "glow.png")
    tight = np.clip(ndi.gaussian_filter(sil, 16) * 1.1 + ndi.gaussian_filter(sil, 48) * 0.5, 0, 1)
    ys_, xs_ = np.where(tight > 0.004)
    tx0, ty0, tx1, ty1 = xs_.min(), ys_.min(), xs_.max() + 1, ys_.max() + 1
    tight = tight[ty0:ty1, tx0:tx1]
    save(np.dstack([np.full(tight.shape, HALO[0]), np.full(tight.shape, HALO[1]), np.full(tight.shape, HALO[2]),
                    tight * 255]), "glow-tight.png")
    geo["tight"] = [float(x_off + tx0 - 120), float(TOP + ty0 - 120), int(tx1 - tx0), int(ty1 - ty0)]

    # what the block covers at rest
    xs0 = [g[0] for g in geo["pieces"]] + [g[0] for g in geo["letters"]]
    ys0 = [g[1] for g in geo["pieces"]] + [g[1] for g in geo["letters"]]
    xs1 = [g[0] + g[2] for g in geo["pieces"]] + [g[0] + g[2] for g in geo["letters"]]
    ys1 = [g[1] + g[3] for g in geo["pieces"]] + [g[1] + g[3] for g in geo["letters"]]
    lines = ["P_N = %d;" % len(geo["pieces"]), "L_N = %d;" % len(geo["letters"])]
    for i, (x, y, w, h) in enumerate(geo["pieces"]):
        lines.append("P_X[%d] = %.1f; P_Y[%d] = %.1f; P_W[%d] = %d; P_H[%d] = %d;" % (i, x, i, y, i, w, i, h))
    for j, (x, y, w, h) in enumerate(geo["letters"]):
        lines.append("L_X[%d] = %d; L_Y[%d] = %d; L_W[%d] = %d; L_H[%d] = %d;" % (j, x, j, y, j, w, j, h))
    lines.append("BLOCK_H = %.1f;" % (max(ys1) - min(ys0)))
    lines.append("BLOCK_CX = %.1f;" % ((min(xs0) + max(xs1)) / 2))
    lines.append("BLOCK_CY = %.1f;" % ((min(ys0) + max(ys1)) / 2))
    lines.append("TG_X = %.1f; TG_Y = %.1f; TG_W = %d; TG_H = %d;" % tuple(geo["tight"]))
    inc = open(os.path.join(THEME, "art", "logo", "animation.inc")).read()
    block = "# BEGIN ANIMATION\n" + "\n".join(lines) + "\n" + inc + "# END ANIMATION"
    for name in ("slate.script.in", "slate.script"):
        path = os.path.join(OUT, name)
        text = open(path).read()
        a, b = text.index("# BEGIN ANIMATION"), text.index("# END ANIMATION") + len("# END ANIMATION")
        text = text[:a] + block + text[b:]
        text = re.sub(r"for \(i = 0; i < 4; i\+\+\)", "for (i = 0; i < P_N; i++)", text)
        text = re.sub(r"for \(j = 0; j < 9; j\+\+\)", "for (j = 0; j < L_N; j++)", text)
        text = text.replace('# The cut triangle (four pieces), the halo behind it and the letters of\n# "Slate Linux"',
                            '# The three plates of the SlateOS logo, the halo behind it and the letters of\n# "SlateOS"')
        open(path, "w").write(text)
    # Raye had a fourth piece and two more letters
    for name in ("logo-p3.png", "logo-pw3.png", "logo-l7.png", "logo-lw7.png", "logo-l8.png", "logo-lw8.png"):
        p = os.path.join(OUT, name)
        if os.path.exists(p):
            os.remove(p)
    geo["origin"] = "video pixels, 1080x1920 frame of the curves"
    json.dump(geo, open(os.path.join(THEME, "art", "logo", "geometry.json"), "w"), indent=1)
    print(json.dumps(geo["pieces"]), json.dumps(geo["letters"]))


if __name__ == "__main__":
    main()
