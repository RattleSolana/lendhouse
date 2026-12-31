# The tests

`check.sh` in the root runs all of this but for `rustc/reproduce.sh`, which needs Docker, and `quick.sh`, whose parts it runs by itself. Each file begins with what it does and how to call it.

| What | Where |
|---|---|
| What needs only Python and Rust, without proofs. GitHub runs it on every push | `quick.sh` |
| The models: clean cache, both proof kernels, statements, broken copies | `model.sh` |
| The reference ledger of the kernel, written from the rules and not from the code, and attacks on it | `cross_margin_reference.py`, `test_cross_margin_attacks.py` |
| Cases for the Rust crate, and broken copies of it | `crate_steps.py`, `crate_mutations.py` |
| Everything broken on purpose | `broken.sh`, `kernel_faults.py` |
| Each program's own tests | `../programs/*/test.sh`, with what they share in `run.sh` and `chain.py` |
| The program that talks to LiteSVM or to a validator for the Python tests | `runner/` |
| The same sources built by Rust's compiler, and their broken copies | `rustc/` |
| The model of Solana's machine, against Solana's VM | `../solana/machine/test/compare.py`, by `../solana/check.sh` |
| The log of the last full run | `evidence/` |
