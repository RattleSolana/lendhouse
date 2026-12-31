#!/usr/bin/env python3
"""Refuses a kernel that knows anything of a program, and any dependency that goes the wrong way.

It finds what one might add without thinking. It can't know program code that speaks of nothing by its name.

    layers.py            checks the repository, and that it refuses copies which break a rule
    layers.py ROOT       only checks the copy at ROOT

The kernel uses nothing but Rattle's and AnTT's own libraries. What the programs share uses the kernel's model only, and
no program. The kernel's Rust crate depends on nothing. A program uses another only if `programs/list` says so. Nothing uses an `archive`, if there is one.
"""
import pathlib
import re
import shutil
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "tools"))
import programs  # noqa: E402

# What a package may depend on, besides itself: the first line that fits its folder counts.
USES = programs.uses()
ALLOWED = [
    ("kernel", []),
    ("solana", ["kernel/model", "solana"]),
    *((f"programs/{name}", ["kernel", "solana", *(f"programs/{below}" for below in USES[name])]) for name in USES),
    ("tests", ["kernel", "solana", "programs"]),
]
# A name in a source file, as a crate, as a library of AnTT, or as a crate's specs, and where that is
NAMES = {
    "kernel": "kernel", "accounts": "solana/accounts", "onchain": "solana/onchain", "heapless": "solana/heapless",
    "lendhouse": "kernel/model", "solana": "solana/accounts/model", **{name: f"programs/{name}" for name in USES},
}
# All that a file of the kernel may name besides its model: the languages' own libraries, and what Rattle makes of the kernel
LANGUAGE = {".rt": {"core", "crate", "self", "super"}, ".antt": {"Prim", "Rattle", "RattleGenerated", "native", "std"}}
# What the kernel's code, specification and model may not speak of. Comments may say what is left to a program. In the model
# `slot` and `Program` have other meanings: an entry's place, and whatever is around the kernel.
FOREIGN = re.compile(r"account|address|pubkey|signer|signature|token|lamport|solana|sysvar|instruction|authority|owner|admin|epoch|wallet|\bpdas?\b|\binvoke|\bseeds?\b|discriminator|\bread_u\d", re.I)
# The only files that the kernel has, the crates of Rattle that its proofs may name, and the modules that its code may
FILES = re.compile(r"kernel/(BUILD\.bazel|pins\.sha256|model/(BUILD\.bazel|theorems\.txt|antt-project(\.bazel)?\.json|src/\w+\.antt)|src/\w+\.rt|(proofs|specs)/\w+\.antt)")
CRATES, MODULES = {"core", "kernel"}, {"codes", "crate"}
CODE_ONLY = re.compile(r"\bslots?\b|program", re.I)


def within(path, folders):
    return any(path == folder or path.startswith(folder + "/") for folder in folders)


def uncommented(file):
    text = file.read_text()
    if file.suffix == ".antt":
        return re.sub(r"--.*", "", text)
    return re.sub(r"//.*", "", re.sub(r'"[^"\n]*"', '""', text))


def faults(root):
    found = []
    sources = [p for top in ("kernel", "solana", "programs", "tests") for p in (root / top).rglob("*")
               if p.is_file() and p != root / "programs/list" and (top == "kernel" or not {"node_modules", "target", "build"} & set(p.parts))]
    for file in sources:
        where = str(file.relative_to(root))
        folder = str(file.parent.relative_to(root))
        own, allowed = next((top, below) for top, below in ALLOWED if within(folder, [top]))
        used = set()
        if own == "kernel" and not FILES.fullmatch(where):
            found.append(f"{where}: isn't a file that the kernel has")
            continue
        if file.name == "BUILD.bazel":
            text = re.sub(r"#.*", "", file.read_text())
            used = set(re.findall(r"""["'](?:@@?)?//([\w/-]+)""", text))
            outside = [x for x in re.findall(r"""["']@@?([\w.+~-]+)""", text) if x not in ("rattle", "rules_rust")]
            found += [f"{where}: uses @{x}" for x in outside]
            found += [f"{where}: loads {x}" for x in re.findall(r"""\bload\s*\(\s*["']([^"']*)""", text) if own == "kernel" and not x.startswith("@rattle//")]
        elif file.name.startswith("antt-project"):
            for mount in re.findall(r'": "((?:\.\./)+[^"]*|/[^"]*)"', file.read_text()):
                path = (file.parent / mount).resolve() if ".toolchain" not in mount and "antt/lib" not in mount else None
                if path and path.is_relative_to(root.resolve()):
                    used.add(str(path.relative_to(root.resolve())))
                elif path:
                    found.append(f"{where}: mounts {mount}")
        elif file.suffix in (".rt", ".antt"):
            text = uncommented(file)
            words = set(re.findall(r"\bRattle\.(\w+)\.", text)) | set(re.findall(r"\b(?:from|use) (\w+)[.: ]", text))
            words |= set(re.findall(r"(?<![\w.])(\w+)::\w", text)) if file.suffix == ".rt" else set()
            used = {NAMES[w] for w in words if w in NAMES}
            named = set() if own != "kernel" else set(re.findall(r"^\s*(?:pub )?(?:use|extern crate) (\w+)" if file.suffix == ".rt" else r"^\s*(?:pub )?(?:from|use) (\w+)", text, re.M))
            found += [f"{where}: uses {x}" for x in sorted(named - NAMES.keys() - LANGUAGE[file.suffix])]
            if own == "kernel":
                paths = re.findall(r"::\s*([a-z]\w*)|(?<![\w:])([a-z]\w*)\s*::", text) if file.suffix == ".rt" else []
                # In `codes::NAME` the first is the module, and in `::name` the root of a path of its own.
                found += [f"{where}: uses {x or y}" for x, y in paths if (x or y) not in MODULES]
                found += [f"{where}: uses Rattle.{x}" for x in re.findall(r"\bRattle\.(\w+)", text) if file.suffix == ".antt" and x not in CRATES]
        found += [f"{where}: uses {x}" for x in sorted(used) if not within(x, [own, "visibility", *allowed])]
        if own == "kernel" and file.suffix in (".rt", ".antt"):
            for number, line in enumerate(uncommented(file).splitlines(), 1):
                if word := FOREIGN.search(line) or (within(folder, ["kernel/src"]) and CODE_ONLY.search(line)):
                    found.append(f"{where}:{number}: the kernel speaks of `{word[0]}`")
    crate = (root / "rust/Cargo.toml").read_text()
    if re.search(r"^\[(?!package\]|lib\]|dependencies\]\s*(?:\[|\Z))[^\]]*\]", crate, re.M):
        found.append("rust/Cargo.toml: has a dependency")
    return found


