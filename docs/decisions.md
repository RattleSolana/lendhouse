# Decisions

Why the kernel is as it is, where there was a choice. The rules themselves are in [kernel.md](kernel.md).

## What it is

1. **It is neutral.** Whoever opens a market chooses its assets, limits, rates and prices. The kernel has only the bounds that its proofs need.
2. **It is a library that knows of no chain.** What every program for Solana needs, addresses, bytes and token accounts, is a package beside it, `solana/accounts`.
3. **The contract is a relation between books, not a set of instructions.** `Faithful` asks any program that a market begins empty with valid settings, that each transaction is made of calls of the kernel, that the book's time is the time there is, and that it holds the tokens that the book counts, each kind apart. A trait that a program implements was the other way, and would have forced a shape on its accounts. The claim names which book the program's states show, for else any program could meet it.
4. **Whether tokens can be frozen isn't the kernel's business.** A program may take mints with a freeze authority, and then a frozen vault stops liquidations of that collateral.

## What it can do

5. **Settings may change in a running market**, by `reset`. The new settings have to be valid, a cap can't be below what is there, and the pool is charged at the old rate until then. A healthy loan can become liquidatable by it, and it can cost lenders. No kernel can prevent that, so who may do it, and with what notice, is for the program.
6. **A program's own interest rate is a flat curve that it resets.** A rate as an argument of `accrue` was the other way. A caller that forgets to accrue before the rate changes would then charge the new one for the past, and nothing could notice.
7. **Higher limits for some borrowers are a second listing for the same token.** Weights for each portfolio would have made every statement about health depend on who made it.
8. **A price may be fresh for up to 7 days, and expire after 30**, so that bonds can be used. With a long `max_age`, somebody who knows that the price has fallen can borrow against the old one, and lenders bear that.
9. **8 collaterals and 4 debts.** The numbers are in the types of the proofs. More wouldn't fit into a transaction of Solana, by our reckoning. Somebody who needs more can open several portfolios.
10. **Lending collateral out, fixed terms, and tokens that change what a transfer moves stay out.** The first makes a lender of every borrower. The second needs a debt whose index is known in advance. The third breaks the program's part of the contract.
11. **A pool's shares aren't collateral.** Three versions of it were tried, and each could be abused with true prices. An order of the pools, in which shares back only debts of earlier ones, hasn't been tried. It should be proved before anybody offers it.

## Losses and liquidations

12. **Lenders pay a least bonus and no more.** On an insolvent portfolio the bonus is what the collateral is worth beyond the debts, and at least `least_bonus`. With none at all, nobody would liquidate the loans that need it most.
13. **Collateral is sold at its whole price, and a loss is counted by the whole price of the debt**, up to four times its limit. `max_price` only limits what something gives credit for. Without the four, a debt of one atom with a lying price could flag any loan.
14. **Anyone may set a flag, but only where collateral counts by the same measure as the debts** (`short`). Otherwise a sound loan could be flagged when price feeds stop, or when both its assets rise above their limits.
15. **The limit on what leaves a pool is in the kernel**, since only the kernel sees every way out. It counts net, in fixed windows. A moving average would need a division in every step. The price is that twice the limit can leave around the end of a window. Repayments, liquidations and collateral never wait.
16. **The kernel refuses a malformed quote itself**, though a program should too.

## The crate, the example and the checks

17. **The Rust crate is made by `tools/to_rust.py`, which only deletes what Rust doesn't know**, but for `Debug`, `PartialEq` and `Eq`. It isn't published anywhere.
18. **The example trusts its owner.** It is as small as a program can be, and only fit for people who trust one another.
19. **Four broken copies of the example pass the prover, and are listed as such.** They only refuse what is fine, of which its contracts say nothing. Its tests refuse them.
20. **The proved file costs about ten times the compute units** of one by Rust's compiler, since the compiler keeps every variable in memory. That is accepted for now.
21. **Two of the reference ledger's own checks allow more than they did.** They were stricter than the rules, and failed in rare long runs on steps that were right. `check_enough` left out that what sold collateral counts for is rounded up to 10^-8, and `exact_sums` that a debt's price counts for at most four times its limit. The rules, the code and the theorems didn't change.
