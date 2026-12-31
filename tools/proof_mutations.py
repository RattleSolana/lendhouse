#!/usr/bin/env python3
"""Breaks a proved package on purpose, one rule at a time, and requires that the prover refuses each.

    tools/proof_mutations.py kernel|PACKAGE [NAME-PART...]     needs what `tools/bazel.sh` needs
    tools/proof_mutations.py --there                           only that each fault still has a place

A PACKAGE is one of programs/list, or a folder with faults/code.py. The kernel's faults are in tests/kernel_faults.py. This
changes the sources in place, one at a time, and puts them back. They must be committed. It uses the
prover's trials, which open no more goals than a build. A fault that passes shows a gap in the contracts.
"""
import pathlib
import re
import subprocess
import sys

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "tests/rustc"), str(REPO / "tests"), str(REPO / "tools")]
sys.dont_write_bytecode = True
import kernel_faults  # noqa: E402
import programs  # noqa: E402
from mutations import source, there  # noqa: E402

REFUSED = ("has goals that its tactic doesn't prove", "has no field", "/proofs/")


def function(module, text, at):
    """What a trial calls the function that is written around `at`"""
    before = text[:text.index("\n", at + 1)]
    indent, name = re.findall(r"^( *)(?:pub )?fn (\w+)", before, re.M)[-1]
    return f"{module}-impl-{re.findall(r'^impl (?:.* for )?(\w+)', before, re.M)[-1]}-{name}" if indent else f"{module}-{name}"


def trial(target, only=None):
    options = ["--", "--only", only, "--no-callees"] if only else []
    run = subprocess.run([REPO / "tools/bazel.sh", "run", "--ui_event_filters=-info", "--noshow_progress", target, *options],
                         capture_output=True, text=True)
    return run.returncode, run.stdout + run.stderr


def main():
    package = sys.argv[1]
    if package == "--there":
        there(kernel_faults.FOLDERS, kernel_faults.FAULTS)
        for file in sorted([*REPO.glob("programs/*/faults/code.py"), *REPO.glob("tests/*/faults/code.py")]):
            folder = str(file.parents[1].relative_to(REPO))
            faults = programs.faults(folder, "code")
            there(faults.FOLDERS, faults.FAULTS, file.parents[1].name)
        return
    faults = kernel_faults if package == "kernel" else programs.faults(package if "/" in package else f"programs/{package}", "code")
    wide, too_strict = getattr(faults, "WIDE", False), getattr(faults, "TOO_STRICT", ())
    wanted = sys.argv[2:] or [""]
    for folder in faults.FOLDERS:
        if subprocess.run(["git", "status", "--porcelain", REPO / folder / "src"], capture_output=True, text=True).stdout:
            sys.exit(f"{folder}/src has changes that aren't committed")
        code, output = (0, "") if wide else trial(f"//{folder}:{pathlib.Path(folder).name}.dev")
        if code:
            sys.exit(f"{folder} itself doesn't pass:\n{output[-3000:]}")
    refused, passed = 0, []
    for name, file, old, new in faults.FAULTS:
        if file == "adapter" or not any(part in name for part in wanted):
            continue
        path = source(REPO, faults.FOLDERS, file)
        folder = path.parents[1]
        text = path.read_text()
        if text.count(old) != 1:
            sys.exit(f"{name}: the text to replace is there {text.count(old)} times")
        only = function(path.stem, text, text.index(old)) if wide else None
        try:
            path.write_text(text.replace(old, new))
            code, output = trial(f"//{folder.relative_to(REPO)}:{folder.name}.dev", only)
        finally:
            path.write_text(text)
        if name in too_strict:
            if code:
                sys.exit(f"{name}: the prover refuses this now, so take it off the list")
            print(f"for the tests  {name}", flush=True)
            continue
        if not code:
            passed.append(name)
        elif not any(sign in output for sign in REFUSED):
            sys.exit(f"{name}: this isn't the prover's refusal:\n{output[-3000:]}")
        else:
            refused += 1
        print(f"{'refused' if code else 'PASSED '}  {name}", flush=True)
    print(f"{refused} of {refused + len(passed)} faults refused")
    sys.exit(bool(passed))


main()
