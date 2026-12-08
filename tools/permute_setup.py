#!/usr/bin/env python3
"""Make a decomp-permuter directory for one function, for the Windows toolchain.

    venv/Scripts/python.exe tools/permute_setup.py UNIT FUNC [--out DIR]

Writes DIR (default permuter/FUNC, gitignored) with:
  base.c      the unit's C preprocessed with -DPERMUTER, other function bodies stripped
  target.o    the retail function, assembled from its splat asm
  compile.sh  PsyQ 4.0 cc1 -> maspsx -> as, the build's own flags (run by the permuter under bash)
  settings.toml

Then run, from the repo root, with the binutils on PATH:
  PATH="$PWD/tools/windows/binutils:$PATH" venv/Scripts/python.exe tools/decomp-permuter/permuter.py \
      permuter/FUNC -j8 --stop-on-zero
"""
import argparse
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "tools", "decomp-permuter"))
import build_ac  # noqa: E402
from strip_other_fns import strip_other_fns  # noqa: E402


def fwd(p):
    return os.path.abspath(p).replace("\\", "/")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("unit")
    ap.add_argument("func")
    ap.add_argument("--out")
    a = ap.parse_args()
    out = a.out or os.path.join(ROOT, "permuter", a.func)
    os.makedirs(out, exist_ok=True)

    src = os.path.join(ROOT, "src", a.unit, a.unit + ".c")
    i_file = os.path.join(out, "full.i")
    cpp = build_ac.cpp_bin()
    r = subprocess.run([cpp] + build_ac.CPP_FLAGS + ["-DPERMUTER", "-o", i_file, src], cwd=ROOT,
                       capture_output=True, text=True)
    if r.returncode:
        sys.exit(r.stderr)
    text = open(i_file, encoding="utf-8").read()
    open(os.path.join(out, "base.c"), "w", encoding="utf-8", newline="\n").write(
        strip_other_fns(text, a.func))

    asm = "asm/USA/%s/nonmatchings/%s/%s.s" % (a.unit, a.unit, a.func)
    t_s = os.path.join(out, "target.s")
    open(t_s, "w", newline="\n").write(
        '.include "labels.inc"\n.set noat\n.set noreorder\n.section .text\n.include "%s"\n' % asm)
    r = subprocess.run([build_ac.tool("as")] + build_ac.AS_FLAGS + ["-I", "include", "-I", ".",
                        "-o", os.path.join(out, "target.o"), t_s], cwd=ROOT, capture_output=True, text=True)
    if r.returncode:
        sys.exit(r.stdout + r.stderr)

    cc1 = fwd(build_ac.cc1_bin())
    maspsx = fwd(build_ac.maspsx_py())
    as_bin = fwd(build_ac.tool("as"))
    py = fwd(sys.executable)
    flags = " ".join(build_ac.CC1_FLAGS)
    mflags = " ".join(f for f in build_ac.MASPSX_FLAGS if not f.startswith("--aspsx-version"))
    asflags = " ".join(build_ac.MASPSX_AS_FLAGS[:-2])
    sh = """#!/bin/bash
# $1 = input .c, $3 = output .o (permuter calling convention)
set -e
IN="$1"
OUT="$3"
cd "%(root)s"
"%(cc1)s" "$IN" %(flags)s -o "$OUT.s" < /dev/null
{ echo '.include "labels.inc"'; cat "$OUT.s"; } > "$OUT.2.s"
"%(py)s" "%(maspsx)s" %(mflags)s --aspsx-version=2.56 --gnu-as-path="%(as)s" %(asflags)s -I include -o "$OUT" "$OUT.2.s"
rm -f "$OUT.s" "$OUT.2.s"
""" % dict(root=fwd(ROOT), cc1=cc1, flags=flags, py=py, maspsx=maspsx, mflags=mflags, **{"as": as_bin},
           asflags=asflags)
    open(os.path.join(out, "compile.sh"), "w", newline="\n").write(sh)
    open(os.path.join(out, "settings.toml"), "w", newline="\n").write(
        'func_name = "%s"\ncompiler_type = "gcc"\n' % a.func)
    print("permuter dir: %s" % os.path.relpath(out, ROOT))


if __name__ == "__main__":
    main()
