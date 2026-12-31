#!/usr/bin/env python3
"""The lists of theorems: checks that each is there without axioms, and pins the statements.

    theorems.py check CACHE     every theorem of the lists rests on no axiom, and says what is pinned
    theorems.py pin CACHE       writes each package's pins.sha256 after a change on purpose

CACHE is a cache folder that `antt check` filled. A package lists its theorems in model/theorems.txt. A pin covers what
`antt-core --show` prints: the statement, and every definition that it rests on, so that a change of the model shows
too. The sources of the proved packages are pinned without the bodies of their functions, with their `specs` and build
files. Nothing here proves a contract: the builds in check.sh do.
"""
import concurrent.futures
import hashlib
import os
import pathlib
import re
import subprocess
import sys

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "tools"))
import programs  # noqa: E402

# Then whatever else has such a list
PACKAGES = ["kernel", "solana/accounts", *(f"programs/{name}" for name in programs.uses())]
PACKAGES += sorted(folder for file in REPO.glob("tests/*/pins.sha256") if (folder := str(file.parent.relative_to(REPO))) not in PACKAGES)
CORE = REPO / ".toolchain/antt/target/release/antt-core"


def outlines(folder):
    """What a reader of the contracts has to read, for each file of a proved package"""
    if re.search(r"\b(proved|unproved|axioms|lemmas)\b", re.sub(r"#.*", "", (folder / "BUILD.bazel").read_text())):
        sys.exit(f"{folder}/BUILD.bazel leaves something unproved")
    result = {}
    for file in sorted([folder / "BUILD.bazel", *(folder / "specs").rglob("*.antt"), *(folder / "src").rglob("*.rt")]):
        text = file.read_text()
        if file.suffix == ".rt":
            text = re.sub(r"^ *//.*\n", "", text, flags=re.M)
            text = re.sub(r"^( *)((?:pub )?(?:const )?fn [^{;]*?(?:\{$|^(?:(?!^\1\}$).)*?^\1\{$)).*?^\1\}$", r"\1\2}", text, flags=re.M | re.S)
        result[str(file.relative_to(folder))] = hashlib.sha256(text.encode()).hexdigest()
    return result


def statements(names, cache):
    """The hash of what `--show` prints for each name, from one run, which reads the cache once for all of them"""
    shows = [word for name in names for word in ("--show", name)]
    run = subprocess.run([CORE, "--allow-native-ext", "nat", *shows, cache], capture_output=True, text=True)
    text = re.sub(r"^\S*: \d+ modules checked.*\n|^checked: .*\n|^native extensions .*\n", "", run.stdout, flags=re.M)
    # Each part ends with what it rests on, and all with the verdict, or a word on what was too large to print.
    passed = "antt-core: all was accepted, but these are too large to print" in run.stderr or text.endswith("\npassed\n")
    rests = re.findall(r"^-- it rests on .*$", text, flags=re.M)
    *parts, rest = re.split(r"^-- it rests on .*\n", text, flags=re.M)
    ends = all(line.endswith("; axioms: none") for line in rests)
    if run.returncode or not passed or not ends or len(parts) != len(names) or rest not in ("", "passed\n"):
        sys.exit(f"{names}: refused, or one rests on an axiom\n{(run.stdout + run.stderr)[-2000:]}")
    for name, part in zip(names, parts):
        if f'"{name}"' not in part:
            sys.exit(f"{name}: another statement was shown for it")
    return {name: hashlib.sha256(part.replace(cache, "").encode()).hexdigest() for name, part in zip(names, parts)}


def main():
    command, cache = sys.argv[1:]
    changed = []
    for package in PACKAGES:
        folder = REPO / package
        listed = folder / "model/theorems.txt"
        # A line of the list is the property that a theorem is for, and its name.
        lines = listed.read_text().splitlines() if listed.exists() else []
        wanted = sorted({line.split()[1] for line in lines if line and not line.startswith("#")})
        jobs = os.cpu_count()
        with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
            shares = [share for i in range(jobs) if (share := wanted[i::jobs])]
            shown = {name: h for share in pool.map(lambda share: statements(share, cache), shares) for name, h in share.items()}
        pins = {name: shown[name] for name in wanted} | outlines(folder)
        text = "".join(f"{h}  {n}\n" for n, h in pins.items())
        file = folder / "pins.sha256"
        if command == "pin":
            file.write_text(text)
        elif file.read_text() != text:
            old = dict(reversed(line.split("  ")) for line in file.read_text().splitlines())
            changed += [f"{package}: {n}" for n in {**old, **pins} if old.get(n) != pins.get(n)]
        print(f"{package}: {len(wanted)} theorems, and the contracts of {len(pins) - len(wanted)} files", flush=True)
    if changed:
        sys.exit("statements changed:\n" + "\n".join(changed))


main()
