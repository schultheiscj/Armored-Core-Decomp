#!/usr/bin/env python3
"""Run m2c on one function with the unit's context (Windows: m2ctx.py's bare `gcc` path fails).

    venv/Scripts/python.exe tools/m2c_func.py UNIT FUNC [m2c options...]

The context is the unit's C preprocessed with -DM2CTX (m2ctx.py's flags), written to
build/USA/ctx.<unit>.c. GTE instructions come out as M2C_ERROR lines; read them from the asm.
"""
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import m2ctx  # noqa: E402


KR_HEAD = re.compile(r"^(\w[\w\s\*]*?\b\w+)\(([\w\s,]*)\)\s*$")
KR_DECL = re.compile(r"^\s+(.+?)\s*\**\s*\b(\w+)(\[[^\]]*\])?;\s*$")


def ansi(lines):
    """m2c rejects K&R definitions: rewrite `f(a, b)` + declaration lines into an ANSI header."""
    out = []
    i = 0
    while i < len(lines):
        m = KR_HEAD.match(lines[i].rstrip("\n"))
        if m and m.group(2).strip() and all(a.strip().isidentifier() for a in m.group(2).split(",")):
            names = [a.strip() for a in m.group(2).split(",")]
            decls = {}
            j = i + 1
            while j < len(lines) and lines[j].strip() != "{" and lines[j].strip().endswith(";"):
                d = lines[j].strip()[:-1]
                for part in d.split(","):
                    part = part.strip()
                    mm = re.match(r"^(.*?)([\w]+)(\[[^\]]*\])?$", part)
                    if mm and mm.group(2) in names:
                        base = d.split()[0] if not part.startswith(d.split()[0]) else None
                        typ = mm.group(1).strip()
                        if base and not typ.startswith(base):
                            typ = base + " " + typ
                        decls[mm.group(2)] = (typ, mm.group(3) or "")
                j += 1
            if j < len(lines) and lines[j].strip() == "{":
                args = ", ".join("%s %s%s" % (decls.get(n, ("int", ""))[0], n, decls.get(n, ("", ""))[1]) for n in names)
                out.append("%s(%s)\n" % (m.group(1), args))
                i = j
                continue
        out.append(lines[i])
        i += 1
    return out


def main():
    unit, func = sys.argv[1:3]
    extra = sys.argv[3:]
    cpp = os.path.join(ROOT, "tools", "windows", "gcc-win", "bin", "gcc.exe")
    sub = "1664" if unit == "main" else unit  # the main executable's source and asm are named after 1664.c
    src = os.path.join("src", unit, sub + ".c")
    out = subprocess.check_output([cpp, "-E", "-P", "-dD", *m2ctx.CPP_FLAGS, src], cwd=ROOT,
                                  encoding="utf-8")
    lines = []
    defines = {}
    for line in out.splitlines(keepends=True):
        if line.startswith("#define"):
            defines[line.split()[1].split("(")[0]] = line
        elif line.startswith("#undef"):
            defines.pop(line.split()[1], None)
        elif not line.strip().startswith("__asm__ volatile"):
            lines.append(line)
    stock = subprocess.check_output([cpp, "-E", "-P", "-dM", "-x", "c", os.devnull], cwd=ROOT,
                                    encoding="utf-8")
    for line in stock.strip().splitlines():
        defines.pop(line.split()[1].split("(")[0], None)
    ctx = os.path.join(ROOT, "build", "USA", "ctx.%s.c" % unit)
    os.makedirs(os.path.dirname(ctx), exist_ok=True)
    with open(ctx, "w", encoding="utf-8", newline="\n") as f:
        f.write("".join(v for k, v in defines.items() if not k.startswith("gte_")) + "".join(ansi(lines)))
    asm = os.path.join(ROOT, "asm", "USA", unit, "nonmatchings", sub, func + ".s")
    r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "m2c", "m2c.py"), "-t", "mipsel-gcc-c",
                        "--context", ctx, *extra, asm], cwd=ROOT, capture_output=True, text=True)
    sys.stdout.write(r.stdout)
    sys.stderr.write(r.stderr)
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
