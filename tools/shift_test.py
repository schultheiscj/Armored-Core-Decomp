#!/usr/bin/env python3
"""Shift test: does every address in a unit follow its symbol when the code and data move?

    venv/Scripts/python.exe tools/shift_test.py [UNIT ...] [--pad N] [-v]

A matching build proves the bytes, not that the source is relocatable: C that reaches a table through
a neighbouring symbol, a linker symbol pinned to its retail address, or a pointer written as a number
all match and all break as soon as anything is inserted. This builds each unit twice, as retail and
with upstream's SHIFT_TEST_PAD(N) (include/include_asm.h) at the head of its C file, which puts N
bytes at the start of the unit's .rodata, .data and .text: rodata moves by N, text by 2N, data by 3N.
Both are linked with --emit-relocs and compared. No source file is touched: the pad goes in through a
wrapper that includes the unit's C file, written under build/USA/shift, where the two ELFs, maps and
images are kept as well (base/ and shifted/). build/USA is left holding the retail build.

A unit FAILs on any of:
  stale      a relocated reference to an address inside the image that still holds the retail address
             (a symbol defined as `name = 0xADDR;` in c_syms or a linker file);
  wrong      a relocated reference that moved by neither its target's section delta nor its symbol's;
  changed    a word without a relocation that differs between the two images;
  text-base  C that refers, as data, to a .text symbol that is no function's start (a biased base: a
             table in .data reached through an address that happens to lie in the code);
  raw        a `lui`/`addiu` pair or a `jal` in a C function that holds an in-image address with no
             relocation (an address written as a number).

Reported, but not failures (upstream's splat output, nothing the C can fix; they do break a shifted
image at run time, so a unit that lists them PASSes only as far as its C and link inputs go):
  * raw pointer words in splat's data asm (`.word 0x8004B8D0`): string and data pointer tables in
    FDAT_201 and main whose targets splat did not name. Fix: name the targets in configs/USA/sym.*.txt
    and re-split, or move the tables to C. Counted as `known: N raw data words`;
  * raw addresses in INCLUDE_ASM bodies that splat left as `.word`s (main's __SN_ENTRY_POINT: the .bss
    range, $gp, `jal main`), and the PS-X EXE header's entry point and text size (asm/USA/main/header.s).

Structural limits the test cannot see past (upstream's design):
  * an overlay's .bss is no section: its symbols are absolute, so a longer image runs into it;
  * references between units are absolute (an overlay reaches the exe, a mission the engine, through
    undefined_*_auto and c_syms entries outside its own image): shift one unit and the others must be
    relinked against its new addresses;
  * `_gp` is fixed in main.ld, so main's $gp-relative globals must stay within 16 bits of it: main is
    padded by 0x40 by default (data moves 0xC0), and a large --pad fails to link with GPREL16 overflows;
  * all of a section moves together, so a biased base that lands in its own table's section passes.

--pad N (a multiple of 8) sets the pad for every unit named; the default is 0x12340, 0x40 for main.
"""
import argparse
import bisect
import collections
import glob
import os
import re
import shutil
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_ac as b  # noqa: E402
from elftools.elf.elffile import ELFFile  # noqa: E402

ROOT = b.ROOT
SHIFT = "build/USA/shift"
DEFAULT_PAD = 0x12340
UNIT_PAD = {"main": 0x40}   # _gp is fixed: see the docstring
R_32, R_26, R_HI16, R_LO16, R_GPREL16, R_PC16 = 2, 4, 5, 6, 7, 10
NOT_A_LABEL = re.compile(r"^(LM\d|L\d|\.|\$|jtbl_|__maspsx|Ltext|gcc2_|__gnu)")


def s16(x):
    return x - 0x10000 if x & 0x8000 else x


