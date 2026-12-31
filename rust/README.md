# The kernel as a Rust crate

The lending rules of [Lendhouse](../README.md) in plain Rust: `no_std`, without a dependency, an allocation or `unsafe`. **Experimental, and not for real funds.**

`src` is made from [`kernel/src`](../kernel/src), which Rattle's prover checks. [`tools/to_rust.py`](../tools/to_rust.py) leaves out what only the proofs use, and `check.sh` refuses a copy that isn't up to date. **No proof covers that step, or what Rust's compiler makes of it.** Tests do: [`tests/ledger.rs`](tests/ledger.rs) is a small market in memory, which has to agree on every step with a reference that was written from the [rules](../docs/kernel.md) and not from this code.

```toml
[dependencies]
lendhouse-kernel = { git = "https://github.com/RattleSolana/lendhouse", tag = "v0.1.0" }
```

It isn't on crates.io. What a program has to do for the rules to mean anything is in [the guide](../docs/building.md). The proofs also state what each function needs, and plain Rust doesn't check that: a stored `Pool` has to pass `sound`, which `valid` includes. After an error, throw away the value that you called on, since it may be half changed. Build with `overflow-checks = true`.

```bash
cargo test --manifest-path rust/Cargo.toml
```
