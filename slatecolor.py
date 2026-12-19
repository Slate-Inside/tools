"""The one colour rule of the SlateOS fork.

Every violet/purple/magenta of Raye Linux becomes a slate grey with the
SAME WCAG relative luminance, so every contrast ratio the original design
was tuned for (and its tests check) is unchanged. Strong violets end up a
cool slate grey; Raye's faintly violet-tinted neutrals become neutral greys
with only a trace of slate.
"""
import colorsys

SLATE_HUE = 222 / 360      # the cool grey of the SlateOS logo
MAX_SAT = 0.075            # HLS saturation a fully saturated violet ends at
HUE_LO, HUE_HI = 238 / 360, 335 / 360   # what counts as violet/purple/magenta
FEATHER = 10 / 360         # soft edge of that band, for pictures


def _lin(v):
    v /= 255
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4


def luminance(rgb):
    r, g, b = (_lin(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def band_weight(h, feather=0.0):
    if HUE_LO <= h <= HUE_HI:
        return 1.0
    if feather:
        d = min(abs(h - HUE_LO), abs(h - HUE_HI))
        return max(0.0, 1 - d / feather)
    return 0.0


def slate_of(rgb):
    """The slate grey with the luminance of rgb (0..255 ints)."""
    r, g, b = (c / 255 for c in rgb)
    _, _, s = colorsys.rgb_to_hls(r, g, b)
    sat = MAX_SAT * min(1.0, s / 0.6)
    want = luminance(rgb)
    lo, hi = 0.0, 1.0
    for _ in range(40):
        mid = (lo + hi) / 2
        c = colorsys.hls_to_rgb(SLATE_HUE, mid, sat)
        if luminance(tuple(x * 255 for x in c)) < want:
            lo = mid
        else:
            hi = mid
    c = colorsys.hls_to_rgb(SLATE_HUE, (lo + hi) / 2, sat)
    return tuple(max(0, min(255, round(x * 255))) for x in c)


def is_violet(rgb, min_sat=0.03):
    r, g, b = (c / 255 for c in rgb)
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    return band_weight(h) > 0 and s >= min_sat and 0.015 < l < 0.985


def convert(rgb):
    return slate_of(rgb) if is_violet(rgb) else tuple(rgb)


def hexconv(h):
    """'7B3CFF' -> converted hex in the same case style."""
    rgb = tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    out = "%02X%02X%02X" % convert(rgb)
    return out.lower() if h.islower() else out
