#!/usr/bin/env python3
"""Renames Raye Linux to SlateOS in every repository: file contents, file
and folder names, symlink targets.

    python3 slate-tools/rebrand.py [root]

Left as they are, because the licences require it or because they are not
the brand:
  - copyright and authorship: SPDX-FileCopyrightText lines, comment-header
    "Copyright ..." lines, LICENSE/COPYING files, debian/copyright
    "Copyright:" fields, the "-- name <mail>  date" lines of debian/changelog
  - the pseudonym of Raye's author (techoraye) and words that merely contain
    "raye": grayed, prayer, betrayed, trayer (a Debian package), ...
  - the git history
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.dirname(HERE)

DOMAIN = "slateos.invalid"          # change later with slate-tools/set-domain.sh
GITHUB_ORG = "Slate-Inside"

SKIP_DIRS = {".git", "slate-tools", "node_modules", "__pycache__"}

# ordered: the longer, more specific forms first
RULES = [
    (r"git\.rayelinux\.com/Raye-Linux", "github.com/" + GITHUB_ORG),
    (r"discord\.gg/rayelinux", "www." + DOMAIN + "/discord"),
    (r"rayelinux\.com", DOMAIN),
    # the domain written inside a regular expression: rayelinux\.com, rayelinux\\.com
    (r"rayelinux\\\\\.com", DOMAIN.replace(".", "\\\\.")),
    (r"rayelinux\\\.com", DOMAIN.replace(".", "\\.")),
    (r"github\.com/Raye-Linux", "github.com/" + GITHUB_ORG),
    (r"codeberg\.org/Raye-Linux", "codeberg.org/" + GITHUB_ORG),
    (r"gitlab\.com/raye-linux", "gitlab.com/" + GITHUB_ORG.lower()),
    (r"Raye-Linux", GITHUB_ORG),
    (r"Raye Linux", "SlateOS"),
    (r"Raye linux", "SlateOS"),
    (r"RAYE LINUX", "SLATEOS"),
    (r"RayeLinux", "SlateOS"),
    (r"Rayelinux", "Slateos"),
    (r"rayelinux", "slateos"),
    # the org's GitHub Pages host, also where it is written as a regex
    (r"raye-linux(\\?\.github\\?\.(io|example))", GITHUB_ORG.lower() + r"\1"),
    (r"raye-linux", "slateos"),
    (r"raye_linux", "slateos"),
    (r"RAYE_LINUX", "SLATEOS"),
    (r"Raye", "Slate"),
    (r"raye", "slate"),
    (r"RAYE", "SLATE"),
]
RX = re.compile("|".join("(%s)" % r for r, _ in RULES))
REPL = [n for _, n in RULES]

# words that contain the letters but are not the brand
PROTECT = re.compile(r"(?i:techoraye\w*)|[Gg]rayed|[Pp]rayer|[Bb]etrayed|[Pp]ortrayed|[Ss]prayed"
                     r"|[Ss]trayed|[Aa]rrayed|[Ff]rayed|\btrayer\b|[Tt]rayendo|[Ee]xtrayendo")

COPYRIGHT_LINE = re.compile(
    r"SPDX-FileCopyrightText|^\s*(#|//|/?\*|--|;|%|<!--|\")?\s*Copyright\b(?!.*(i18n|tr\(|QString))"
    r"|^Copyright:|^\s{2,}\d{4}(-\d{4})?,? .*(Raye|raye)|^ -- .+<.+>\s+\w{3}, ")
KEEP_WHOLE = re.compile(r"(^|/)(LICENSE|LICENCE|COPYING)[^/]*$|(^|/)LICENSES/")


def sub(text):
    def one(m):
        return REPL[m.lastindex - 1]

    out, pos = [], 0
    for pm in PROTECT.finditer(text):
        out.append(RX.sub(one, text[pos:pm.start()]))
        out.append(pm.group(0))
        pos = pm.end()
    out.append(RX.sub(one, text[pos:]))
    return "".join(out)


def convert(text, rel):
    if KEEP_WHOLE.search(rel):
        return text
    copyright_file = rel.endswith("debian/copyright")
    lines = text.split("\n")
    in_field = False
    for i, line in enumerate(lines):
        if copyright_file:
            if line.startswith("Copyright:"):
                in_field = True
            elif not line.startswith((" ", "\t")):
                in_field = False
            if in_field:
                continue
        if COPYRIGHT_LINE.search(line):
            continue
        lines[i] = sub(line)
    return "\n".join(lines)


def is_text(data):
    if b"\0" in data[:8192]:
        return False
    try:
        data.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def main():
    changed, binaries = 0, []
    for dp, dn, fn in os.walk(ROOT):
        dn[:] = [d for d in dn if d not in SKIP_DIRS]
        # a symlink to a folder is listed with the folders
        for d in dn:
            p = os.path.join(dp, d)
            if os.path.islink(p):
                t = os.readlink(p)
                if sub(t) != t:
                    os.unlink(p)
                    os.symlink(sub(t), p)
        for f in fn:
            p = os.path.join(dp, f)
            rel = os.path.relpath(p, ROOT)
            if os.path.islink(p):
                t = os.readlink(p)
                n = sub(t)
                if n != t:
                    os.unlink(p)
                    os.symlink(n, p)
                continue
            with open(p, "rb") as fh:
                data = fh.read()
            if not re.search(rb"(?i)raye", data):
                continue
            if not is_text(data):
                if re.search(rb"Raye|raye|RAYE", data):
                    binaries.append(rel)
                continue
            s = data.decode("utf-8")
            n = convert(s, rel)
            if n != s:
                with open(p, "w", encoding="utf-8", newline="") as fh:
                    fh.write(n)
                changed += 1
    # rename paths, deepest first
    renamed = 0
    for dp, dn, fn in os.walk(ROOT, topdown=False):
        if any(part in SKIP_DIRS for part in os.path.relpath(dp, ROOT).split(os.sep)):
            continue
        for name in fn + dn:
            if name in SKIP_DIRS:
                continue
            new = sub(name)
            if new != name:
                src, dst = os.path.join(dp, name), os.path.join(dp, new)
                if os.path.lexists(dst):
                    print("NOT renamed, target exists:", os.path.relpath(src, ROOT))
                    continue
                os.rename(src, dst)
                renamed += 1
    print("rewrote %d files, renamed %d paths" % (changed, renamed))
    if binaries:
        print("binary files that still contain the old name (%d):" % len(binaries))
        for b in binaries:
            print("  " + b)


if __name__ == "__main__":
    main()
