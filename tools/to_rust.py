#!/usr/bin/env python3
"""Turns a Rattle crate's sources into Rust, by leaving out what only its proofs use.

    to_rust.py SRC OUT              for the tests of the programs
    to_rust.py --crate SRC OUT      for people: with the comments, and types that can be compared and printed
    to_rust.py --check SRC OUT      only checks that OUT has what --crate would write

It only ever deletes: contract clauses, `ghost` items, `prove!`, and the attributes that Rust doesn't
know. A deleted part becomes spaces, so lines and columns stay. No proof covers this step, so it
refuses anything that it doesn't expect, and the two builds are compared by tests. For a crate it also derives `Debug`,
`PartialEq` and `Eq`, which the kernel doesn't use.
"""
import pathlib
import re
import sys

CLAUSES = r"(?:requires|ensures|panics_only_if)"
ATTRIBUTES = re.compile(r"#!?\[(?:total|never_panics|partial|targets\([^)]*\)|derive\(Drop\))\]")


def blank(text):
    return re.sub(r"[^\n]", " ", text)


def close(text, start):
    """The place after the brace that closes the one at `start`."""
    depth = 0
    for i in range(start, len(text)):
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        if depth == 0:
            return i + 1
    sys.exit("a brace isn't closed")


def convert(text, name, readable=False):
    """The code as Rust. Every place stays where it was, unless it is to be readable."""
    source, gone = text, []
    if '"' in re.sub(r'targets\("[^"]*"\)', "", re.sub(r"//.*", "", text)) or "/*" in text:
        sys.exit(f"{name}: strings and block comments aren't expected")
    # Comments may hold braces, so they go first.
    text = re.sub(r"//.*", lambda m: blank(m.group()), text)
    text = ATTRIBUTES.sub(lambda m: blank(m.group()), text)
    text = re.sub(r", Drop(?=\)\])", "      ", text)
    text = re.sub(r"(?<=[(\s])Drop, (?=\w)", "      ", text)
    start = re.compile(rf"(?m)^[ \t]+{CLAUSES}(?: \w+)? (?=\{{)|^[ \t]*ghost (?:\w+: )?(?=\{{)|^[ \t]*prove! (?=\{{)")
    while found := start.search(text):
        end = close(text, found.end())
        # What follows a clause ends the method of a trait, and isn't the clause's.
        if text[end:end + 1] in (";", ",") and not re.match(rf"\s*{CLAUSES}\b", found.group()):
            end += 1
        gone.append((found.start(), end))
        text = text[:found.start()] + blank(text[found.start():end]) + text[end:]
    left = re.search(rf"\b({CLAUSES}|ghost|prove!|Drop)\b|[^\x00-\x7f]", text)
    if left:
        sys.exit(f"{name}: `{left.group()}` is left on line {text.count(chr(10), 0, left.start()) + 1}")
    if readable:
        for m in re.finditer(r"//.*", source):
            if not any(a <= m.start() < b for a, b in gone):
                text = text[:m.start()] + m.group() + text[m.end():]
        text = re.sub(r"#\[derive\(Clone, Copy *\)\]", "#[derive(Clone, Copy, Debug, PartialEq, Eq)]", text)
        # A line of which nothing is left goes.
        text = "\n".join(new for old, new in zip(source.split("\n"), text.split("\n")) if new.strip() or not old.strip())
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = re.sub(r"\n *\{\n", " {\n", text)
    return "\n".join(line.rstrip() for line in text.split("\n"))


def main():
    options = [a for a in sys.argv[1:] if a.startswith("--")]
    source, out = (pathlib.Path(a) for a in sys.argv[1:] if not a.startswith("--"))
    if options not in ([], ["--crate"], ["--check"]):
        sys.exit(__doc__)
    files = {}
    for path in sorted(source.glob("*.rt")):
        text = convert(path.read_text(), path.name, readable=bool(options))
        if path.name == "lib.rt":
            head, body = re.match(r"((?://!.*\n)*)([\s\S]*)", text).groups()
            text = head + "#![no_std]\n#![forbid(unsafe_code)]\n" + body
        if options:
            text = f"// Made by tools/to_rust.py from the proved {source.parent.name}/src/{path.name}. Change that one.\n" + text
        files[f"{path.stem}.rs"] = text
    if options == ["--check"]:
        there = {path.name: path.read_text() for path in out.glob("*")}
        if there != files:
            sys.exit(f"{out} isn't what tools/to_rust.py --crate makes of {source}")
        return
    out.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (out / name).write_text(text)


main()
