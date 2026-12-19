#!/usr/bin/env python3
"""Turns Raye's violet into SlateOS slate grey, in every repository.

    python3 slate-tools/recolor.py [root]          (root: the SlateOS folder)

Text files: #RRGGBB, #RRGGBBAA (#AARRGGBB in QML), 0xRRGGBB, QColor(0x..,
0x.., 0x..) and rgb()/rgba() triples. Pictures (PNG/JPEG/WebP): every pixel
whose hue is violet/purple/magenta, with a soft edge so gradients stay smooth.
The rule is in slatecolor.py: same luminance, so contrast never changes.

Left alone on purpose:
  - colours that carry a meaning: the ANSI palette of the terminal, syntax
    highlighting, the other 23 accent swatches, colour-filter test strips,
    #FF00FF layout markers in Plasma SVGs, community role colours
  - upstream code that is not Raye's (Dolphin outside src/raye, third-party)
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import slatecolor as sc  # noqa: E402

ROOT = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.dirname(HERE)
SKIP_DIRS = {".git", "slate-tools", "node_modules", "__pycache__"}
TEXT_EXT = {".py", ".qml", ".js", ".mjs", ".ts", ".css", ".scss", ".html", ".htm", ".svg",
            ".json", ".cpp", ".h", ".hpp", ".c", ".rs", ".sh", ".qss", ".desc", ".txt",
            ".theme", ".colors", ".colorscheme", ".conf", ".ini", ".md", ".in", ".inc",
            ".script", ".sql", ".patch", ".config", ".toml", ".yml", ".yaml", ".xml",
            ".kvconfig", ".svgz", ".rc", ".ui", ".desktop", ".plymouth", ".jsx", ".tsx",
            ".cmake", ".po", ".pot", ""}
IMG_EXT = {".png", ".jpg", ".jpeg", ".webp"}

# whole files kept as they are (relative to ROOT)
KEEP_FILES = {
    "settings/src/backends/appearance.cpp",        # 24 swatches: edited by hand
    "settings/src/qml/pages/accessibility/ColorFiltersPage.qml",  # colour test strip
    "settings/tests/test_palette_colors.sh",
}
# colours kept wherever they are
KEEP_COLOURS = {"FF00FF"}
KEEP_COLOURS_IN = {"community/": {"A855F7", "EC4899", "0000FF"}}


def upstream(rel):
    """True for code that is not Raye's own and keeps its colours."""
    if rel.startswith("files/"):
        return "raye" not in rel.lower()
    if rel.startswith(("wine/third-party/", "kernel/upstream/", "archive/src/formats/")):
        return True     # archive formats: codec IDs and byte tables, not colours
    if rel.endswith("power/tests/test_power_tune.py"):
        return True     # PCI class codes
    return False


HEX6 = re.compile(r"(?<![0-9A-Za-z&])#([0-9A-Fa-f]{6})([0-9A-Fa-f]{2})?(?![0-9A-Za-z])")
HEX0X = re.compile(r"\b0x([0-9A-Fa-f]{6})\b")
QTRIPLE = re.compile(r"\b0x([0-9A-Fa-f]{2})(\s*,\s*)0x([0-9A-Fa-f]{2})(\s*,\s*)0x([0-9A-Fa-f]{2})\b")
# KDE writes colours as r,g,b(,a) after a colour key: kdeglobals, .colors, tests
KDEKEY = re.compile(r"(?:(?<=\\n)|\b)((?:Color|Background\w*|Foreground\w*|Decoration\w*|AccentColor|Highlight\w*|\w+Color)=)"
                    r"(\d{1,3}),(\d{1,3}),(\d{1,3})(?![\d.])")
# colour tuples in the Python that draws the pictures (art/, tools/)
PYTUPLE = re.compile(r"\((\d{1,3}),(\s*)(\d{1,3}),(\s*)(\d{1,3})(?=\s*[,)])")
RGBFN = re.compile(r"\b(rgba?\(\s*)(\d{1,3})(\s*,\s*)(\d{1,3})(\s*,\s*)(\d{1,3})")


