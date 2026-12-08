#!/usr/bin/env python3
"""Print the built (candidate) disassembly of one function: funcdump.py UNIT FUNC (after a build)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_ac  # noqa: E402
import funcdiff  # noqa: E402

unit, func = sys.argv[1:3]
off, vram, size = funcdiff.retail_range(unit, func)
cvram, csize = funcdiff.elf_symbol(unit, func)
built = open(os.path.join(funcdiff.ROOT, build_ac.OUT, build_ac.UNITS[unit][1]), "rb").read()
coff = off + (cvram - vram)
for addr, ins in funcdiff.disasm(built[coff:coff + csize], cvram):
    print("%5x  %s" % (addr - cvram, ins))
