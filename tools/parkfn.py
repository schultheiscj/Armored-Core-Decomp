"""parkfn.py UNIT FUNC OUT: save FUNC's C (with its leading comment) to OUT and restore its INCLUDE_ASM."""
import sys
unit, func, out = sys.argv[1:4]
sub = '1664' if unit == 'main' else unit  # the main executable's source and asm are named after 1664.c
c = 'src/%s/%s.c' % (unit, sub)
s = open(c, encoding='utf-8').read()
import re
m = None
for m in re.finditer(r'^[A-Za-z][^\n;]*\b%s\(' % re.escape(func), s, re.M):
    # skip an in-file prototype (`void f();`): the parameter list's closing paren is followed by `;` or `,`
    depth, k = 1, m.end()
    while depth and k < len(s):
        depth += {'(': 1, ')': -1}.get(s[k], 0)
        k += 1
    if s[k:].lstrip()[:1] not in (';', ','):
        break
    m = None
if m is None:
    kind = re.search(r'^(INCLUDE_ASM|ASM_SOURCE)\("[^"]+", %s\);' % re.escape(func), s, re.M)
    sys.exit('%s is %s in %s: nothing to park' % (func, kind.group(1), c) if kind
             else 'no C definition of %s in %s' % (func, c))
i = m.start()
k = s.rfind('/*', 0, i)
if k != -1 and s[k:i].count('*/') == 1 and s.rfind('}\n', 0, i) < k and s.rfind(';\n', 0, i) < k:
    i = k
j = s.index('\n}\n', m.start()) + 2
open(out, 'w', encoding='utf-8', newline='\n').write(s[i:j])
s = s[:i] + 'INCLUDE_ASM("asm/USA/%s/nonmatchings/%s", %s);' % (unit, sub, func) + s[j:]
open(c, 'w', encoding='utf-8', newline='\n').write(s)
print('parked', func)