def convert_text(s, rel):
    keep = set(KEEP_COLOURS)
    for prefix, cols in KEEP_COLOURS_IN.items():
        if rel.startswith(prefix):
            keep |= cols
    qml = rel.endswith(".qml")

    def conv6(h):
        if h.upper() in keep:
            return h
        return sc.hexconv(h)

    def hex6(m):
        a, b = m.group(1), m.group(2)
        if b is None:
            return "#" + conv6(a)
        if qml:      # #AARRGGBB
            full = a + b
            return "#" + full[:2] + conv6(full[2:])
        return "#" + conv6(a) + b

    def hex0x(m):
        return "0x" + conv6(m.group(1))

    def qtriple(m):
        h = m.group(1) + m.group(3) + m.group(5)
        n = conv6(h)
        if n == h:
            return m.group(0)
        lo = m.group(1).islower()
        f = (lambda x: x.lower()) if lo else (lambda x: x)
        return "0x%s%s0x%s%s0x%s" % (f(n[0:2]), m.group(2), f(n[2:4]), m.group(4), f(n[4:6]))

    def rgbfn(m):
        vals = [int(m.group(i)) for i in (2, 4, 6)]
        if max(vals) > 255:
            return m.group(0)
        h = "%02X%02X%02X" % tuple(vals)
        if h in keep:
            return m.group(0)
        r, g, b = sc.convert(tuple(vals))
        return "%s%d%s%d%s%d" % (m.group(1), r, m.group(3), g, m.group(5), b)

    def kdekey(m):
        vals = [int(m.group(i)) for i in (2, 3, 4)]
        if max(vals) > 255:
            return m.group(0)
        r, g, b = sc.convert(tuple(vals))
        return "%s%d,%d,%d" % (m.group(1), r, g, b)

    def pytuple(m):
        vals = [int(m.group(i)) for i in (1, 3, 5)]
        if max(vals) > 255 or not sc.is_violet(tuple(vals)):
            return m.group(0)
        r, g, b = sc.convert(tuple(vals))
        return "(%d,%s%d,%s%d" % (r, m.group(2), g, m.group(4), b)

    art_py = rel.endswith(".py") and ("/art/" in rel or "/tools/" in rel)

    def all_(t):
        t = KDEKEY.sub(kdekey, t)
        if art_py:
            t = PYTUPLE.sub(pytuple, t)
        t = HEX6.sub(hex6, t)
        t = HEX0X.sub(hex0x, t)
        t = QTRIPLE.sub(qtriple, t)
        t = RGBFN.sub(rgbfn, t)
        return t

    # the token file: everything but the terminal palette
    if rel.endswith("tokens/raye-tokens.json"):
        i = s.index('"terminal"')
        depth, j = 0, s.index("{", i)
        for k in range(j, len(s)):
            depth += {"{": 1, "}": -1}.get(s[k], 0)
            if depth == 0:
                break
        return all_(s[:i]) + s[i:k + 1] + all_(s[k + 1:])
    # Kate editor themes: the editor's own colours, not the syntax styles
    if "/colors/editor/" in rel and rel.endswith(".theme"):
        i = s.find('"text-styles"')
        return all_(s[:i]) + s[i:] if i >= 0 else all_(s)
    # terminal colour schemes keep ANSI magenta (regenerated from tokens anyway)
    if rel.endswith(".colorscheme"):
        return s
    return all_(s)


def convert_image(path):
    import numpy as np
    from PIL import Image
    im = Image.open(path)
    mode = im.mode
    if mode in ("P", "LA", "L", "1", "I", "I;16", "F", "CMYK"):
        if mode in ("L", "LA", "1", "I", "I;16", "F"):
            return False                     # already grey
        im = im.convert("RGBA")
    rgba = im.convert("RGBA")
    a = np.asarray(rgba).astype(np.float64)
    rgb = a[..., :3] / 255.0
    mx, mn = rgb.max(-1), rgb.min(-1)
    d = mx - mn
    l = (mx + mn) / 2
    s = np.where(d == 0, 0, d / np.maximum(1e-9, 1 - np.abs(2 * l - 1)))
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    with np.errstate(divide="ignore", invalid="ignore"):
        h = np.where(mx == r, ((g - b) / d) % 6, np.where(mx == g, (b - r) / d + 2, (r - g) / d + 4)) / 6
    h = np.nan_to_num(h)
    lo, hi, fe = sc.HUE_LO, sc.HUE_HI, sc.FEATHER
    dist = np.where((h >= lo) & (h <= hi), 0, np.minimum(np.abs(h - lo), np.abs(h - hi)))
    w = np.clip(1 - dist / fe, 0, 1) * np.clip((s - 0.03) / 0.12, 0, 1) * (d > 0.004)
    if w.max() == 0:
        return False
    lin = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    Y = lin @ np.array([0.2126, 0.7152, 0.0722])
    # slate tint with luminance 1: the logo's cool grey direction
    tint = np.array([0.955, 0.985, 1.075])
    tint = tint / (tint @ np.array([0.2126, 0.7152, 0.0722]))
    amount = np.clip(s / 0.6, 0, 1)[..., None]
    t = 1 + (tint - 1) * amount * 0.9
    target = np.clip(Y[..., None] * t, 0, 1)
    out_lin = lin * (1 - w[..., None]) + target * w[..., None]
    out = np.where(out_lin <= 0.0031308, out_lin * 12.92, 1.055 * np.power(out_lin, 1 / 2.4) - 0.055)
    a[..., :3] = np.clip(out * 255 + 0.5, 0, 255)
    res = Image.fromarray(a.astype(np.uint8), "RGBA")
    ext = os.path.splitext(path)[1].lower()
    if ext in (".jpg", ".jpeg"):
        res.convert("RGB").save(path, quality=92, subsampling=0, optimize=True)
    elif rgba.getextrema()[3] == (255, 255) and mode != "RGBA":
        res.convert("RGB").save(path, optimize=True)
    else:
        res.save(path, optimize=True)
    return True


def main():
    nt = ni = 0
    for dp, dn, fn in os.walk(ROOT):
        dn[:] = [d for d in dn if d not in SKIP_DIRS and not d.startswith(".venv")]
        for f in fn:
            p = os.path.join(dp, f)
            rel = os.path.relpath(p, ROOT)
            if os.path.islink(p) or rel in KEEP_FILES or upstream(rel):
                continue
            ext = os.path.splitext(f)[1].lower()
            if ext in IMG_EXT:
                try:
                    if convert_image(p):
                        ni += 1
                except Exception as e:  # noqa: BLE001
                    print("image skipped:", rel, e)
                continue
            if ext not in TEXT_EXT and not f.endswith((".theme", ".colors")):
                continue
            try:
                with open(p, encoding="utf-8") as fh:
                    s = fh.read()
            except (UnicodeDecodeError, OSError):
                continue
            n = convert_text(s, rel)
            if n != s:
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write(n)
                nt += 1
    print("recoloured %d text files, %d pictures" % (nt, ni))


if __name__ == "__main__":
    main()
