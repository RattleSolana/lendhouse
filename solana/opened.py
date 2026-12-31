#!/usr/bin/env python3
"""Writes the three statements about a program's pieces and its file that AnTT's kernel proves by computing them.

    opened.py CACHE COUNT > pieces.core.antt

AnTT keeps most definitions shut, so its language can't say this without naming every one that the compiler has. The
kernel's own language can: a proof there may assume the symbols of the definitions that it opens. This isn't
trusted, since the kernel checks what it gives.
"""
import os, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor

cache, count = sys.argv[1], int(sys.argv[2])
ANTT = os.environ['ANTT']


def path_of(module):
    return f'{cache}/{module}.oantt'


def show(module):
    return subprocess.run([ANTT, 'print', path_of(module)], capture_output=True, text=True, check=True).stdout


def imports(module):
    with open(path_of(module), 'rb') as file:
        for line in file:
            if not line.startswith(b'--@'):
                return
            words = line.split()
            if words[1] in (b'import', b'saw'):
                yield words[2].decode()


# The compiler's own modules, and the source that it is given
pending, seen = ['Solana.Linker', 'Solana.Loaded', 'Build.Layout', 'Build.Whole', 'Build.File'], set()
while pending:
    module = pending.pop()
    if module not in seen and os.path.exists(path_of(module)):
        seen.add(module)
        pending += imports(module)
with ThreadPoolExecutor(4) as pool:
    symbols = [name for text in pool.map(show, sorted(seen)) for name in re.findall(r'^symbol ("[^"]*")', text, re.M)]
symbols = list(dict.fromkeys(symbols))
print(len(seen), 'modules,', len(symbols), 'definitions', file=sys.stderr)


def is_there(index):
    return f'"std.Path.refl" {{0}} "Build.Pieces.Found" ("Build.Pieces.found" "Build.Pieces.words{index}")'


def bound(names):
    if len(names) == 1:
        return f'Υ {names[0]}'
    half = len(names) // 2
    return f'({bound(names[:half])}) ∧ ({bound(names[half:])})'


each = 'record {}'
for index in range(count - 1, 0, -1):
    each = f'record {{0 = {is_there(index)}; 1 = {each}}}'
print(f'symbol "Final.opened" ≤ {bound(symbols)}\n')
PROOFS = [
    ('starts', 'Pieces.Starts', is_there(0)),
    ('each', 'Pieces.Each', each),
    ('file', 'File.IsTheFile', '"std.Path.refl" {0} ("std.List.Defs.List" {0} "Prim.Native.Nat.ℕ") "Build.Bytes.value"'),
]
for name, statement, proof in PROOFS:
    print(f'"Final.{name}.computed" : [Υ "Final.opened"] → "Build.{statement}"')
    print(f'"Final.{name}.computed" = λ [Υ "Final.opened"]. {proof}')
    print(f'sealed "Final.{name}" : Sub "Build.{statement}" [Υ "Final.opened" ↦ "Final.{name}.computed" *]\n')
