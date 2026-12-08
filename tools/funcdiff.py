#!/usr/bin/env python3
"""Build one unit and diff a single function against the retail bytes.

    venv/Scripts/python.exe tools/funcdiff.py UNIT FUNC [--no-build] [-C N] [--all]

The retail range comes from the function's splat asm (file offset, vram, size). The
candidate range comes from the linked ELF's symbol table, so a candidate that compiles
to a different size is still compared from its own start. Prints MATCH, or a summary
plus an instruction diff (objdump, addresses stripped). Exit 0 only on a byte match.

objdiff-cli in tools/objdiff is a Linux binary, so this is the Windows loop.
"""
import argparse
import difflib
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import build_ac  # noqa: E402

from elftools.elf.elffile import ELFFile  # noqa: E402

HDR = re.compile(r"/\*\s+([0-9A-F]+)\s+([0-9A-F]{8})\s+[0-9A-F]{8}\s+\*/")


def asm_path(unit, func):
    for kind in ("nonmatchings", "matchings"):
        p = os.path.join(ROOT, "asm", "USA", unit, kind, unit, func + ".s")
        if os.path.exists(p):
            return p
        # the main executable's asm sits under its source file's name (main/nonmatchings/1664)
        d = os.path.join(ROOT, "asm", "USA", unit, kind)
        for sub in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            p = os.path.join(d, sub, func + ".s")
            if os.path.exists(p):
                return p
    sys.exit("no asm for %s in %s" % (func, unit))


def retail_range(unit, func):
    text = open(asm_path(unit, func), encoding="utf-8").read()
    m = re.search(r"nonmatching\s+%s,\s*(0x[0-9A-Fa-f]+)" % re.escape(func), text)
    # dlabel: hand-written assembly and data in .text, which splat lists as words without a size
    g = re.search(r"^[gd]label %s[ \t]*$" % re.escape(func), text, re.M)
    h = HDR.search(text, g.end()) if g else None
    if m:
        size = int(m.group(1), 16)
    elif g:
        e = re.search(r"^endd?label %s[ \t]*$" % re.escape(func), text, re.M)
        size = 4 * len(HDR.findall(text[g.end():e.start() if e else len(text)]))
    if not h or not size:
        sys.exit("cannot read the size/offset of %s (not a function's asm?)" % func)
    return int(h.group(1), 16), int(h.group(2), 16), size


def elf_symbol(unit, func):
    with open(os.path.join(ROOT, build_ac.BUILD, unit + ".elf"), "rb") as f:
        elf = ELFFile(f)
        for sec in elf.iter_sections():
            if sec.header.sh_type != "SHT_SYMTAB":
                continue
            for s in sec.iter_symbols():
                if s.name == func:
                    return s["st_value"], s["st_size"]
    return None, None


def disasm(blob, vram):
    objdump = build_ac.tool("objdump")
    with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as t:
        t.write(blob)
        name = t.name
    try:
        out = subprocess.run([objdump, "-D", "-b", "binary", "-m", "mips:3000", "-EL",
                              "--adjust-vma=0x%x" % vram, "-M", "no-aliases,reg-names=numeric", name],
                             capture_output=True, text=True).stdout
    finally:
        os.unlink(name)
    lines = []
    for ln in out.splitlines():
        m = re.match(r"\s*([0-9a-f]+):\s+([0-9a-f]{8})\s+(.*)", ln)
        if m:
            ins = re.sub(r"\s+", " ", m.group(3)).strip()
            lines.append((int(m.group(1), 16), ins))
    return lines


def norm(vram_base, lines):
    """Branch targets become offsets from the function start, so a shifted function compares."""
    out = []
    for addr, ins in lines:
        def rel(mm):
            return "+0x%x" % (int(mm.group(1), 16) - vram_base)
        if re.match(r"(b\w*|j)\s", ins):
            ins = re.sub(r"0x([0-9a-f]+)$", rel, ins)
        out.append(ins)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("unit")
    ap.add_argument("func")
    ap.add_argument("--no-build", action="store_true")
    ap.add_argument("-C", type=int, default=3, help="diff context lines")
    ap.add_argument("--all", action="store_true", help="print the whole diff")
    args = ap.parse_args()

    if not args.no_build:
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "build_ac.py"),
                            "--units", args.unit, "--skip-verify"], cwd=ROOT,
                           capture_output=True, text=True)
        if "BUILD FAILED" in r.stdout or r.returncode:
            err = [l for l in r.stderr.splitlines()
                   if l.strip() and (".i:" in l or ".s:" in l or "rror" in l or "arning" in l)]
            print(r.stdout.strip())
            print("\n".join(err[-40:]))
            return 2

    off, vram, size = retail_range(args.unit, args.func)
    retail_file, out_name = build_ac.UNITS[args.unit]
    want = open(os.path.join(ROOT, retail_file), "rb").read()[off:off + size]

    cvram, csize = elf_symbol(args.unit, args.func)
    if cvram is None:
        print("%s not in the ELF symbol table (still INCLUDE_ASM?)" % args.func)
        return 2
    if csize == 0:
        csize = size
    built = open(os.path.join(ROOT, build_ac.OUT, out_name), "rb").read()
    coff = off + (cvram - vram)
    got = built[coff:coff + csize]

    if cvram == vram and got == want:
        print("MATCH %s %s (0x%x bytes)" % (args.unit, args.func, size))
        return 0

    a = norm(vram, disasm(want, vram))
    b = norm(cvram, disasm(got, cvram))
    same = sum(1 for x, y in zip(a, b) if x == y)
    print("NO MATCH %s %s: retail %d insns, candidate %d insns, %d/%d equal by position%s"
          % (args.unit, args.func, len(a), len(b), same, len(a),
             "" if cvram == vram else ", candidate starts at %08X not %08X" % (cvram, vram)))
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    print("similarity %.1f%%" % (100 * sm.ratio()))
    shown = 0
    for grp in sm.get_grouped_opcodes(args.C):
        for tag, i1, i2, j1, j2 in grp:
            if tag == "equal":
                for k in range(i1, i2):
                    print("   %4x  %s" % (k * 4, a[k]))
            else:
                for k in range(i1, i2):
                    print(" - %4x  %s" % (k * 4, a[k]))
                for k in range(j1, j2):
                    print(" + %4x  %s" % (k * 4, b[k]))
        print("   ----")
        shown += 1
        if shown >= 6 and not args.all:
            print("   (more hunks; --all to show)")
            break
    return 1


if __name__ == "__main__":
    sys.exit(main())
