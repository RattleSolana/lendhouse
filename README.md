# Lendhouse kernel

A small library of lending rules that anyone can build a program on. It decides how interest grows, what a lender's share is worth, whether a loan is safe, what a liquidator may take, and who bears a loss. One account can hold up to 8 kinds of collateral and owe up to 4 assets, and its health is one sum over all of them.

**Experimental, and not for real funds.** The rules, the code and the example program are proved with [AnTT](https://github.com/anthropics/rattle), a proof checker: a small program has checked, step by step, that the code does what the stated rules say, for all inputs. For the example on Solana that goes down to the bytes, for every run that succeeds: a file that refused everything would keep that proof, so that it accepts what it should is tested. But the tools that check the proofs are a research preview that nobody has audited, nobody outside has reviewed this repository, and no proof says that the rules are good economics. [What the proofs rest on](docs/assumptions.md).

**An AI wrote it.** Claude, a model of Anthropic, wrote the rules, the code, the proofs, the tests and these documents, on the instructions of a person who made the choices about what it should be. The only reviews were by other runs of the same kind of AI ([reviews.md](docs/reviews.md)). So don't take a sentence here on trust: what you can rely on is what [the checks](#run-every-check) show when you run them yourself, and what you have read. If you find a flaw, [SECURITY.md](SECURITY.md) says where to send it.

## The kernel knows of no chain

`kernel/` gets numbers and gives numbers back. It has no accounts, addresses, signers, tokens or clock, and `tools/layers.py` refuses the usual ways in which it could get them. The program around it does the rest. We took that split from [Percolator](https://github.com/aeyakovenko/percolator), whose engine leaves the same to its wrapper, but none of its rules, which are for perpetual futures.

What a program has to do for the rules to mean anything is a statement in AnTT, not only advice: [the contract](docs/kernel.md#11-what-a-program-must-do). Every history of a program that keeps it has all of the kernel's properties. That is proved, and so is that the example here keeps it.

| Folder | What it is |
|---|---|
| [`kernel/`](kernel) | The rules in [Rattle](https://github.com/anthropics/rattle), their model and proofs. It builds and proves by itself |
| [`rust/`](rust) | The same rules as a plain Rust crate without dependencies, made from the same source. No proof covers that step, but tests do |
| [`programs/minimal`](programs/minimal) | An example for Solana: a lending circle in one account, whose owner sets prices and may change settings |
| [`solana/`](solana) | What programs for Solana share: reading accounts, calls, and the proved compiler that makes their bytes. Nobody needs it on another chain |
| [`tests/`](tests), [`tools/`](tools) | A reference ledger, attacks, a local validator, broken copies |

## Where to start

- **To build a lending program:** [docs/building.md](docs/building.md)
- **The rules, with every formula:** [docs/kernel.md](docs/kernel.md)
- **The example:** [the lending circle](programs/minimal/README.md)
- **What is guaranteed, and what checks it:** [docs/invariants.md](docs/invariants.md)
- **Why it is as it is:** [docs/decisions.md](docs/decisions.md)
- **What is done and what is open:** [docs/integration-status.md](docs/integration-status.md)

## What it isn't

It isn't a lending market that you can open today. It has no price feeds, no website, no client and no deployment. It has no debts with a fixed term or rate, no loans without collateral, and doesn't lend collateral out ([more](docs/building.md#what-you-can-choose-without-asking-the-kernel)).

The example has one kind of collateral and one of debt. That a program with many of each can keep the contract is proved in the abstract ([`Example.antt`](kernel/model/src/Example.antt)), and the Rust crate is tested with all 8 and 4. No program here runs so on Solana.

## Run every check

On x86-64 Linux with 16 GB of memory, git, curl, gcc, bzip2, rustup, and Python 3 with pip and the package `cryptography`:

```bash
tools/setup.sh antt rattle bazel solana
```

```bash
./check.sh
```

The first builds Rattle's compiler from its sources, by its own bootstrap, which proves itself on the way. That took about 10 hours here on 4 cores and 16 GB, once. Rattle's own instructions ask for 12 cores and 32 GB. The second proves and tests everything, down to a local validator, in about two hours. Together they need about 35 GB of disk, and GitHub, crates.io and PyPI. [The status page](docs/integration-status.md) has the last full run. **To only use the Rust crate you need none of this:** `cargo test --manifest-path rust/Cargo.toml` takes a minute. `tests/quick.sh` runs every check that needs only Python and Rust, and GitHub runs it on each push. It covers no proofs.

## License

[Apache 2.0](LICENSE), with the credits in [NOTICE](NOTICE). It comes without any warranty.
