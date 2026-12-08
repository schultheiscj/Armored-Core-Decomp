#!/usr/bin/env python3
"""Find a function's twins in other units and port its C to them.

    venv/Scripts/python.exe tools/twins.py SRC_UNIT FUNC [FUNC ...] [--to UNIT ...] [--port]

FDAT_202/203/204 are variants of one mission engine (and the mission overlays share
template code), so most functions exist in several units at different addresses. Two
functions are twins when their splat asm is identical once symbol names are replaced by
placeholders; the aligned instructions then map every symbol the source references
(callees, data, labels) to the twin's names.

--port takes the function's C from src/SRC_UNIT/*.c, renames the mapped symbols and
replaces the twin's INCLUDE_ASM line. Verify the result with funcdiff.py / build_ac.py.
"""
import argparse
import glob
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SYM = re.compile(r"(?<![\w.])(func_[0-9A-F]{8}|D_[0-9A-F]{8}|jtbl_[0-9A-F]{8}|\.L[0-9A-F]{8})\b")
INS = re.compile(r"/\*\s+[0-9A-F]+\s+[0-9A-F]{8}\s+[0-9A-F]{8}\s+\*/\s*(.*)")
DEFAULT_TO = {"fdat202": ["fdat202", "fdat203", "fdat204"],
              "fdat203": ["fdat203", "fdat202", "fdat204"],
              "fdat204": ["fdat204", "fdat202", "fdat203"]}


IMM = re.compile(r"-?0x[0-9A-Fa-f]+")


def read_func(path, loose=False):
    """(normalized instruction list, symbol list in order of appearance).

    loose also masks immediates, for twins whose struct offsets differ between builds."""
    norm, syms = [], []
    for line in open(path, encoding="utf-8"):
        line = line.split("/* handwritten")[0]
        m = INS.search(line)
        if m:
            ins = re.sub(r"\s+", " ", m.group(1)).strip()
            found = SYM.findall(ins)
            syms.extend(found)
            ins = SYM.sub("@", ins)
            norm.append(IMM.sub("#", ins) if loose else ins)
        elif line.strip().startswith(".L") and line.strip().endswith(":"):
            norm.append("label:")
            syms.append(line.strip()[:-1])
    return tuple(norm), syms


def index_unit(unit, loose=False):
    idx = {}
    for p in glob.glob(os.path.join(ROOT, "asm", "USA", unit, "nonmatchings", unit, "func_*.s")):
        name = os.path.basename(p)[:-2]
        norm, syms = read_func(p, loose)
        idx.setdefault(norm, []).append((name, syms))
    return idx


def c_source_of(unit, func):
    for p in sorted(glob.glob(os.path.join(ROOT, "src", unit, "**", "*.c"), recursive=True)):
        s = open(p, encoding="utf-8").read()
        # a K&R definition has its parameter declarations, indented, between ")" and "{"
        m = re.search(r"^(?![ \t/*])[^\n;{}#()=]*\b%s\([^;{]*\)(?:\n[ \t]+[^;{}()\n]*;)*\s*\{"
                      % re.escape(func),
                      s, re.M)
        if not m:
            continue
        i, depth = m.end(), 1
        while depth:
            depth += {"{": 1, "}": -1}.get(s[i], 0)
            i += 1
        return s[m.start():i]
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("funcs", nargs="+")
    ap.add_argument("--to", nargs="*")
    ap.add_argument("--port", action="store_true")
    ap.add_argument("--loose", action="store_true",
                    help="also mask immediates; every loose port is verified and undone unless it matches")
    args = ap.parse_args()
    targets = args.to or DEFAULT_TO.get(args.src, [])
    indexes = {u: index_unit(u, args.loose) for u in targets}
    status = 0
    for func in args.funcs:
        src_asm = os.path.join(ROOT, "asm", "USA", args.src, "nonmatchings", args.src, func + ".s")
        if not os.path.exists(src_asm):
            src_asm = src_asm.replace("nonmatchings", "matchings")
        if not os.path.exists(src_asm):
            print("%s: no asm under asm/USA/%s/{nonmatchings,matchings}/%s" % (func, args.src, args.src))
            status = 1
            continue
        norm, syms = read_func(src_asm, args.loose)
        body = c_source_of(args.src, func) if args.port else None
        if args.port and body is None:
            print("%s: no C definition in src/%s" % (func, args.src))
            status = 1
            continue
        for unit in targets:
            hits = indexes[unit].get(norm, [])
            if not hits:
                print("%s -> %s: no twin" % (func, unit))
                continue
            for twin, tsyms in hits:
                if unit == args.src and twin == func:
                    continue
                mapping = {func: twin}
                clash = False
                for a, b in zip(syms, tsyms):
                    if mapping.setdefault(a, b) != b:
                        clash = True
                if clash:
                    print("%s -> %s %s: inconsistent symbol mapping, skipped" % (func, unit, twin))
                    continue
                print("%s -> %s %s" % (func, unit, twin))
                if args.port:
                    if port(args.src, func, body, unit, twin, mapping) and args.loose:
                        if not verify(unit, twin):
                            unport(unit, twin)
                            print("   %s %s: loose port did not match; undone" % (unit, twin))
    return status


