#!/usr/bin/env python3
"""Finds code that cut a renamed string by counting its characters.

    python3 slate-tools/find_offsets.py <repo>...   (changes must be staged)

"raye" -> "slate" is one letter longer, "rayelinux" -> "slateos" two
shorter: s[5:] after startswith("raye:") now cuts one letter too few. For
every quoted string a change renamed, lists nearby slicing by its old length.
"""
import re
import subprocess
import sys

LIT = re.compile(r"""(["'])((?:(?!\1).)*?(?:raye|Raye|RAYE)(?:(?!\1).)*?)\1""")


def slicing(n):
    n = str(n)
    return re.compile(
        r"(\[\s*%s\s*:|\[\s*%s\s*\.\.|SubString\(\s*%s\b|CharAt\(\s*%s\b|\.mid\(\s*%s\b|substr(?:ing)?\(\s*%s\b"
        r"|\.slice\(\s*%s\b|\.remove\(\s*0\s*,\s*%s\b|\.left\(\s*%s\b|\.chop\(\s*%s\b|cut -c\s*%s|:%s\}|\[%s\]"
        r"|\bat\(\s*%s\b|len\s*\(.*?\)\s*[<>=!]=?\s*%s\b|[Ll]ength\(?\)?\s*[<>=!]=?\s*%s\b|\+\s*%s\b(?!\.))"
        % ((n,) * 17))


for repo in sys.argv[1:]:
    diff = subprocess.run(["git", "-C", repo, "diff", "--cached", "-M", "-U5", "--no-color"],
                          capture_output=True, text=True, errors="replace").stdout
    for hunk in re.split(r"\n(?=@@ )", diff):
        lines = hunk.split("\n")
        olds = []
        for l in lines:
            if l.startswith("-") and not l.startswith("---"):
                olds += [m.group(2) for m in LIT.finditer(l)]
        if not olds:
            continue
        ctx = [l for l in lines if l[:1] in (" ", "+") and not l.startswith("+++")]
        for o in set(olds):
            if len(o) < 3:
                continue
            rx = slicing(len(o))
            for l in ctx:
                if rx.search(l):
                    head = next((x for x in lines if x.startswith("@@")), "")
                    print("%s | old %r (len %d) | %s | %s" % (repo, o, len(o), head[:40], l.strip()[:150]))
