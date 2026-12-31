# Assumptions

Experimental, and not for real funds. This is what has to be true for the claims of [invariants.md](invariants.md) to mean anything for somebody's money. Nothing in this repository proves these.

## 1. The tools

| Assumption | What stands against a mistake |
|---|---|
| AnTT's kernels are sound, with their built-in arithmetic. AnTT and Rattle are a research preview that nobody has audited | Two kernels check every proof: those of the models, of the compiler, and of the files for Solana. No listed theorem rests on an axiom |
| Rattle's prover asks for all that a contract needs, and its meaning of the source is right. This matters for the kernel and the programs as libraries. The files for Solana don't rest on it: their claim is proved again about the machine | Broken copies, which the prover has to refuse |
| The statements say what they seem to say. No tool can check that | Reviews by other runs of the same AI, which hadn't seen the reasoning, broken copies of the models, and a reference that was written from the text alone |
| The rules are good economics | Random tests and attacks on the reference ledger, and nothing else. A person who does risk for a living should look |

**The Rust crate** trusts more: that `tools/to_rust.py` only leaves out what the proofs use, that Rust means the same by the code as Rattle does, and Rust's compiler. `rust/tests/ledger.rs` compares it with the reference, and `tests/crate_mutations.py` breaks it on purpose.

## 2. The program around the kernel

The kernel's properties hold for a program that keeps [the contract](kernel.md#11-what-a-program-must-do). For the lending circle that is proved. For any other program it is an assumption, until somebody proves it. And even then the kernel trusts the program in three things, which are about people:

- it asks the right one before it acts,
- it pays the right one,
- its prices are true. False ones can take from lenders [up to a bound](kernel.md#10-a-bad-asset), and from borrowers all that they have.

Besides, somebody has to liquidate in time, or lenders bear what the collateral no longer covers.

## 3. Solana, for the proved files

Each proof of a file starts at its bytes. What is left is about Solana, and stands in the `claim/Chain.antt` of each program (`Given`, `Behaves`, `Left`) and in [`solana/machine`](../solana/machine/src). `stamp`, the smallest program, has only the claim about its calls and no such history:

| Assumption | What stands against a mistake |
|---|---|
| The model of Solana's machine: what each instruction does, what a call of Solana may change, and how a file is loaded | `solana/machine/test/compare.py` runs random programs through the model and through the interpreter of Solana's own VM, step by step. They use every kind of instruction that the compiler makes, and the calls that copy, fill and abort. They reach memory only through the stack and `r9`, and the logs don't show `r10`, which holds the place of a function's frame. That was only compared by reading the VM's source. The clock, a derived address and calls of the token program are only tried in LiteSVM and on a validator, with the circle. The last restart, and calls of any other program, are tried by nothing here |
| How Solana lays out the accounts and the instruction for a program, and which changes it keeps after the program ends with 0. After any other end it keeps none | Local validators |
| Solana lets only a program write its own accounts, and an account with lamports stays | The same |
| The clock never goes back, and is close to the true time. After a halt it is behind for about as long as the halt was, and old prices look fresh. A program can refuse new loans for a while after a restart. The circle doesn't | Nothing here |
| The token program moves the exact amount, only with the authority's signature, and changes no other account. Nobody but its authority can take from a vault | The programs compare both balances after each transfer. LiteSVM and validators, with both versions of the token program |
| No two vaults share a derived address, and nobody has a key for one | SHA-256 |
| **The program isn't replaced.** Whoever may upgrade it can change everything | Nothing |

The histories that these speak of aren't empty: [`Example.antt`](../kernel/model/src/Example.antt) of the kernel's model has one with two kinds of collateral, two debts and a liquidation. For the circle, `programs/minimal/tests/test_circle.py` runs such histories, and no theorem names one.

The proofs say nothing of why a run failed, nor that one succeeds. The statements about the files and the machine (`claim`, `specs`, `solana/machine`) aren't in the list of pinned theorems. The judge compares each with its source, and nothing but a reader would notice if that source were made weaker. A good instruction can still fail for lack of compute units, of lamports, or because a token account is frozen.

## 4. The lending circle

**Its members trust its owner completely:** for every price, and because new settings hold at once. With a false price the owner can take all the cash that is lent, and everybody's collateral. The proof only says that the books stay right. Whoever creates the circle also chooses both tokens, and if somebody may freeze them, a frozen vault pays nobody.

**No proof says that the circle accepts what is fine.** The circle's contracts only say that what it accepts is right, so a copy of it that refuses too much, say one in which nobody can take off a flag, passes the prover. `programs/minimal/tests/test_circle.py` compares each refusal with the reference, and notices such copies.

## 5. Before anybody uses this with real money

All of this is open, and for whoever ships a program: who may upgrade it and when that right is given up, true prices, a public test network, legal advice, low limits at first with a bounty for bugs, and somebody outside who reads the kernel, the program and the proofs.
