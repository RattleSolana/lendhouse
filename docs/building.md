# Build your own lending program

This is for whoever writes a program around [the kernel](kernel.md), on Solana or elsewhere. Experimental, and not for real funds.

The kernel answers one question at a time: given these numbers, what are they after this operation? You keep the numbers, decide who may ask, find out the prices and move the tokens.

## Take the kernel

| You write in | Use | What you get |
|---|---|---|
| Rust | [`rust/`](../rust), by its git tag. It has no dependencies, no `unsafe`, and allocates nothing | The same rules. No proof covers the step from Rattle to Rust, but tests do |
| Rattle | [`kernel/`](../kernel) as a crate, with its specs | The rules with their contracts, so that you can prove your own program. [`programs/minimal`](../programs/minimal) is the shortest example |

In Rust, build with `overflow-checks = true`.

## A borrow, from start to end

This is a sketch, in which `Book` is whatever you store the numbers in.

```rust
use kernel::ledger::*;

fn borrow(book: &mut Book, who: usize, atoms: u64, now: u64) -> Result<(), u64> {
    // 1. All of the portfolio, each entry with its own listing or pool, its quote, and the interest until now
    let mut standing = Standing { portfolio: book.portfolio(who), collateral: [NO_COLLATERAL; HELD], loans: [NO_LOAN; DEBTS] };
    for (place, entry) in standing.portfolio.held.iter().enumerate().filter(|(_, e)| e.amount > 0) {
        let listing = book.listing(entry.asset);
        let price = listing.limits.price(book.quote_of_listing(entry.asset), now);
        standing.collateral[place] = Collateral { weights: listing.weights, price };
    }
    let pool = book.pool(0).accrue(now)?;
    standing.loans[0] = Loan { pool, price: pool.limits.price(book.quote_of_pool(0), now) };
    // 2. The kernel decides. After an error, nothing may be stored.
    standing.borrow(0, 0, atoms)?;
    // 3. Everything that it gave is stored: the portfolio, and every pool that it owes
    book.set_portfolio(who, standing.portfolio);
    book.set_pool(0, standing.loans[0].pool);
    // 4. You pay `atoms` out, and check that they went.
    Ok(())
}
```

This portfolio can only owe pool 0. One that may owe several has to pass, accrue and store them all. [`rust/tests/ledger.rs`](../rust/tests/ledger.rs) is a whole market of that kind in 300 lines.

## Calling the kernel

- **Names.** The package is `lendhouse-kernel`, and in Rust it is `kernel`: `use kernel::ledger::*`.
- **Places.** A portfolio has 8 places for collateral and 4 for debts, and you say which one a call is about. Use the place that has the asset already, or else a free one, where `amount` is 0. An asset may be in one place only. The kernel refuses anything else (`ENTRY_TAKEN`, `ELSEWHERE`, `NO_SUCH_ENTRY`).
- **A first loan.** Put the pool into `loans[place]` before `borrow`, as in the sketch. It isn't among the debts yet.
- **Interest.** `supply`, `redeem` and `repay` count with the pool that you give them, and so do the values below. So call `accrue` before.
- **What comes back.**

| Call | Gives | And changes |
|---|---|---|
| `pool.supply(atoms, least_shares)` | the pool, and the lender's new shares | |
| `pool.redeem(owned, shares, least_atoms)` | the pool, and the atoms to pay. You take the shares off what they own | |
| `portfolio.deposit(listing, place, asset, atoms)` | the listing | the portfolio |
| `portfolio.repay(pool, place, most)` | the pool, and the atoms that it costs | the portfolio |
| `standing.withdraw(listing, place, atoms)` | the listing | the standing |
| `standing.borrow(place, asset, atoms)` | | the standing |
| `standing.liquidate(listing, debt's place, collateral's place, most, least)` | a `Trade`: the `cost`, the collateral `seized`, and the listing | the standing |
| `standing.flag()`, `standing.unflag()` | | the standing |

