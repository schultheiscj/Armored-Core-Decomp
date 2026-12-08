#!/usr/bin/env python3
"""Try several C bodies for one function and report how close each comes.

    venv/Scripts/python.exe tools/try_variants.py UNIT FUNC VARIANTS_FILE

VARIANTS_FILE holds complete function definitions separated by lines of `//---`.
Each is swapped in for the function's current definition, built and diffed with
funcdiff.py. The best one (a match, else the highest similarity) is left in place.
"""
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from twins import c_source_of  # noqa: E402


def score(unit, func):
    r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "funcdiff.py"), unit, func],
                       cwd=ROOT, capture_output=True, text=True)
    if r.returncode == 0:
        return 101.0, r.stdout
    m = re.search(r"similarity ([\d.]+)%", r.stdout)
    return (float(m.group(1)) if m else -1.0), r.stdout


def main():
    unit, func, vfile = sys.argv[1:4]
    variants = [v.strip() for v in open(vfile, encoding="utf-8").read().split("//---") if v.strip()]
    # c_source_of() starts at the definition line, so a variant's leading comment would be added
    # on top of the comment already in the file: drop it and leave the file's comment alone
    variants = [re.sub(r"^(?:/\*.*?\*/\s*)+", "", v, flags=re.S) for v in variants]
    path = os.path.join(ROOT, "src", unit, ("1664" if unit == "main" else unit) + ".c")
    original = c_source_of(unit, func)
    if original is None:
        sys.exit("%s has no C definition in %s; write a first version in place of its INCLUDE_ASM"
                 % (func, path))
    pristine = open(path, encoding="utf-8").read()

    def put(text):
        # build the whole text before opening the file, so a failure cannot leave it truncated
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)

    def swap(new_def):
        cur = c_source_of(unit, func)
        if cur is None:
            # e.g. a K&R definition, which c_source_of cannot find again
            put(pristine)
            sys.exit("lost %s's definition; source restored unchanged" % func)
        put(open(path, encoding="utf-8").read().replace(cur, new_def, 1))

    best = (-2.0, None, None)
    for i, v in enumerate(variants):
        swap(v)
        sc, out = score(unit, func)
        print("variant %d: %s" % (i, "MATCH" if sc > 100 else "%.1f%%" % sc))
        if sc > best[0]:
            best = (sc, v, out)
        if sc > 100:
            break
    if best[0] > 100:
        swap(best[1])
        print("kept variant %d" % variants.index(best[1]))
        return 0
    # no match: put the function back as it was, keep the closest attempt beside the variants
    swap(original)
    with open(vfile + ".best.c", "w", encoding="utf-8", newline="\n") as f:
        f.write(best[1] + "\n")
    print("no match; source restored, closest (variant %d) in %s.best.c"
          % (variants.index(best[1]), vfile))
    print(best[2])
    return 1


if __name__ == "__main__":
    sys.exit(main())
