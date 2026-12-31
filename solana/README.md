# Solana's side

What programs for Solana share, and how their files are made and proved. The kernel uses nothing of this.

| Folder | What it is |
|---|---|
| `accounts` | Addresses, numbers in bytes, token accounts, and what a transfer has to leave. Its `model` says what a chain is, and what one instruction may do to it |
| `onchain` | Reading the accounts and the instruction, writing, and the calls that a program may make: the clock, the last restart, making or finding an address, and another program. Its `claim` ties that to the machine's memory |
| `heapless` | An allocator that has no memory to give |
| `machine` | The model of Solana's machine, its system calls and of how it loads a file. **It is trusted.** `machine/test/compare.py`, which `check.sh` here runs, compares it with Solana's own VM |
| `backend` | The compiler from Rattle's MIR to SBPF v3, written in AnTT. It starts from Rattle's own bootstrap backend and replaces its lowest layers |
| `proof` | The proof of the compiler and its linker: `program_keeps_claim` in [`proof/own/Theorem.antt`](proof/own/Theorem.antt). `tree.py` puts it together from Rattle's proof, `edits` and `own` |
| `joined` | What `prove.sh` adds to a program's own files, its second half `judge.sh`, and `broken.py`, which breaks a finished proof in many ways to see that each is refused |
| `stamp` | The smallest program that is proved to its bytes. It writes the time into an account |
| `trial`, `mir-ids` | For trying the compiler without a proof |

## Prove a program

```bash
solana/prove.sh minimal /tmp/minimal
```

It compiles `programs/minimal/solana`, and has AnTT's kernel check, without axioms, that the bytes in `/tmp/minimal/minimal.so` meet the claim in `programs/minimal/solana/claim`. That takes about 7 minutes and 5 GB, and with `KERNEL=both`, as `check.sh` does it, about 15 more. The names are `stamp` and those in `programs/list`. Each program's `solana/program.sha256` has the hash of the file that passed.

What is claimed of a program is in its `claim/Chain.antt` (`IsRight`): what each run that ends well did, and what a chain with the program on it comes through. The same file has what this assumes of Solana, and [assumptions.md](../docs/assumptions.md#3-solana-for-the-proved-files) says it in words.

**To add a program**, copy the folder `solana` of `programs/minimal`. Its target has to be called like the program with `_solana` after it:

| File | What it has |
|---|---|
| `src/main.rt` | Reads the accounts, asks your proved `run`, transfers, writes |
| `specs`, `proofs` | What `main` does, in terms of your model |
| `claim/Wanted.antt`, `Careful.antt` | The claim of the whole program, and that each of its calls stays outside of its own memory |
| `claim/Stepping.antt`, `Happening.antt`, `Happens.antt` | That what the machine did is a step of your model |
| `claim/Chain.antt`, `Histories.antt` | What a chain with it comes through |
| `claim/uses`, `crates`, `same`, `beside` | What `prove.sh` puts beside the claim |

## Run one

- The files are SBPF v3, the only version that Solana's networks take for new programs. `deploy.sh` deploys them to a local validator with Solana's own tool, reads them back and compares them.
- They cost about ten times the compute units of a program by Rust's compiler, since the compiler keeps every variable in memory. A liquidation in the circle takes about 325,000 of the 1.4 million that a transaction may ask for. With all 8 kinds of collateral and 4 debts in one portfolio, expect about 660,000.
- A program that calls another may have that one's address in its bytes. Then another address is another file to prove. The circle calls only the token program, so nothing here runs the other calls of `onchain`, or the last restart, on a validator.
