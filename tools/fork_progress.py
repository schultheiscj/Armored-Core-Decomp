#!/usr/bin/env python3
"""Count the functions and bytes this fork decompiled to matching C since the upstream base commit.

    venv/Scripts/python.exe tools/fork_progress.py [BASE]   (default 64dacbe4)

Every unit is counted: a function is the fork's when its unit's .c had an INCLUDE_ASM for it at the base and has
none now. That covers FDAT_201-204 (the GTE code and FDAT_201's other bodies), the mission overlays FDAT_000-186,
and the main executable (its in-report bodies; the SDK bodies it leaves as INCLUDE_ASM are not counted). Every
commit since the base is the fork's, so nothing upstream matched later is in these numbers. Functions moved to
ASM_SOURCE (hand-written assembly restored as source, no C behind it) are not decompiled C: they are listed on a
line of their own and stay out of the total.
"""
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
base = sys.argv[1] if len(sys.argv) > 1 else "64dacbe4"
TOTAL = 2256356  # upstream's progress scope, bytes of game code


def units():
    """(unit, C file, splat's subfolder) for every unit under src/."""
    for u in sorted(os.listdir(os.path.join(ROOT, "src"))):
        sub = "1664" if u == "main" else u  # the main executable's source and asm are named after 1664.c
        if os.path.exists(os.path.join(ROOT, "src", u, sub + ".c")):
            yield u, "src/%s/%s.c" % (u, sub), sub


def size_of(unit, sub, func):
    """A function's size from its splat asm (nonmatchings, or matchings after a re-split)."""
    for kind in ("nonmatchings", "matchings"):
        p = os.path.join(ROOT, "asm", "USA", unit, kind, sub, func + ".s")
        if os.path.exists(p):
            t = open(p, encoding="utf-8").read()
            m = re.search(r"nonmatching\s+\S+,\s*(0x[0-9A-Fa-f]+)", t)
            return int(m.group(1), 16) if m else 4 * len(re.findall(r"/\* [0-9A-F]+ [0-9A-F]{8} [0-9A-F]{8} \*/", t))
    return 0


def group(unit):
    if unit in ("fdat201", "fdat202", "fdat203", "fdat204"):
        return "FDAT_201-204"
    if unit == "main":
        return "main executable"
    return "mission overlays"


groups = {}
n = tot = hn = htot = 0
for unit, cfile, sub in units():
    old = subprocess.run(["git", "show", "%s:%s" % (base, cfile)], cwd=ROOT, capture_output=True, text=True).stdout
    cur = open(os.path.join(ROOT, cfile), encoding="utf-8").read()
    g = groups.setdefault(group(unit), [0, 0, 0])
    for f in re.findall(r'INCLUDE_ASM\("[^"]+", ([A-Za-z0-9_]+)\);', old):
        if re.search(r'INCLUDE_ASM\("[^"]+", %s\);' % re.escape(f), cur):
            continue
        size = size_of(unit, sub, f)
        if re.search(r'^ASM_SOURCE\("[^"]+", %s\);' % re.escape(f), cur, re.M):
            hn += 1
            htot += size
            g[2] += 1
            continue
        n += 1
        tot += size
        g[0] += 1
        g[1] += size
for name in ("FDAT_201-204", "mission overlays", "main executable"):
    if name in groups:
        f, b, h = groups[name]
        print("%-17s %5d functions, %8d bytes%s" % (name + ":", f, b, " (+%d as asm source)" % h if h else ""))
print("total: %d functions, %d bytes decompiled to C (%.2f%% of 2,256,356 bytes of game code)" % (n, tot, 100.0 * tot / TOTAL))
if hn:
    print("asm source: %d hand-written functions, %d bytes restored as assembly, not C (with them: %d functions, %d bytes, %.2f%%)"
          % (hn, htot, n + hn, tot + htot, 100.0 * (tot + htot) / TOTAL))
