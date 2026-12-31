# Invariants, and what checks each

1 to 10, 12, 14 and 16 hold in every history of any program that keeps [the contract](kernel.md#11-what-a-program-must-do), whoever does what. So does 19, within a window in which the pool's settings don't change. All but 10 say the same whatever prices do. 15 is about the circuit breaker, for programs that use it, and 17 about the kernel's code. 11 and 13 are free for rules of a program. 18 is free too. The numbers are those of [section 12](kernel.md#12-what-to-prove) of the rules, where each is stated in full.

**How to read the columns.** A *theorem* is proved in AnTT for all sizes and all orders of steps, and pinned in the package's `pins.sha256`. The *reference* is a second implementation in Python, written from the text of the rules by another run of the same AI, which hadn't seen the code. It checks the same property after each of its random steps, and the programs have to agree with it on every step. `tests/model.sh` runs the first two, and *broken copies* say how both are tested themselves.

## The kernel

| # | What always holds | Theorem, in `kernel/model/src` | Reference |
|---|---|---|---|
| 1 | The books add up: what a pool or listing counts is the sum of what people have, and the program holds the tokens for it | `Reach.reachable_inv`, `Bounds.live_inv`, `Contract.faithful_keeps` | `check` |
| 2 | Whoever borrows or takes collateral out is healthy afterwards, or owes nothing. Who is healthy can't be liquidated | `Health.borrow_healthy`, `withdraw_healthy`, `healthy_not_liquidatable` | `check_health` |
| 3 | No operation lowers what a lender's share is worth, but for a flag or a write-off | `Fair.step_fair`, and for a flag or a liquidation `mark_moved`, `liquidate_fair`, `liquidate_exit` | `check_step` |
| 4 | A loss is booked once, exactly, and to the pools that lent. A portfolio with debts holds collateral | `Fair.settle_books`, `Others.settle_lost`, and `step_lost` for all but liquidations, `Reach.reachable_inv` | `check_liquidation` |
| 5 | An operation touches only what it is about. Nobody supplies to a closed pool, or borrows from it | `Isolation.other_portfolios`, `Others.other_pools`, `Isolation.supply_open`, `borrow_open` | `check_step` |
| 6 | A liquidation leaves the borrower no less healthy, up to an atom. It does cost them the bonus. One is possible when it is due, if a debt and a collateral have fresh prices and the payment buys at least an atom | `Liquidation.liquidation_helps`, `can_liquidate`, `Ending.flag_can_end` | `check_liquidation`, `check_flag_can_end` |
| 7 | Settings change only by `reset`, are always valid, and a change does nothing else but charge the interest until then | `Isolation.step_settings`, `Bounds.live_valid`, `Resets.reset_inv`, `reset_fair`, `reset_apart` | `check_step`, runs with `--resets` |
| 8 | No number overflows, and no operation is refused for lack of room, if every balance is below 2^64 atoms and the time below 2^56 | `Bounds.live_sized` and those after it, `Fitting.live_fits`, and the contracts of `kernel/src` | The crate's tests |
| 9 | Nobody is locked in: debts can be paid, free collateral withdrawn, and shares redeemed as far as there is cash | `Exits.can_repay`, `can_withdraw`, `can_redeem`, `lent_can_leave` | `check_payable` |
| 10 | What a pool can lose to assets whose prices lie has a bound, beyond what the true prices of the others, time, interest and new settings bring ([section 10](kernel.md#10-a-bad-asset)). That part has none | `Bounded.loss_bounded`, `Drift.bad_prices_alone` | `check_bad` |
| 12 | The reserve is never more than there is, only a write-off lowers it, and it pays before lenders do | `Reserve.reserve_backed`, `covered_loss`, `settle_reserve`, `liquidate_reserve`, and `step_reserve` for the rest | `check`, `check_step` |
| 14 | A liquidation takes no more than brings the borrower back to health, up to rounding, unless the portfolio is insolvent, the debt is small, or one of the other cases of [section 8](kernel.md#8-operations) holds. For a flag alone it takes no bonus. **What lenders are short of** with the least bonuses counted doesn't grow by a liquidation, up to the price of an atom and one quote unit. **Only the last two sentences, about the bonus and about what lenders are short of, are theorems about liquidations.** That `enough` heals is proved of the formula, and that a liquidation keeps to it is in the definition of one | `Liquidation.no_bonus`, `enough_exact`, `Bonus.liquidation_no_dearer`, `least_bonus` | `check_enough` |
| 15 | With the circuit breaker, a price counts only after it has held for `steady` seconds since its last jump | `Breaker.settled_since`, `published_near` | `check_publications` |
| 16 | A program that keeps the contract makes only steps of these rules, and the contract asks no more than that. One with any number of listings, pools and portfolios can keep it | `Contract.call_steps`, `step_calls`, `Example.many_faithful` | |
| 19 | From a pool's first use in a window to its end, without new settings between, its cash never falls more than `outflow` below what it was then, whoever does what. If there was no limit from the start, nothing is refused for it | `Outflow.outflow_limited`, `outflow_within`, `limitless_step`, `Resets.reset_within` | `Windows` |
| 17 | The code does exactly what the rules say, refusals included | The contracts of `kernel/src/ledger.rt`, proved by `tools/bazel.sh build //kernel` | [`rust/tests/ledger.rs`](../rust/tests/ledger.rs), on the same source |

## The lending circle

| # | What always holds | Theorem, in `programs/minimal/model/src` | Tests |
|---|---|---|---|
| L1 | It keeps the contract, so all that holds of any such program holds of every circle, also after new settings | `Faithful.circle_faithful`, `circle_kept` | `programs/minimal/tests/test_circle.py` |
| L2 | Its vaults hold what the book counts, no other circle uses them, and only the program can take from them | `Signing.circle_stands`, `circles_apart`, `fair` | The same |
| L3 | Only the owner sets prices and settings and gives seats, and only a member uses their seat. Others can liquidate it, or set and take off a flag, when the kernel allows it | No theorem of its own: the definition `Turns.Turn` asks for these signatures, and the contract of `run` says that each accepted instruction is one | The same, by wrong transactions |

## The files that Solana runs

| # | What holds | Where | Tests |
|---|---|---|---|
| S1 | Whenever one of the proved programs ends well on Solana (of other runs it says nothing), it made the calls that its contract says, to the last byte. For all but `stamp` it is also proved what a chain with the program comes through | `claim/Wanted.antt` of each, and `IsRight` in `claim/Chain.antt`, checked by `solana/prove.sh` | LiteSVM and local validators, on the very files whose hashes are in its `solana/program.sha256` |
| S2 | The compiler that made them keeps every program's claim | `solana/proof/own/Theorem.antt` | `solana/machine/test/compare.py` tests the model of the machine that the proof rests on |

## Who checks the checks

A check that passes on everything is worth nothing. So `check.sh` breaks copies on purpose, one fault at a time, and each has to be refused:

| Broken | By | Refused by |
|---|---|---|
| The models: rules, contract, settings, and what each program adds | `tools/mutations.py` | The proofs |
| The kernel's Rust crate | `tests/crate_mutations.py` | Its own tests |
| The code of the kernel and the programs | `tools/proof_mutations.py` | Rattle's prover, but for four copies of the circle that only refuse too much. The tests refuse those |
| The same code, built by Rust's compiler | `tests/rustc/mutations.py` | The tests, but for those that a program lists as `SAME`, since they make no difference while the token program does what it should. |
| The compiler for Solana | `solana/proof/broken.py` | Its proof |
| The finished proofs of the files | `solana/joined/broken.py` | The judge |
| The layers: a kernel that knows of a program | `tools/layers.py` | The same script |