def header_proto(unit, func):
    h = os.path.join(ROOT, "include", unit + ".h")
    if not os.path.exists(h):
        return None
    m = re.search(r"^([^\n;{}#]*\b%s\([^;{]*\));" % re.escape(func),
                  open(h, encoding="utf-8").read(), re.M)
    return m.group(1).strip() if m else None


def unnamed_params(sig):
    """Whether some parameter of SIG is a bare type (`s32`, `Foo *`)."""
    inner = sig[sig.index("(") + 1:sig.rindex(")")].strip()
    if inner in ("", "void"):
        return False
    for part in inner.split(","):
        part = part.strip()
        words = re.findall(r"[A-Za-z_]\w*", part)
        if part.endswith("*") or len(words) < 2 or (len(words) == 2 and words[0] in ("struct", "unsigned", "signed")):
            return True
    return False


def param_names(sig):
    inner = sig[sig.index("(") + 1:sig.rindex(")")].strip()
    if inner in ("", "void"):
        return []
    return [re.findall(r"[A-Za-z_]\w*", p)[-1] for p in inner.split(",")]


def unport(unit, func):
    """Put a function's INCLUDE_ASM line back (undo a bad port)."""
    p = os.path.join(ROOT, "src", unit, unit + ".c")
    body = c_source_of(unit, func)
    s = open(p, encoding="utf-8").read()
    stub = 'INCLUDE_ASM("asm/USA/%s/nonmatchings/%s", %s);' % (unit, unit, func)
    open(p, "w", encoding="utf-8", newline="\n").write(s.replace(body, stub, 1))


# Symbols matched C names that the asm never shows (it reaches them as base + offset of another
# symbol), one row per object: the same object's name in each unit.
EQUIV = [
]


def sym_addr(name):
    m = re.match(r"D_([0-9A-F]{8})$", name)
    return int(m.group(1), 16) if m else None


def unit_knows(unit, name):
    """True if UNIT's header declares NAME or its data asm defines it."""
    if re.search(r"\b%s\b" % name, open(os.path.join(ROOT, "include", unit + ".h"), encoding="utf-8").read()):
        return True
    for d in glob.glob(os.path.join(ROOT, "asm", "USA", unit, "data", "*.s")):
        if re.search(r"^dlabel %s\b" % name, open(d, encoding="utf-8").read(), re.M):
            return True
    return False


def infer_bases(body, mapping, unit):
    """C names the asm never shows (reached as another symbol + offset): place them by the offset
    from the nearest mapped symbol, if the target unit knows a symbol at that address."""
    for x in sorted({x for x in SYM.findall(body) if x.startswith("D_") and x not in mapping}):
        a = sym_addr(x)
        if a is None:
            continue
        best = None
        for s_, t_ in mapping.items():
            as_, at_ = sym_addr(s_), sym_addr(t_)
            if as_ is None or at_ is None or abs(a - as_) > 0x1000:
                continue
            cand = "D_%08X" % (at_ + (a - as_))
            if best is None or abs(a - as_) < best[0]:
                best = (abs(a - as_), cand)
        if best and unit_knows(unit, best[1]):
            mapping[x] = best[1]
            print("   %s placed as %s (by offset)" % (x, best[1]))


def extern_type(text, sym):
    m = re.search(r"^extern\s+(?:struct\s+)?([A-Za-z_]\w*)\s*\**\s*%s\b" % sym, text, re.M)
    return m.group(1) if m else None