- **For a screen or a liquidator.** `pool.owed(shares)` is a debt in atoms. `pool.entry_value()` and `pool.exit_value()` over `pool.shares`, if there are any, are what a share costs and what it brings. `standing.liquidatable()`, `insolvent()`, `short()` and `covered()` say how a portfolio stands. It may be liquidated if `liquidatable() || portfolio.flag && !covered()`. To see what an operation would do, call it on a copy.
- **Nobody's shares.** A pool's first supply has to be above 1,000 atoms, and 1,000 of its shares belong to nobody for good. So `pool.shares` is 1,000 more than all stakes together.
- **What to offer in a liquidation.** `most` is what the liquidator pays at most, and `least` the collateral they want **for all of `most`**. If the portfolio is insolvent, a payment above what the collateral is worth is taken in full. So never pass a huge `most` with a `least` of 0: that pays somebody else's bad debt. A payment that is rounded down leaves crumbs of collateral, and the debt is only written off once all collateral is gone. So round up, or offer a little more.
- **Errors** are numbers from 100 to 131, with names in [`kernel::codes`](../rust/src/codes.rs). Two more are 21, for settings out of bounds, and 22, for a stored number that can't be, or a time before the pool's last. Take others for your own.

**A flag** marks a portfolio that can't pay all of its debt. While it is there, its debts count for nothing in what lenders get when they leave, so nobody can run before a loss at the others' cost. Anyone may set one when `short()`, and take it off when `covered()`. A program needs both: without `unflag`, someone who has recovered stays locked in, and may keep their pool closed.

## Your duties