def build(unit, pad, tools):
    """Build `unit` into SHIFT/base (pad 0, verified against retail) or SHIFT/shifted; True if it linked."""
    cpp, cc1, as_bin, ld_bin, objcopy_bin = tools
    where = os.path.join(ROOT, SHIFT, "shifted" if pad else "base")
    os.makedirs(where, exist_ok=True)
    saved = b.run, b.OUT, b.CPP_FLAGS

    def run(cmd, **kw):
        if cmd[0] == ld_bin:
            cmd = cmd + ["--emit-relocs"]
        elif cmd[0] == cpp and pad:
            # preprocess a wrapper instead of the source: the pad, then the unit's file, untouched
            src = cmd[-1]
            wrap = os.path.join(where, os.path.relpath(src, ROOT).replace(os.sep, "_"))
            with open(wrap, "w", newline="\n") as fh:
                fh.write('#include "common.h"\nSHIFT_TEST_PAD(%d);\n#include "%s"\n'
                         % (pad, os.path.abspath(src).replace("\\", "/")))
            cmd = cmd[:-1] + [wrap]
        return saved[0](cmd, **kw)
    try:
        b.run = run
        if pad:
            b.CPP_FLAGS = b.CPP_FLAGS + ["-DSHIFT_TEST"]
            b.OUT = SHIFT + "/shifted"   # keep the padded image out of build/USA/out
        b.clean_unit(unit)
        ok = (b.assemble_asm(unit, as_bin) and b.compile_c(unit, cpp, cc1, as_bin)
              and b.link(unit, ld_bin, objcopy_bin, verify=not pad))
    finally:
        b.run, b.OUT, b.CPP_FLAGS = saved
    if ok:
        for ext in (".elf", ".map"):
            src = os.path.join(ROOT, b.BUILD, unit + ext)
            (shutil.move if pad else shutil.copy)(src, os.path.join(where, unit + ext))
    return ok


class Image:
    def __init__(self, path, unit):
        with open(path, "rb") as fh:
            elf = ELFFile(fh)
            secs = list(elf.iter_sections())
            self.index = [i for i, s in enumerate(secs) if s.name == "." + unit][0]
            self.base = secs[self.index]["sh_addr"]
            self.data = secs[self.index].data()
            self.syms = [(s.name, s["st_value"], s["st_shndx"], s["st_info"]["bind"] == "STB_GLOBAL")
                         for s in elf.get_section_by_name(".symtab").iter_symbols()]
            self.rels = [(r["r_offset"], r["r_info_type"], r["r_info_sym"])
                         for s in secs if s.name == ".rel." + unit for r in s.iter_relocations()]
        self.end = self.base + len(self.data)
        self.value = {n: v for n, v, _sh, _g in self.syms if n}
        self.text, self.datastart = self.value[unit + "_TEXT_START"], self.value[unit + "_DATA_START"]

    def word(self, addr):
        return struct.unpack_from("<I", self.data, addr - self.base)[0]

    def resolve(self):
        """relocation offset -> the address its field (or hi/lo pair) holds"""
        out, pending, last_hi = {}, [], {}
        gp = self.value.get("_gp", 0)
        for off, kind, sym in self.rels:
            if kind == R_32:
                out[off] = self.word(off)
            elif kind == R_26:
                out[off] = (off & 0xF0000000) | ((self.word(off) & 0x3FFFFFF) << 2)
            elif kind == R_HI16:
                pending.append(off)
                last_hi[sym] = off
            elif kind == R_LO16:
                lo = s16(self.word(off) & 0xFFFF)
                for hi in pending:
                    out[hi] = (((self.word(hi) & 0xFFFF) << 16) + lo) & 0xFFFFFFFF
                pending = []
                if sym in last_hi:
                    out[off] = (((self.word(last_hi[sym]) & 0xFFFF) << 16) + lo) & 0xFFFFFFFF
            elif kind == R_GPREL16:
                out[off] = gp + s16(self.word(off) & 0xFFFF)
            elif kind != R_PC16:   # pc-relative: moves with its section
                out[off] = None
        return out


