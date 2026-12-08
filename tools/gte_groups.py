#!/usr/bin/env python3
"""Group the unmatched GTE functions of the given units by identical normalized asm.

    venv/Scripts/python.exe tools/gte_groups.py [--max-size N] [--min-size N] UNIT ...

One line per distinct body: size, copies, a representative, and the units it occurs in.
Bodies are compared with symbol names masked (tools/twins.py), so a group is one piece
of C that ports to every member with tools/twins.py --port.
"""
import argparse, glob, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from twins import read_func, ROOT

GTE = re.compile(r"\b(mtc2|mfc2|ctc2|cfc2|lwc2|swc2|rtps|rtpt|mvmva|nclip|ncs|nccs|ncds|"
                 r"avsz3|avsz4|gpf|gpl|sqr|dpcs|dpcl|dpct|intpl|ncdt|nct|ncct|cdp|cc|op)\b")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("units", nargs="+")
    ap.add_argument("--max-size", type=lambda x: int(x, 0), default=1 << 30)
    ap.add_argument("--min-size", type=lambda x: int(x, 0), default=0)
    ap.add_argument("--all", action="store_true", help="include functions without GTE ops")
    a = ap.parse_args()
    groups = {}
    for u in a.units:
        c = open(os.path.join(ROOT, "src", u, u + ".c"), encoding="utf-8").read()
        for p in glob.glob(os.path.join(ROOT, "asm", "USA", u, "nonmatchings", u, "func_*.s")):
            name = os.path.basename(p)[:-2]
            if 'INCLUDE_ASM("asm/USA/%s/nonmatchings/%s", %s);' % (u, u, name) not in c:
                continue
            text = open(p, encoding="utf-8").read()
            m = re.search(r"nonmatching\s+\S+,\s*(0x[0-9A-Fa-f]+)", text)
            if m:
                size = int(m.group(1), 16)
            else:
                size = 4 * len(re.findall(r"/\* [0-9A-F]+ [0-9A-F]{8} [0-9A-F]{8} \*/", text))
            if not (a.min_size <= size <= a.max_size):
                continue
            if not a.all and not GTE.search(text.replace("/* handwritten instruction */", "")):
                continue
            norm, _ = read_func(p)
            groups.setdefault(norm, []).append((u, name, size))
    rows = sorted(groups.values(), key=lambda g: (g[0][2], -len(g)))
    for g in rows:
        units = sorted({x[0] for x in g})
        print("%6d x%-3d %s %s  %s" % (g[0][2], len(g), g[0][0], g[0][1], ",".join(units)))
    print("%d distinct bodies, %d functions, %d bytes" % (len(rows), sum(len(g) for g in rows),
          sum(x[2] for g in rows for x in g)))

if __name__ == "__main__":
    main()