The first eight are [the contract](kernel.md#11-what-a-program-must-do). If you keep them, 1 to 10, 12, 14 and 16 of the [invariants](invariants.md) hold in your program, and 15 if you use the circuit breaker. And 19 holds for pools with an `outflow`. If you skip one, nothing is promised.

1. **Begin well.** `listing.valid()` and `pool.valid()` have to be true before anything else happens. A new listing has a `total` of 0. A new pool has `index = ONE`, `last_time = now`, `room = outflow`, your terms and limits, and 0 for every count and the reserve. `valid` looks at the settings, and not at whether the counts are 0.
2. **Keep one book.** One value for each listing, pool, portfolio and stake. Two copies of a pool in one instruction are a classic hole: on Solana, refuse the same account twice, or read it once.
3. **Pass all of a portfolio.** Every collateral and every debt, each with its own asset. If a caller may leave out a debt, they can borrow against nothing.
4. **Charge interest first.** Call `pool.accrue(now)` on every pool that you pass.
5. **Stop after an error.** Store nothing, and throw away the `Portfolio` or `Standing` that you called on: it may be half changed. So call on a copy, and never on what you keep.
6. **Store all of it.** `borrow`, `withdraw`, `liquidate`, `flag` and `unflag` can change every pool that the portfolio owed before the call, and the one that it borrows from. Take the list from before a liquidation: afterwards the entries that were cleared say nothing, and their pools have still changed. `deposit`, `withdraw` and `liquidate` also give back a listing, `repay` a portfolio and a pool, and `supply` and `redeem` a pool and the change of a stake's shares, which you book.
7. **Time never goes back.** Pass the time there is, the same to all of a call. And settings change only by `reset`.
8. **Hold the tokens.** What the kernel counts has to come in and go out, to the atom. Give each listing and each pool a vault of its own: two that share one count the same tokens twice, also when both are for one token, and also when they are in different markets of your program, which the contract can't see. So refuse tokens that take a fee on transfers, and compare balances before and after. Nobody else may be able to take from your vaults: no delegate, no close authority.

The kernel can't check these, since it knows of no people. Nor does the contract speak of them, so a program can keep it and still rob its users:

9. **Ask who asks.** Only the owner withdraws, borrows or redeems. Anyone may repay, liquidate, and set or take off a flag. If you allow only some to liquidate, somebody has to be awake.
10. **Pay the right one, and book for whoever paid.**
11. **Tell true prices.** A quote is `0 < low ≤ high < PRICE_BOUND`, and not from the future. The kernel counts anything else as no price, and so it does `None`. Refuse such a quote, and keep the last one: a loss is still counted by that when a feed ends. `settled` is `true` unless you use the circuit breaker (`Track`). Nobody can prove that a price is true. [Section 10](kernel.md#10-a-bad-asset) bounds what a false one costs the other pools.

## The units

| What | Unit | Example |
|---|---|---|
| Amounts | Atoms, the smallest units of a token | 1 USDC is 1,000,000 |
| Prices | Your quote unit for **one atom**, times 2^24 (`PRICE_ONE`) | With 10^-9 dollars as the unit, a USDC atom is 1,000 units, so the price is 16,777,216,000 |
| Weights, `bonus`, `kink`, `cut` | 1/10,000 | 8,000 is 80% |
| **Rates** | **10^-12 for each second** | 10% a year is 3,170. The most is 100,000, about 315% |
| Time | Seconds | |
| `debt_cap`, `loss_limit`, `min_debt`, `cap` | Atoms | |

Rates are the unit to get wrong. For a yearly rate `r` in percent, it is `r · 10^10 / 31,536,000`, so 5% a year is `50,000,000,000 / 31,536,000 = 1,585`. Choose the quote unit so small that every price stays far above 1.

## What you can choose without asking the kernel

| You want | Do this |
|---|---|
| **Your own interest rates** | Decide on the rate by any rule, and set it as a flat curve: `base` is the rate, both slopes are 0, and `kink` anything from 1 to 9,999. Call `pool.reset(now, terms, limits)` whenever it changes. The old rate counts until then |
| **Higher limits for some borrowers** | Open a second listing for the same token, with other weights and its own cap, and decide who may use it. A borrower moves collateral over to change limits |
| **Prices once a day, as for bonds** | `max_age` up to 7 days, and `expiry` up to 30. Someone who knows that the price has fallen can borrow against the old one until `max_age` is over, and lenders pay for it |
| **Settings that change** | `reset` on a listing or a pool. **Tell people first.** A tighter limit can make a healthy loan liquidatable at once. A lower `max_price`, a higher `bonus` or a shorter `expiry` can also put a flag on a sound loan, and lenders who leave then get less ([section 8](kernel.md#8-operations)). No kernel could prevent either. Make a change wait for days in your program, or allow none |
| **Fees** | Take them on top, in your program. The kernel has a `cut` of the interest, but it goes to a reserve for losses that nobody can take out |
| **A limit on how fast money can leave** | `outflow` atoms in each `window` of seconds, for each pool. It holds back a theft, and in a rush also people who want out. 2^64 − 1 is no limit |
| **Only known people** | Check it in your program |
| **More data for each account** | Store it beside the kernel's numbers. The kernel never sees your bytes |

`rust/tests/own_rules.rs` has a test of each of the first four, and one that a lower `max_price` costs no lender.

**An example.** Collateral at $1 with `initial` 80%, `maintenance` 85% and `bonus` 5%, and a debt in dollars with a weight of 100%:

| | Collateral counts for a loan | For a liquidation | Debt | |
|---|---|---|---|---|
| Someone deposits 100 and borrows 70 | 80 | 85 | 70 | Healthy, since 70 < 80 |
| The price falls to $0.85 | 68 | 72.25 | 70 | No new loan and no withdrawal, but no liquidation either |
| It falls to $0.80 | 64 | 68 | 70 | Liquidatable. A liquidator pays at most 37.5, which is `(70 − 64) / (1 − 0.8 · 1.05)`, and gets 49.2 of the collateral, worth 39.375 |
| Afterwards | 32.5 | 34.5 | 32.5 | Healthy again, but for the rounding |

**What you can't build on it:** debts with a fixed term or rate, collateral that is lent out, more than 8 collaterals or 4 debts for one portfolio, loans without collateral, tokens that change what a transfer moves.

**Don't take the shares of a pool as collateral,** nor tokens that stand for them, such as a vault's. It looks like an easy way to let collateral earn interest, and the kernel wouldn't notice. But a flag, or people who leave, can move the worth of a share at once, and three versions that we tried could each be abused with true prices.

## Settings to start from

None of these is advice for a real market. **Keep `maintenance · (1 + bonus)` well below 1**, the more so the faster the collateral can fall. Between there and 1, a loan can be liquidated with its bonus paid by the borrower. Past it, the liquidator gets what the collateral is worth above the debt, and at least `least_bonus`, which the lenders pay if nothing is left. `valid` allows exactly 1, where each fall below the limit can cost lenders `least_bonus`, and a borrower who hedges can take that on purpose. So keep **`least_bonus`** small, but above what a liquidation costs, for else a loan that is under water waits for somebody who does it at a loss. Zero is only right if you liquidate yourself. **Set `outflow`** to what a pool lets go in a busy day, not in a normal one, and `window` to how long you need to notice and to stop a theft. **Set `max_price` to many times the price**, for debts above all: a debt whose price is above it is paid back for too little, so nobody liquidates it, and lenders can only see it flagged. `initial` well below `maintenance`, so that a new loan has room to breathe. `loss_limit` as what lenders would stake on the worst asset. `min_debt` large enough that a liquidation pays for its cost, and much more than an atom of any collateral is worth. A `cap` that the market for the collateral could absorb in a crash. The first supply together with the pool, since a pool with next to nothing in it can be spoiled for a few atoms. Replay past prices of your assets to see what the circuit breaker's settings would have cost.

## Prove it

In Rattle you can prove that your program keeps the contract. Four things are to be written, and `programs/minimal` has the smallest set:

| What | In `programs/minimal` |
|---|---|
| What an instruction does, as calls of the kernel | `model/src/Turns.antt` |
| What your accounts mean, and that a history of the chain keeps it | `model/src/Book.antt`, `Accounts.antt`, `Stands.antt` |
| `Faithful`, the contract, for your program | `model/src/Faithful.antt` |
| Contracts for your code, which the prover checks | `src`, `proofs` |

In this order:

0. Get the tools: `tools/setup.sh antt rattle bazel solana`, which takes hours once.
1. Copy `programs/minimal` to `programs/yours`, and change the name everywhere: `grep -rn minimal programs/yours` finds it in the `BUILD.bazel` files, both `antt-project` files, `theorems.txt`, `solana/claim`, `rustc/crates`, `test.sh`, the tests, the faults and the sources. `rustc/minimal.rs` becomes `rustc/yours.rs`, and the target in `solana/BUILD.bazel` `yours_solana`.
2. Write the model. `cd programs/yours/model && ../../../.toolchain/antt/target/release/antt check src` checks it in seconds to minutes. `tools/imports.py FILE...` writes the imports of its files.
3. Write the code and its contracts. `tools/bazel.sh build //programs/yours` proves them.
4. List your theorems in `model/theorems.txt`, and add a line to `programs/list`: the program, and the programs of that folder that it uses. Every check goes by that list. Then replace the copied `pins.sha256`: check every model into a new cache, `kernel/model`, `solana/accounts/model` and each of `programs`, with `ANTT_CACHE_DIR=/tmp/cache` set, and `python3 tools/theorems.py pin /tmp/cache` writes the statements' hashes. It writes those of all packages, so see that only yours changed.
5. Do the same for `solana/`, and run `solana/prove.sh yours /tmp/yours`.

The checks find the rest in the program's own folder. All of it is needed but `faults/model.py` and `ledger.sh`:

| File | What it is |
|---|---|
| `test.sh`, `tests` | Its tests, for any build of it. `tests/run.sh` has what they share, and `tests/chain.py` talks to LiteSVM and to a validator |
| `faults` | Broken copies: `code.py` of the source, `model.py` of the model, `file.py` of the proved file |
| `rustc` | Its wrapper for Rust's compiler, `crates`, what that is made of, and the hash of what comes out |
| `solana/program.sha256` | The hash of the proved file |
| `ledger.sh` | Tests of its reference ledger by itself |

If you keep programs in a copy of this repository, `check.sh` also calls `tests/more.sh`, and `tools/setup.sh` reads `tools/setup-more.sh`, if you add them. So your own checks need no change of these files.

From there, `solana/prove.sh` compiles the program for Solana and proves its bytes. [`solana/README.md`](../solana/README.md) says how.

Then break it: write copies that skip one duty each, and see that the prover and your tests refuse every one, as `tools/proof_mutations.py` and `tests/rustc/mutations.py` do.