def check(unit, verbose):
    """Compare SHIFT/base and SHIFT/shifted; returns (failures, known) as lists of lines."""
    B = Image(os.path.join(ROOT, SHIFT, "base", unit + ".elf"), unit)
    S = Image(os.path.join(ROOT, SHIFT, "shifted", unit + ".elf"), unit)
    pad = (len(S.data) - len(B.data)) // 3
    assert S.text == B.text + pad and S.datastart == B.datastart + 2 * pad, "pads are not where expected"

    def moved(a):   # where the retail address a is in the shifted image
        if not B.base <= a < B.end:
            return a
        return a + (pad if a < B.text else 2 * pad if a < B.datastart else 3 * pad)

    ctext = ""
    for path in glob.glob(os.path.join(ROOT, "src", unit, "**", "*.c"), recursive=True):
        ctext += open(path, encoding="utf-8").read()
    asm_funcs = set(re.findall(r'(?:INCLUDE_ASM|ASM_SOURCE)\("[^"]+",\s*(\w+)\)', ctext))
    called = set(re.findall(r"\b(\w+)\s*\(", ctext))
    labels = sorted({(v, n.replace(".NON_MATCHING", "")) for n, v, sh, _g in B.syms
                     if n and sh == B.index and not NOT_A_LABEL.match(n) and not n.startswith(unit + "_")})
    addrs = [v for v, _n in labels]
    funcs = [(v, n) for v, n in labels if B.text <= v < B.datastart and (n in asm_funcs or n in called)]
    starts = [v for v, _n in funcs]

    def label(a):
        i = bisect.bisect_right(addrs, a) - 1
        if i < 0 or not B.base <= a < B.end:
            return "%08X" % a
        return labels[i][1] if labels[i][0] == a else "%s+0x%X" % (labels[i][1], a - labels[i][0])

    def func(a):   # (name, is C) of the function holding a text address
        i = bisect.bisect_right(starts, a) - 1
        name = funcs[i][1] if i >= 0 else "?"
        return name, name not in asm_funcs

    def where(a):
        if B.text <= a < B.datastart:
            return "%s%s" % (func(a)[0], "" if func(a)[1] else " (asm)")
        return label(a)

    fails = collections.defaultdict(set)   # message -> places
    known = collections.defaultdict(set)
    rb, rs = B.resolve(), S.resolve()
    relocated = {off for off, _k, _s in B.rels}
    for off, kind, si in B.rels:
        name, value, _sh, _g = B.syms[si]
        if kind == R_PC16:
            continue
        old, new = rb.get(off), rs.get(moved(off))
        if old is None or new is None:
            fails["wrong: relocation type %d the test does not know" % kind].add(where(off))
            continue
        if B.base <= old < B.end and new == old:
            fails["stale: %s stays at %08X (%s)" % (name or "?", old, label(old))].add(where(off))
        elif new not in (moved(old), old + moved(value) - value):
            fails["wrong: %s %08X -> %08X, expected %08X" % (name, old, new, moved(old))].add(where(off))
        if (kind in (R_HI16, R_LO16) and name and B.text <= value < B.datastart and value not in starts
                and B.text <= off < B.datastart and func(off)[1]):
            fails["text-base: %s (%s) is code, used as a data address" % (name, label(value))].add(where(off))
    changed = [a for a in range(B.base, B.end - 3, 4) if a not in relocated and B.word(a) != S.word(moved(a))]
    for a in changed:
        fails["changed: %d words without a relocation differ" % len(changed)].add(where(a))

    # addresses written as numbers: lui/lo pairs and jumps with no relocation
    reg, current = {}, None
    for a in range(B.text, B.datastart, 4):
        i = bisect.bisect_right(starts, a) - 1
        if i >= 0 and starts[i] != current:
            current, reg = starts[i], {}
        w = B.word(a)
        op, rs_, rt, imm = w >> 26, (w >> 21) & 31, (w >> 16) & 31, w & 0xFFFF
        hit = None
        if op == 0x0F:
            reg[rt] = (imm << 16, a in relocated)
        elif op in (0x09, 0x0D) or 0x20 <= op <= 0x2E:
            if rs_ in reg and not reg[rs_][1] and a not in relocated:
                hit = (reg[rs_][0] | imm) if op == 0x0D else (reg[rs_][0] + s16(imm)) & 0xFFFFFFFF
            if op in (0x09, 0x0D) or op < 0x28:
                reg.pop(rt, None)
        elif op == 0:
            reg.pop((w >> 11) & 31, None)
        elif op in (2, 3):
            if a not in relocated:
                hit = (a & 0xF0000000) | ((w & 0x3FFFFFF) << 2)
            if op == 3:
                for r in list(range(1, 16)) + [24, 25]:
                    reg.pop(r, None)
        if hit is not None and B.base <= hit < B.end:
            (fails if func(a)[1] else known)["raw: %08X (%s) with no relocation" % (hit, label(hit))].add(where(a))
    raw = [a for a in list(range(B.base, B.text, 4)) + list(range(B.datastart, B.end - 3, 4))
           if a not in relocated and B.base <= B.word(a) < B.end]
    tables = collections.Counter(label(a).split("+")[0] for a in raw)

    def lines(d):
        out = []
        for msg, places in sorted(d.items()):
            places = sorted(places)
            shown = places if verbose else places[:6]
            out.append("%s | %s%s" % (msg, ", ".join(shown), "" if len(shown) == len(places) else ", ... (%d)" % len(places)))
        return out
    k = lines(known)
    if raw:
        top = tables.items() if verbose else tables.most_common(6)
        k.append("%d raw data words (pointers splat left as numbers) in %d objects: %s%s" % (
            len(raw), len(tables), ", ".join("%s x%d" % t for t in top), "" if len(top) == len(tables) else ", ..."))
    if unit == "main":
        k.append("asm/USA/main/header.s: entry point and text size are numbers")
    return lines(fails), k, pad, len(B.rels)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("units", nargs="*", help="units to test (default: every split unit)")
    ap.add_argument("--pad", type=lambda x: int(x, 0), default=None, help="pad per section, a multiple of 8")
    ap.add_argument("-v", "--verbose", action="store_true", help="list every place, not the first few")
    args = ap.parse_args()
    if args.pad is not None and (args.pad <= 0 or args.pad % 8):
        ap.error("--pad must be a positive multiple of 8")
    units = args.units or [u for u in b.UNITS if os.path.exists(os.path.join(ROOT, "linkers", "USA", u + ".ld"))]
    tools = b.cpp_bin(), b.cc1_bin(), b.tool("as"), b.tool("ld"), b.tool("objcopy")
    failed = 0
    for unit in units:
        if unit not in b.UNITS:
            print("unknown unit %s" % unit)
            return 1
        pad = args.pad or UNIT_PAD.get(unit, DEFAULT_PAD)
        # shifted first, retail second: build/USA is left as build_ac.py leaves it
        shifted = build(unit, pad, tools)
        if not build(unit, 0, tools):
            print("%s: FAIL (the unshifted build does not match)" % unit)
            failed += 1
            continue
        if not shifted:
            print("%s: FAIL (does not link padded by 0x%X%s)" % (
                unit, pad, "; main's $gp range allows only a small pad" if unit == "main" else ""))
            failed += 1
            continue
        fails, known, pad, nrel = check(unit, args.verbose)
        print("%s: %s (pad 0x%X, %d relocations%s)" % (
            unit, "FAIL" if fails else "PASS", pad, nrel, ", %d known upstream items" % len(known) if known else ""))
        for line in fails:
            print("  " + line)
        for line in known:
            print("  known: " + line)
        failed += bool(fails)
    print("shift test: %d of %d units pass" % (len(units) - failed, len(units)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
