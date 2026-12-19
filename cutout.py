#!/usr/bin/env python3
"""SlateOS.png (logo on black) -> transparent cut-out + its three layers.

    python3 slate-tools/cutout.py SlateOS.png out-dir

Writes out-dir/slate-logo-source.png (cropped to the ink, transparent) and
out-dir/layer-<0..2>.png (the top S plate, the middle plate, the bottom
plate, each on the full cropped canvas) plus layers.json with their boxes.
Edges: each soft pixel takes the colour of the nearest solid ink pixel and
the alpha that colour needs to give the pixel over black (exact unblend).
"""
import json
import os
import sys

import numpy as np
from PIL import Image
from scipy import ndimage as ndi

src, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
a = np.asarray(Image.open(src).convert("RGB")).astype(np.float64)
mx = a.max(-1)
SOLID = 26
EDGE = float(os.environ.get('SLATE_EDGE', 60))
solid = mx >= SOLID
# the plates' interior: 3 px in from every edge, so its colour is unblended
interior = ndi.binary_erosion(solid, iterations=3)
# colour of the nearest interior pixel, everywhere
_, (iy, ix) = ndi.distance_transform_edt(~interior, return_indices=True)
ink = a[iy, ix]
alpha = np.clip(mx / np.maximum(1, ink.max(-1)), 0, 1)
alpha[interior] = 1.0
alpha[mx <= 2] = 0
rgba = np.dstack([ink, alpha * 255]).round().clip(0, 255).astype(np.uint8)
# crop to the ink with a small margin
ys, xs = np.nonzero(alpha > 0.02)
m = 6
y0, y1, x0, x1 = ys.min() - m, ys.max() + m + 1, xs.min() - m, xs.max() + m + 1
crop = rgba[y0:y1, x0:x1]
Image.fromarray(crop, "RGBA").save(os.path.join(out, "slate-logo-source.png"), optimize=True)

# the layers: connected parts of the ink (soft edges join the nearest part)
# the plates shade smoothly; where one rests on another there is a sharp
# step in brightness. Cut the ink along strong steps, label the pieces.
c = interior[y0:y1, x0:x1]
lum = ndi.gaussian_filter(mx[y0:y1, x0:x1], 1.0)
grad = np.hypot(ndi.sobel(lum, 0), ndi.sobel(lum, 1))
cut = ndi.binary_dilation(grad > EDGE, iterations=1)
lab, n = ndi.label(c & ~cut)
sizes = ndi.sum(np.ones_like(lab), lab, range(1, n + 1))
keep = [i + 1 for i in np.argsort(sizes)[::-1][:3]]
cy = [ndi.center_of_mass(lab == k)[0] for k in keep]
keep = [k for _, k in sorted(zip(cy, keep))]            # top to bottom
_, (jy, jx) = ndi.distance_transform_edt(lab == 0, return_indices=True)
owner = lab[jy, jx]
boxes = []
for i, k in enumerate(keep):
    part = crop.copy()
    part[..., 3] = np.where(owner == k, part[..., 3], 0)
    pys, pxs = np.nonzero(part[..., 3] > 0)
    bx = [int(pxs.min()), int(pys.min()), int(pxs.max()) + 1, int(pys.max()) + 1]
    boxes.append(bx)
    Image.fromarray(part, "RGBA").save(os.path.join(out, "layer-%d.png" % i), optimize=True)
json.dump({"size": [int(crop.shape[1]), int(crop.shape[0])], "layers": boxes, "parts_found": int(n),
           "part_sizes": sorted([int(s) for s in sizes], reverse=True)[:6]},
          open(os.path.join(out, "layers.json"), "w"), indent=1)
print(open(os.path.join(out, "layers.json")).read())