def map_types(src, unit, body, mapping):
    """Struct names in the body that the two headers spell differently for the same data."""
    sh = open(os.path.join(ROOT, "include", src + ".h"), encoding="utf-8").read()
    th = open(os.path.join(ROOT, "include", unit + ".h"), encoding="utf-8").read()
    types = {}

    def note(ts, tt):
        if ts in BASIC or (ts and ts.startswith("Msn")) or (tt and tt.startswith("Msn")):
            return  # include/mission.h types are the same in every unit
        if ts and tt and ts != tt and re.search(r"\b%s\b" % ts, body):
            if types.setdefault(ts, tt) != tt:
                print("   warning: type %s maps to both %s and %s" % (ts, types[ts], tt))

    sc = tc = None
    for s_, t_ in mapping.items():
        if s_.startswith("D_"):
            note(extern_type(sh, s_), extern_type(th, t_))
        elif s_.startswith("func_"):
            # a callee (or the function itself) declared in both headers: its parameter and
            # return types name the same data
            ps, pt = proto_types(sh, s_), proto_types(th, t_)
            if not (ps and pt):
                # else its definitions, when both units have one in C
                if sc is None:
                    sc = open(os.path.join(ROOT, "src", src, src + ".c"), encoding="utf-8").read()
                    tc = open(os.path.join(ROOT, "src", unit, unit + ".c"), encoding="utf-8").read()
                ps, pt = ps or def_types(sc, s_), pt or def_types(tc, t_)
            if ps and pt and len(ps) == len(pt):
                for a, b in zip(ps, pt):
                    note(a, b)
    return types


BASIC = {"void", "char", "short", "int", "long", "unsigned", "signed", "float", "double", "struct",
         "s8", "u8", "s16", "u16", "s32", "u32", "s64", "u64", "f32", "f64", "const", "volatile"}


def proto_types(text, func):
    """The struct-like type names of FUNC's prototype in TEXT: [return, param1, ...] (None for basic)."""
    m = re.search(r"^([^\n;{}#(]*?)\b%s\(([^;{]*)\);" % re.escape(func), text, re.M)
    if not m:
        return None
    parts = [m.group(1)] + ([] if m.group(2).strip() in ("", "void") else m.group(2).split(","))
    out = []
    for i, part in enumerate(parts):
        words = re.findall(r"[A-Za-z_]\w*", part)
        if i > 0 and words:
            words = words[:-1]  # drop the parameter name
        names = [w for w in words if w not in BASIC]
        basic = [w for w in words if w in BASIC and w not in ("const", "volatile", "struct")]
        out.append(names[0] if names else (basic[-1] if len(basic) == 1 else None))
    return out


def def_types(text, func):
    """proto_types for FUNC's definition in a C file (a line that starts with its head)."""
    m = re.search(r"^(?![ \t])([^\n;{}#(=]*?)\b%s\(([^;{]*)\)\s*\{" % re.escape(func), text, re.M)
    if not m:
        return None
    return proto_types("%s%s(%s);" % (m.group(1), func, m.group(2)), func)


def port(src, func, body, unit, twin, mapping):
    mapping = dict(mapping)
    for row in EQUIV:
        if src in row and unit in row:
            mapping.setdefault(row[src], row[unit])
    if src != unit:
        infer_bases(body, mapping, unit)
    new = SYM.sub(lambda m: mapping.get(m.group(1), m.group(1)), body)
    if src != unit:
        for ts, tt in map_types(src, unit, body, mapping).items():
            new = re.sub(r"\b%s\b" % ts, tt, new)
            print("   type %s -> %s" % (ts, tt))
    proto = header_proto(unit, twin)
    if proto and ";" in new.split("{", 1)[0]:
        # K&R: callers pass fewer arguments than the definition takes; keep its head and make
        # the twin's prototype argument-less like the source unit's
        h = os.path.join(ROOT, "include", unit + ".h")
        t = open(h, encoding="utf-8").read()
        bare = proto[:proto.index("(")] + "()"
        sh = open(os.path.join(ROOT, "include", src + ".h"), encoding="utf-8").read()
        comment = re.search(r"\b%s\(\);([^\n]*)" % re.escape(func), sh)
        t = t.replace(proto + ";", bare + ";" + (comment.group(1) if comment else ""), 1)
        open(h, "w", encoding="utf-8", newline="\n").write(t)
        print("   %s: K&R definition; include/%s.h prototype made argument-less" % (twin, unit))
    elif proto and proto.replace(" ", "").endswith("()"):
        print("   %s: include/%s.h declares it without parameters; the definition keeps its head"
              % (twin, unit))
    elif proto and unnamed_params(proto):
        print("   %s: include/%s.h leaves its parameters unnamed; the definition keeps its head"
              % (twin, unit))
    elif proto and re.search(r"\bMsn\w+\b", new.split("{", 1)[0]):
        # the definition uses the fork's mission types (include/mission.h), which no unit header
        # names: the twin's prototype takes the definition's head instead of the other way round
        head = " ".join(new.split("{", 1)[0].split())
        head = head[head.rindex("*/") + 2:].strip() if "*/" in head else head
        if " ".join(proto.split()) != head:
            h = os.path.join(ROOT, "include", unit + ".h")
            t = open(h, encoding="utf-8").read()
            t = t.replace(proto + ";", head + ";", 1)
            open(h, "w", encoding="utf-8", newline="\n").write(t)
            print("   %s: include/%s.h prototype rewritten with the fork types" % (twin, unit))
    elif proto:
        head, rest = new.split("{", 1)
        if " ".join(head.split()) != " ".join(proto.split()):
            print("   %s: signature taken from include/%s.h: %s" % (twin, unit, proto))
            old_names, new_names = param_names(head), param_names(proto)
            if len(old_names) == len(new_names):
                ren = dict(zip(old_names, new_names))
                # not after "->" or ".": a member may share a parameter's name (p->id)
                rest = re.sub(r"(?<!->)(?<!\.)\b[A-Za-z_]\w*\b",
                              lambda m: ren.get(m.group(0), m.group(0)), rest)
            else:
                print("   warning: parameter count differs, names left as is")
            new = proto + " {" + rest
    unmapped = sorted({x for x in SYM.findall(body) if x not in mapping})
    if unmapped:
        print("   warning: C names with no asm counterpart, left as is: %s" % unmapped)
    p = os.path.join(ROOT, "src", unit, unit + ".c")
    s = open(p, encoding="utf-8").read()
    old = 'INCLUDE_ASM("asm/USA/%s/nonmatchings/%s", %s);' % (unit, unit, twin)
    if s.count(old) != 1:
        print("   %s: INCLUDE_ASM line not found (already ported?)" % twin)
        return False
    open(p, "w", encoding="utf-8", newline="\n").write(s.replace(old, new))
    if src != unit:
        copy_externs(src, unit, body, mapping)
    return True


