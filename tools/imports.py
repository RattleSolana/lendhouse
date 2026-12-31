#!/usr/bin/env python3
"""Writes the import block of the model's AnTT files, from the names that they use.

    imports.py kernel/model/src/Inv.antt ...

AnTT has no glob import between sibling modules. This looks names up in the library's own modules
that come before the file in its folder, and in the table below. It replaces the file's `from`
lines. AnTT resolves the names itself, so a mistake here can only make a check fail.
"""
import json
import pathlib
import re
import sys
import textwrap

LIBRARY = {
    "Prim.Native.Nat": "zero-le min max suc zero ℕ ◌%◌ ◌*◌ ◌+◌ ◌-◌ ◌/◌ ◌<◌ ◌≤◌ ◌^◌",
    "std.Bool": "Bool cond false true not ◌&&◌ ◌||◌",
    "std.List": "List [] ◌++◌ ◌∷◌ map append-nil append_assoc",
    "std.Logic": "inl inr ◌↔◌ ◌⊎◌ ◌≢◌",
    "std.Option": "Option none some",
    "Prim.Former": "",
    "std.Path": "ap refl sym subst ◌∙◌ ◌≡◌",
}
# Read from the toolchain, since they have many lemmas.
NATIVE = pathlib.Path(__file__).resolve().parent.parent / ".toolchain/antt/lib/native/src"
DECLARED = re.compile(r"^\s*(?:(?:abbrev|unfoldable|instance)\s+)?pub\s+(?:(record|data|ruleset)\s+)?([^\s:({]+)")
TOKEN = re.compile(r"[^\s(){},;]+")


def module_of(path):
    parts = path.resolve().parts
    model = next(p for p in path.resolve().parents if p.name == "src").parent
    return json.loads((model / "antt-project.json").read_text())["name"] + "." + ".".join(parts[len(parts) - 1 - parts[::-1].index("src") + 1:])[: -len(".antt")]


def declared(path):
    names, in_record, in_data = [], False, False
    for line in path.read_text().splitlines():
        found = DECLARED.match(line)
        if found and not line.startswith(" "):
            names.append(found.group(2))
            in_data = found.group(1) == "data"
        elif in_data and re.match(r"  \S", line) and " : " in line and not line.lstrip().startswith("--"):
            names += line.split(" : ")[0].split()
        elif line and not line.startswith(" "):
            in_data = False
    return names


def earlier(path):
    """The library's modules that come before this one, in the order of the folder's parent files."""
    source = path.resolve()
    while source.name != "src":
        source = source.parent
    order = []

    def visit(file, folder):
        order.append(file)
        for name in re.findall(r"^pub mod (\w+)$", file.read_text(), re.M):
            visit(folder / f"{name}.antt", folder / name)

    visit(source / "Lib.antt", source)
    result = []
    for file in order:
        if file == path.resolve():
            break
        # Another model has the same names, but what stands beside both is for each.
        # The names of the examples' small chain are the everyday ones of the proofs.
        if file.stem == "Toy" and path.stem not in ("Running", "Witness", "Recovery"):
            continue
        if path.resolve().parent in file.parents or file.parent == source:
            result.append(file)
    return result


def native():
    result = {}
    for name in ("Bool", "List", "Nat"):
        text = (NATIVE / f"{name}.antt").read_text()
        result[f"native.{name}"] = " ".join(dict.fromkeys(
            re.findall(r"^ *(?:abbrev |unfoldable )?pub (?!mod |from |use |record |data |instance )([^\s:({]+)", text, re.M)))
    return result


def operands(name):
    return [part for part in name.split("◌") if part]


def rewrite(path):
    lines = path.read_text().splitlines()
    kept, header, i = [], 0, 0
    while i < len(lines) and lines[i].startswith("--"):
        header += 1
        i += 1
    extra = []
    while i < len(lines) and (re.match(r"(from|use) ", lines[i]) or lines[i].startswith("  ") or not lines[i].strip()):
        if lines[i].startswith("use ") or "-- keep" in lines[i]:
            extra.append(lines[i])
        i += 1
    kept = lines[i:]
    text = "\n".join(re.sub(r"(^|\s)--( .*|$)", "", line) for line in kept)
    uses = re.sub(r"^ +(?:pub )?[\w-]+ : ", " : ", text, flags=re.M)  # a field's or a local name's own line
    uses = re.sub(r"(?<=[{;(\n]) *[\w-]+ = ", " ", uses)
    tokens = set(TOKEN.findall(uses))
    for token in list(tokens):  # `p.0`, `r.field`, `f x.` before a body
        tokens.add(token.split(".")[0])
        tokens.add(token.rstrip("."))
    if re.search(r"(?<![λ\w]) \[\s+(?!\s|\||[^\]]*↦)", text):  # `[ a, b ]` is a list
        tokens |= {"[]", "∷"}
    local = set(declared(path)) | set(re.findall(r"^(?:abbrev |unfoldable )?([^\s:({]+)(?: \{[^}]*\})? :", text, re.M))
    blocks = []
    taken = set(local)
    for file in reversed(earlier(path)):
        names = sorted({n for n in declared(file) if n not in taken and n in tokens})
        taken |= set(names)
        if names:
            blocks.append((module_of(file), names))
    blocks.reverse()
    library = []
    claimed = set(taken)
    for module, names in {**LIBRARY, **native()}.items():
        used = [n for n in names.split() if n not in claimed
                and (n in tokens if "◌" not in n else all(o in tokens for o in operands(n)))]
        claimed |= set(used)
        if used:
            library.append((module, sorted(used)))
    out = lines[:header]
    while out and not out[-1].strip():
        out.pop()
    library.sort()
    for group in (library, blocks):
        for module, names in group:
            line = f"from {module} use {', '.join(names)}"
            if len(line) <= 100:
                out.append(line)
            else:
                out.append(f"from {module} use")
                out += textwrap.wrap(", ".join(names), 96, initial_indent="    ", subsequent_indent="    ",
                                     break_long_words=False, break_on_hyphens=False)
        if group is library:
            out.append("")
    out += extra
    while out and not out[-1].strip():
        out.pop()
    path.write_text("\n".join(out + [""] + kept) + "\n")


for argument in sys.argv[1:]:
    rewrite(pathlib.Path(argument))
