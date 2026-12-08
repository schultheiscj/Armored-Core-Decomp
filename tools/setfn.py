"""setfn.py UNIT FUNC BODYFILE: make BODYFILE (one definition, optional leading comment) the only
definition of FUNC in src/UNIT/UNIT.c, replacing whatever is there now: an INCLUDE_ASM line, one
definition, or a run of pasted variant definitions separated by //--- lines (with their comments).
"""
import re
import sys

unit, func, bodyf = sys.argv[1:4]
body = open(bodyf, encoding='utf-8').read().split('//---\n')[0].strip()
sub = '1664' if unit == 'main' else unit  # the main executable's source and asm are named after 1664.c
p = 'src/%s/%s.c' % (unit, sub)
s = open(p, encoding='utf-8').read()
stub = 'INCLUDE_ASM("asm/USA/%s/nonmatchings/%s", %s);' % (unit, sub, func)
if stub in s:
    s = s.replace(stub, body, 1)
else:
    defs = [m for m in re.finditer(r'^(?![ \t/*])[^\n;{}#()=]*\b%s\([^;{]*\)(?:\n[ \t]+[^;{}()\n]*;)*\s*\{'
                                   % re.escape(func), s, re.M)]
    if not defs:
        sys.exit('no definition or INCLUDE_ASM for %s' % func)
    start = defs[0].start()
    # take a comment block directly above the first definition along
    k = s.rfind('/*', 0, start)
    if k != -1 and s[k:start].rstrip().endswith('*/') and s[k:start].count('*/') == 1 and '}' not in s[k:start]:
        start = k
    # the end: the closing brace of the last definition, plus any //--- separators in between
    last = defs[-1]
    i = s.index('{', last.end() - 1)
    depth = 0
    for j in range(i, len(s)):
        if s[j] == '{':
            depth += 1
        elif s[j] == '}':
            depth -= 1
            if depth == 0:
                break
    end = j + 1
    s = s[:start] + body + s[end:]
s = re.sub(r'\n//---\n', '\n', s)
open(p, 'w', encoding='utf-8', newline='\n').write(s)
print('set', func)