def verify(unit, func):
    import subprocess
    r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "funcdiff.py"), unit, func],
                       cwd=ROOT, capture_output=True, text=True)
    return r.returncode == 0


def copy_externs(src, unit, body, mapping):
    """Declare in include/UNIT.h the data the ported body uses, copied from include/SRC.h."""
    sh = open(os.path.join(ROOT, "include", src + ".h"), encoding="utf-8").read().replace("\r", "")
    hp = os.path.join(ROOT, "include", unit + ".h")
    th = open(hp, encoding="utf-8").read().replace("\r", "")
    add = []
    for sym in sorted({x for x in SYM.findall(body) if x.startswith("D_")}):
        tgt = mapping.get(sym)
        if not tgt or re.search(r"\b%s\b" % tgt, th):
            continue
        m = re.search(r"^extern [^;\n]*\b%s\b[^;\n]*;" % sym, sh, re.M)
        if not m:
            print("   warning: no extern for %s in include/%s.h" % (sym, src))
            continue
        add.append(re.sub(r"\b%s\b" % sym, tgt, m.group(0)))
    for sym in sorted({x for x in SYM.findall(body) if x.startswith("func_")}):
        tgt = mapping.get(sym)
        if not tgt or re.search(r"\b%s\s*\(" % tgt, th):
            continue
        m = re.search(r"^[^\n;{}#]*\b%s\([^;{]*\);" % sym, sh, re.M)
        if not m:
            continue
        words = set(re.findall(r"[A-Za-z_]\w*", m.group(0).split(sym)[0] + m.group(0).split(sym, 1)[1]))
        if any(w not in BASIC and not w.startswith("Msn") and not w.startswith("arg") and w != "void" for w in words - {sym}):
            continue  # upstream's types: the twin's unit may spell them differently
        add.append(re.sub(r"\b%s\b" % sym, tgt, m.group(0)))
    if '"render.h"' in sh and '"render.h"' not in th:
        th = th.replace('#include "common.h"\n', '#include "common.h"\n#include "render.h"\n', 1)
    if add:
        tag = "/* @externs: GTE render paths (fork) */"
        end = "#endif /* %s_H */" % unit.upper()
        if tag in th:
            th = th.replace(tag + "\n", tag + "\n" + "\n".join(add) + "\n", 1)
        else:
            th = th.replace(end, tag + "\n" + "\n".join(add) + "\n\n" + end)
        print("   include/%s.h: %s" % (unit, ", ".join(a.split()[-1] for a in add)))
    open(hp, "w", encoding="utf-8", newline="\n").write(th)


if __name__ == "__main__":
    sys.exit(main())