# Copies with one fault each: the file, and what is added at its end
BROKEN = [
    ("kernel/BUILD.bazel", 'x = "//solana/accounts"\n'),
    ("kernel/BUILD.bazel", 'x = "@solana_program//:sdk"\n'),
    ("kernel/BUILD.bazel", "x = '//solana/accounts'\n"),
    ("kernel/BUILD.bazel", 'x = "@borsh"\n'),
    ("kernel/BUILD.bazel", 'x = "@@crates//:borsh"\n'),
    ("kernel/src/lib.rt", "use pinocchio::view::View;\n"),
    ("kernel/src/lib.rt", "extern crate borsh;\n"),
    ("kernel/BUILD.bazel", 'load(":defs.bzl", "DEPS")\n'),
    ("kernel/defs.bzl", 'DEPS = ["//solana/accounts"]\n'),
    ("kernel/build/more.rt", "fn more() {}\n"),
    ("kernel/src/more.rs", "fn more() {}\n"),
    ("kernel/src/lib.rt", "use ::pinocchio::view::View;\n"),
    ("kernel/src/lib.rt", "use {pinocchio::view::View};\n"),
    ("kernel/src/lib.rt", "pub(crate) use pinocchio::view::View;\n"),
    ("kernel/src/lib.rt", "fn more(x: pinocchio::view::View) {}\n"),
    ("kernel/src/lib.rt", 'const X: &str = "//"; use pinocchio::view::View;\n'),
    ("kernel/src/lib.rt", "pub struct Wallet { pub key: [u8; 32] }\n"),
    ("kernel/src/lib.rt", "fn more(raw: &[u8]) -> u64 { read_u64(raw, 8) }\n"),
    ("kernel/proofs/Pools.antt", "use Rattle.pinocchio.types.View\n"),
    ("kernel/src/ledger.rt", "pub struct Vault { pub authority: [u8; 32] }\n"),
    ("kernel/model/src/Spec.antt", "lamports : ℕ\n"),
    ("kernel/model/src/Spec.antt", "from Sbpf.Machine use run\n"),
    ("kernel/specs/Lib.antt", "signer : ℕ\n"),
    ("kernel/model/antt-project.json", '{"solana": "../../solana/accounts/model"}\n'),
    ("kernel/src/ledger.rt", "use accounts::view::View;\n"),
    ("kernel/src/ledger.rt", "pub struct Vault { pub owner: Pubkey }\n"),
    ("kernel/src/ledger.rt", "const SLOTS: u64 = slot;\n"),
    ("kernel/model/src/Spec.antt", "from market.Chain use Kind\n"),
    ("kernel/specs/Lib.antt", "use Rattle.accounts.types as account_types\n"),
    ("rust/Cargo.toml", 'solana-program = "3"\n'),
]
for name in USES:
    BROKEN += [("solana/accounts/src/view.rt", f"use {name}::codes;\n"), ("solana/onchain/BUILD.bazel", f'x = "//programs/{name}"\n')]
    for other in USES:
        if other != name and other not in USES[name]:
            BROKEN += [(f"programs/{name}/src/lib.rt", f"use {other}::layout;\n"), (f"programs/{name}/model/src/Lib.antt", f"from {other}.Spec use Rule\n")]


def main():
    if len(sys.argv) > 1:
        sys.exit("\n".join(faults(pathlib.Path(sys.argv[1]))) or None)
    if found := faults(REPO):
        sys.exit("\n".join(found))
    with tempfile.TemporaryDirectory() as folder:
        copy = pathlib.Path(folder)
        for top in ("kernel", "rust", "solana", "programs", "tests"):
            shutil.copytree(REPO / top, copy / top, ignore=shutil.ignore_patterns("target", "build", "evidence", "node_modules", "*.so"), symlinks=True)
        for name, added in BROKEN:
            path = copy / name
            text = path.read_text() if path.exists() else None
            path.parent.mkdir(exist_ok=True)
            path.write_text((text or "") + added)
            refused = faults(copy)
            path.unlink() if text is None else path.write_text(text)
            if not refused:
                sys.exit(f"a copy with `{added.strip()}` in {name} is accepted")
    print(f"The layers hold, and {len(BROKEN)} copies that break one are refused.")


main()
