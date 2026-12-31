#!/usr/bin/env python3
"""Breaks the programs on purpose, one rule at a time, builds each broken copy for Solana, and requires
that the comparison with the reference ledger in LiteSVM catches it.

    tests/rustc/mutations.py PROGRAM [NAME-PART]     after tests/rustc/test.sh, which builds the runner
    tests/rustc/mutations.py --there                 only that each fault still has a place

The faults are in the program's faults/code.py, and those of the kernel in tests/kernel_faults.py.

A mutant that no test catches shows a gap in the tests.
"""
import concurrent.futures
import os
import pathlib
import queue
import shutil
import subprocess
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[2]
ROOT = pathlib.Path(os.environ.get("LENDHOUSE_TOOLCHAINS") or pathlib.Path.home() / ".cache/lendhouse")
WORKERS = 3
sys.path[:0] = [str(REPO / "tools"), str(REPO / "tests")]
import kernel_faults  # noqa: E402
import programs  # noqa: E402


def parts(program):
    """The program's faults, and with them those of what it is made of that its tests have to catch too"""
    own = programs.faults(f"programs/{program}", "code")
    return own, own.FAULTS + getattr(own, "BESIDES", []), own.FOLDERS + getattr(own, "BESIDES_FOLDERS", [])


def source(root, folders, file, adapter=None):
    """The only file of this name in these folders, or the program's wrapper in Rust"""
    if file == "adapter":
        return root / f"programs/{adapter}/rustc/{adapter}.rs"
    found = [path for folder in folders if (path := root / folder / "src" / file).exists()]
    assert len(found) == 1, f"{file} is there {len(found)} times"
    return found[0]


def tester(folder, program):
    """Makes a copy of the program in a new folder, and gives a function that breaks it and says if the tests see it."""
    runner = ROOT / "runner/release/litesvm"
    env = {**os.environ, "PLATFORM_TOOLS": str(ROOT / "platform-tools")}
    copy = folder / "copy"
    for part in ("kernel", "solana/accounts", "programs", "tests/rustc", "tools"):
        shutil.copytree(REPO / part, copy / part)
    own, _, folders = parts(program)
    built = {}

    def build(name):
        elf = f"{folder}/{name}.so"
        run = subprocess.run([copy / "tests/rustc/build.sh", name, elf], env=env, capture_output=True, text=True)
        if run.returncode:
            raise RuntimeError(f"doesn't build:\n{run.stderr[-2000:]}")
        return elf

    needed = {word[1:-1] for test in own.TESTS for word in test if word.startswith("{")}
    built.update((name, build(name)) for name in sorted(needed - {program}))

    def caught():
        built[program] = build(program)
        for name, *options in own.TESTS:
            options = [built[word[1:-1]] if word.startswith("{") else word for word in options]
            run = subprocess.run([sys.executable, REPO / name, "--runner", runner, *options], capture_output=True, text=True)
            output = run.stdout + run.stderr
            if run.returncode and not any(word in output for word in ("steps compared", "discrepanc", "mismatch", "MISMATCH", "Mismatch:")):
                raise RuntimeError(f"the harness broke:\n{output[-2000:]}")
            if run.returncode:
                return True
        return False

    def breaks(mutant):
        if mutant is None:
            return caught()
        _, file, old, new = mutant
        path = source(copy, folders, file, program)
        text = path.read_text()
        path.write_text(text.replace(old, new))
        try:
            return caught()
        finally:
            path.write_text(text)

    return breaks


def there(folders, mutants, adapter=None):
    """That each fault still has a place"""
    for name, file, old, _ in mutants:
        path = source(REPO, folders, file, adapter)
        if path.read_text().count(old) != 1:
            sys.exit(f"{name}: its text stands {path.read_text().count(old)} times in {path.name}")


def main():
    program = sys.argv[1]
    if program == "--there":
        there(kernel_faults.FOLDERS, kernel_faults.FAULTS)
        for each in programs.uses():
            _, mutants, folders = parts(each)
            there(folders, mutants, each)
        return
    own, mutants, folders = parts(program)
    wanted = sys.argv[2:] or [""]
    there(folders, mutants, program)
    chosen = [mutant for mutant in mutants if any(part in mutant[0] for part in wanted) and mutant[0] not in getattr(own, "SAME", {})]
    missed = []
    with tempfile.TemporaryDirectory() as folder:
        testers = queue.SimpleQueue()
        for i in range(WORKERS):
            testers.put(tester(pathlib.Path(folder) / str(i), program))

        def run(mutant):
            breaks = testers.get()
            try:
                return mutant, breaks(mutant)
            finally:
                testers.put(breaks)

        if run(None)[1]:
            sys.exit("the program fails before any mutation")
        with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
            for (name, *_), found in pool.map(run, chosen):
                print(f"{'caught' if found else 'NOT CAUGHT'}: {name}", flush=True)
                if not found:
                    missed.append(name)
    if not missed:
        print(f"all {len(chosen)} caught")
    sys.exit(bool(missed))


if __name__ == "__main__":
    main()
