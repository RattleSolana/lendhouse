# Status

Experimental, and not for real funds: Rattle and AnTT are an unaudited research preview, and nobody outside has reviewed this.

**Canonical candidate:** `kernel/`, with `rust/` made from it and the example `programs/minimal`. Revision 12 of [the rules](kernel.md).

**State:** version 0.1.0, and the whole check passed. **Blocker:** none. **Next:** what readers and users find. A new rule needs a reason in [decisions.md](decisions.md).

| Part | State |
|---|---|
| Kernel, in Rattle | Every contract proved: each function does what the model says, refuses only what it refuses, and nothing overflows |
| Rules, in AnTT | [Section 12](kernel.md#12-what-to-prove) proved for every history of a program that keeps the contract. [invariants.md](invariants.md) lists it |
| Rust crate | Made from the same source. Not proved, but tested |
| Lending circle | Proved from the kernel's contract down to the file. That it accepts all that is fine is only tested |
| Compiler for Solana | Proved |

What all of it rests on is in [assumptions.md](assumptions.md).

## Resume the work

1. `tools/setup.sh antt rattle bazel solana` makes the tools at their pinned versions.
2. `./check.sh` reruns everything. `QUICK=1` leaves out the broken copies, and `tests/broken.sh WORK` runs those.
3. `tests/model.sh` checks only the models, and `solana/prove.sh NAME FOLDER` only one program's file.
4. After a change of a statement on purpose, `python3 tools/theorems.py pin CACHE`. After a change of a program's source, prove it again and record the new hash. After a change of `kernel/src`, make the crate again with `tools/to_rust.py`.
5. A last proof of a file takes about 5 GB, so don't run two at once on 16 GB.

## Last full run

30 December 2026, version 0.1.0 before it was published here, revision 12: `./check.sh`, broken copies included, from an empty Bazel cache on 4 cores and 15 GiB, in 2 hours 3 minutes. It ended with "Everything passed." ([log](../tests/evidence/check-all.log), without that machine's folders and Bazel's progress lines). Both of AnTT's kernels accepted the proofs of both files. Only documents and the log changed after it. The Rattle compiler was one that `tools/setup.sh` had built on the same machine a week before.

| File | SHA-256 |
|---|---|
| Lending circle, proved | `58cd4ce03fa36f62509c95159a2b06b72712c7ad4c69d5a8a4a415a14735876e` |
| Stamp, proved | `febc97cfdc51069d64580b4506232f05e05fd2f9e92e40dd6e1400f921fed8a1` |
| Lending circle, built by Rust's compiler: tested, not proved | `9e7cc07f79b39d1b3c68ac23af55b9a88fb03241fdaa7fccba9a07824253b711` |
