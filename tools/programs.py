"""The programs of this repository, from `programs/list`, and what each brings with it:

    faults/code.py    faults of its source: tools/proof_mutations.py and tests/rustc/mutations.py
    faults/model.py   faults of its model: tools/mutations.py
    faults/file.py    faults of its proved file: solana/joined/broken.py
    rustc/            its wrapper in Rust, and `crates`, what that is made of: tests/rustc/build.sh
    test.sh           its tests, for a build of it

`python3 tools/programs.py` prints the names, each after those that it uses.
"""
import pathlib
import runpy
import sys
import types

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True


def uses(root=REPO):
    """Each program, with the programs that it uses"""
    lines = [line.split() for line in (root / "programs/list").read_text().splitlines() if line and not line.startswith("#")]
    found = {name: rest for name, *rest in lines}
    folders = {path.name for path in (root / "programs").iterdir() if path.is_dir()}
    seen = set()
    for name, below in found.items():
        if name not in folders or not set(below) <= seen:
            sys.exit(f"programs/list: {name} isn't there, or stands before what it uses")
        seen.add(name)
    if forgotten := folders - seen:
        sys.exit(f"programs/list: without {', '.join(sorted(forgotten))}")
    return found


def faults(folder, kind):
    """The names that `faults/KIND.py` in this folder defines"""
    sys.path.insert(0, str(REPO / "tests"))
    try:
        return types.SimpleNamespace(**runpy.run_path(str(REPO / folder / f"faults/{kind}.py")))
    finally:
        sys.path.pop(0)


if __name__ == "__main__":
    print(*uses())
