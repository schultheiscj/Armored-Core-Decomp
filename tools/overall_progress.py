"""overall_progress.py [REV ...]: the decomp's matched share at each revision (default HEAD).

Measured on upstream's own scope, the function list in progress/report.json (2,256,356 bytes of
code, 5,786 functions; the README's headline is the function count). A listed function counts as
unmatched while its unit's .c has an INCLUDE_ASM for it, sized from its asm file's `nonmatching`
line (the report's size when that line has none), so the splat output under asm/ must be present.
A function the .c includes through ASM_SOURCE (hand-written assembly restored as source under
src/, no C behind it) is a class of its own: "decompiled C" leaves it out, "with asm source"
adds it, which is what upstream's objdiff report would call matched. The 526 main-executable
functions (103 KB) the report leaves out are shown separately and not counted. Run from the
repository root.
"""
import json
import os
import re
import subprocess
import sys

rep = json.load(open('progress/report.json'))
inscope = {}
for u in rep['units']:
    for fn in u.get('functions', []):
        inscope[(u['name'].split('/')[0], fn['name'])] = int(fn.get('size', 0))
TOTAL = int(rep['measures']['total_code'])
NF = int(rep['measures']['total_functions'])
for rev in sys.argv[1:] or ['HEAD']:
    files = subprocess.run(['git', 'ls-tree', '-r', '--name-only', rev, 'src'], capture_output=True,
                           text=True).stdout.split()
    ib = ic = ob = oc = hb = hc = 0
    for f in files:
        if not f.endswith('.c'):
            continue
        t = subprocess.run(['git', 'show', '%s:%s' % (rev, f)], capture_output=True, text=True,
                           encoding='utf-8', errors='replace').stdout
        for d, fn in re.findall(r'^ASM_SOURCE\("([^"]+)", ([A-Za-z0-9_]+)\);', t, re.M):
            k = (d.split('/')[1], fn)
            if k in inscope:
                hb += inscope[k]
                hc += 1
        for d, fn in re.findall(r'INCLUDE_ASM\("([^"]+)", ([A-Za-z0-9_]+)\);', t):
            p = os.path.join(d, fn + '.s')
            if not os.path.exists(p):  # an older revision's stub whose asm a re-split moved to matchings/
                p = os.path.join(d.replace('/nonmatchings/', '/matchings/'), fn + '.s')
            m = os.path.exists(p) and re.search(r'nonmatching\s+\S+,\s*(0x[0-9A-Fa-f]+)',
                                                open(p, encoding='utf-8', errors='replace').read())
            sz = int(m.group(1), 16) if m else inscope.get((d.split('/')[2], fn), 0)
            if (d.split('/')[2], fn) in inscope:
                ib += sz
                ic += 1
            else:
                ob += sz
                oc += 1
    cb, cf = TOTAL - ib - hb, NF - ic - hc
    print('%-9s decompiled C: code %7d/%d = %5.2f%%   functions %4d/%d = %5.2f%%' % (rev[:9], cb, TOTAL, 100.0 * cb / TOTAL, cf, NF, 100.0 * cf / NF))
    print('%-9s with asm source (%d hand-written, %d bytes): code %7d/%d = %5.2f%%   functions %4d/%d = %5.2f%%'
          % ('', hc, hb, cb + hb, TOTAL, 100.0 * (cb + hb) / TOTAL, cf + hc, NF, 100.0 * (cf + hc) / NF))
    print('%-9s still INCLUDE_ASM: %d functions, %d bytes   (outside the report: %d functions, %d bytes still asm)' % ('', ic, ib, oc, ob))
