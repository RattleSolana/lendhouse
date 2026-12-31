#!/usr/bin/env python3
"""Collects what a proof rests on, so that the kernel needn't check all of the standard library.

    needed.py OUT FILE.core.antt... -- CACHE...

OUT gets one folder for each cache, with links to those of its modules that the terms in the files name, or that
such a module imports or saw. This isn't trusted: the kernel refuses a proof that names an item which it wasn't given.
"""
import os, re, sys

out, rest = sys.argv[1], sys.argv[2:]
split = rest.index('--')
terms, caches = rest[:split], rest[split + 1:]

HEADER = re.compile(rb'^--@ (module|import|saw) (\S+)', re.M)


def read(path):
    """The module that a file has, and those that it imports, from the lines before its items"""
    lines = []
    with open(path, 'rb') as file:
        for line in file:
            if not line.startswith(b'--@'):
                break
            lines.append(line)
    found = HEADER.findall(b''.join(lines))
    names = [name.decode() for kind, name in found if kind == b'module']
    return names[0] if names else None, {name.decode() for kind, name in found if kind != b'module'}


files = {}
for index, cache in enumerate(caches):
    for folder, inner, names in os.walk(cache):
        inner[:] = [name for name in inner if name != 'records']
        for name in names:
            if name.endswith('.oantt'):
                path = os.path.join(folder, name)
                module, imports = read(path)
                files.setdefault(module, []).append((index, path, imports))

pending = []
for path in terms:
    for name in re.findall(r'"([^"]*)"', open(path).read()):
        parts = name.split('.')
        pending += ['.'.join(parts[:count]) for count in range(1, len(parts))]
seen = set()
while pending:
    module = pending.pop()
    if module in seen or module not in files:
        continue
    seen.add(module)
    for index, path, imports in files[module]:
        folder = f'{out}/{index}'
        os.makedirs(folder, exist_ok=True)
        os.symlink(os.path.realpath(path), f'{folder}/{os.path.basename(path)}')
        pending += imports
size = sum(os.path.getsize(path) for module in seen for _, path, _ in files[module])
print(f'{len(seen)} of {len(files)} modules, {size >> 20} MiB')
