#!/usr/bin/env python3
"""Copies the build's output into build.log unchanged, and writes the
milestones it sees (steps, KDE parts, packages, ISO steps, the end) with the
time they happened into events, for the status app's timeline and estimates.

    build-logger.py <build.log> <events>      (reads the build's output on stdin)

Lines of events:  <unix time>\t<kind>\t<text>
"""

import os
import re
import sys
import time

ANSI = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]")
RULES = [
    (re.compile(r"^######## STAGE (\d+)/\d+: (.*)"), "stage"),
    (re.compile(r"^>>> desktop component (\d+)/\d+: (\S+)"), "desktop"),
    (re.compile(r"dpkg-buildpackage: info: source package (\S+)"), "package"),
    (re.compile(r"^==> Reusing (\S+?),"), "package"),
    (re.compile(r"^==> (.*)"), "step"),
    (re.compile(r"^!! FAILED: (.*)"), "failed"),
    (re.compile(r"^######## DONE: (.*)"), "done"),
    (re.compile(r"^\[control\] (.*)"), "control"),
]


def main():
    log_path, ev_path = sys.argv[1], sys.argv[2]
    log = open(log_path, "ab", buffering=0)
    ev = open(ev_path, "a", encoding="utf-8", buffering=1)
    for p in (log_path, ev_path):
        try:
            os.chmod(p, 0o644)
        except OSError:
            pass
    src = sys.stdin.buffer
    while True:
        line = src.readline()
        if not line:
            break
        log.write(line)
        text = ANSI.sub(b"", line).decode("utf-8", "replace").rstrip("\r\n")
        for rx, kind in RULES:
            m = rx.search(text)
            if m:
                ev.write(f"{int(time.time())}\t{kind}\t{' '.join(m.groups())}\n")
                break


if __name__ == "__main__":
    main()
