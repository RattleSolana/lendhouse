#!/usr/bin/env python3
"""Breaks the kernel's Rust crate on purpose, one rule at a time, and requires that its tests fail.

    tests/crate_mutations.py [NAME-PART...]     needs Rust

The faults are those of tests/kernel_faults.py that are in the kernel. Each worker has a copy of the crate, made from the broken source.
"""
import os
import pathlib
import queue
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
from kernel_faults import FAULTS  # noqa: E402

STEPS = [("20000", "7"), ("20000", "8")]


def main():
    wanted = sys.argv[1:] or [""]
    faults = [f for f in FAULTS if (REPO / "kernel/src" / f[1]).exists() and any(part in f[0] for part in wanted)]
    with tempfile.TemporaryDirectory() as folder:
        folder = pathlib.Path(folder)
        runs = [folder / f"steps-{seed}" for _, seed in STEPS]
        for (steps, seed), path in zip(STEPS, runs):
            with path.open("w") as file:
                subprocess.run([sys.executable, REPO / "tests/crate_steps.py", "--steps", steps, "--seed", seed], stdout=file, check=True)
        copies = queue.Queue()

        def caught(copy, fault=None):
            source, target = copy / "src", copy / "rust/src"
            path = source / (fault[1] if fault else "lib.rt")
            whole = path.read_text()
            if fault:
                assert whole.count(fault[2]) == 1, f"{fault[0]}: its text stands {whole.count(fault[2])} times in {fault[1]}"
                path.write_text(whole.replace(fault[2], fault[3]))
            try:
                subprocess.run([sys.executable, REPO / "tools/to_rust.py", "--crate", source, target], check=True, capture_output=True)
            finally:
                path.write_text(whole)
            env = {**os.environ, "CARGO_TARGET_DIR": str(copy / "target")}
            cargo = ["cargo", "test", "--quiet", "--locked", "--manifest-path", copy / "rust/Cargo.toml"]
            built = subprocess.run([*cargo, "--no-run"], env=env, capture_output=True, text=True)
            if built.returncode:
                sys.exit(f"{fault and fault[0]}: doesn't build:\n{built.stderr[-2000:]}")
            for path in runs:
                run = subprocess.run(cargo, env={**env, "LEDGER_STEPS": str(path)}, capture_output=True, text=True, timeout=600)
                if run.returncode:
                    if "test result: FAILED" not in run.stdout:
                        sys.exit(f"{fault and fault[0]}: its tests ended without a result:\n{(run.stdout + run.stderr)[-2000:]}")
                    return True
            return False

        def one(fault):
            copy = copies.get()
            try:
                return caught(copy, fault)
            finally:
                copies.put(copy)

        workers = os.cpu_count()
        for number in range(workers):
            copy = folder / f"copy-{number}"
            shutil.copytree(REPO / "kernel/src", copy / "src")
            shutil.copytree(REPO / "rust", copy / "rust", ignore=shutil.ignore_patterns("target"))
            copies.put(copy)
        if one(None):
            sys.exit("the unbroken crate fails")
        missed = 0
        with ThreadPoolExecutor(workers) as pool:
            for fault, found in zip(faults, pool.map(one, faults)):
                print(f"{'caught' if found else 'NOT CAUGHT'}: {fault[0]}", flush=True)
                missed += not found
    print(f"{len(faults) - missed} of {len(faults)} faults of the crate were caught")
    sys.exit(bool(missed))


main()
