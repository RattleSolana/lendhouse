# The kernel's rules

Revision 12, 28 December 2026. Experimental, and not for real funds. The code is [`kernel/src`](../kernel/src), the model of these rules in AnTT is [`kernel/model`](../kernel/model), and [invariants.md](invariants.md) says what is proved of them.

The kernel is a library. It gets numbers from the program around it, and gives numbers back. It knows of no account, address, signature, token program or slot. What the program has to do for these rules to mean anything is in section 11, and [building.md](building.md) shows how. [`programs/minimal`](../programs/minimal) is such a program.

One account, a *portfolio*, holds many kinds of collateral and owes many assets. Its health is one sum over all of them.

## 1. Objects

| Object | What it is |
|---|---|
| Listing | One kind of collateral: weights, limits on its price, a cap, and how much there is |
| Pool | One asset to borrow: a rate curve, limits, and what it has, is owed and has lost |
| Portfolio | Up to 8 amounts of collateral and up to 4 debts |
| Stake | A lender's shares of one pool |
| Quote | What an asset is worth now, as the program says |

A *market* is any number of listings, pools, portfolios and stakes that a program keeps together. The kernel names a listing or a pool by its number in the market, of 16 bits. Within a market every listing backs every pool, so assets that shouldn't share risk belong in different markets.

Collateral is never lent. It earns nothing and takes no losses. A lender's stake doesn't count as collateral. Two listings may be of the same token, and then each has its own weights and cap.

## 2. Units

| Quantity | Unit | Bound |
|---|---|---|
| Amounts of a token, lenders' shares | Atoms, shares | Below 2^64 |
| Value | The market's quote unit, such as 10^-9 dollars | Below 2^96 for one asset |
| Price | Quote units for one atom, times `PRICE_ONE` = 2^24 | Above 0, below 2^56 |
| Weights | Basis points, `BPS` = 10,000 | |
| Debt index | `ONE` = 2^48 at creation; it only rises | At most `MAX_INDEX` = 2^55 |
| Debt shares | A share owes `index / ONE` atoms | A pool's total is at most 2^56 |
| Time | Seconds since 1970, as the program says | Below 2^56 |
| Rate | 10^-12 for each second | At most 10^5. On paper that is about 3.2 times a year, but interest compounds whenever someone accrues: a debt can reach the 128 times of `MAX_INDEX` in about 560 days |

A quote unit should be so small that every price is far above 1 after the multiplication: with 10^-9 dollars, a token with 6 decimals at 1 dollar has the price 16,777,216,000.

## 3. State

- **Listing**: `initial`, `maintenance`, `bonus`, `least_bonus`, `max_price`, `max_age`, `expiry`, `cap`, and `total`, the sum of what portfolios hold.
- **Pool**: `weight`, `max_price`, `max_age`, `expiry`, the curve (`base`, `kink`, `slope_1`, `slope_2`), `debt_cap`, `loss_limit`, `min_debt`, `cut`, `outflow` (the most atoms that may leave in a window), `window` (its length in seconds); and `cash`, `performing` and `flagged` (debt shares of portfolios without and with a flag), `lost` (atoms ever written off), `reserve` (atoms times `ONE` that pay losses first), `index`, `shares` (all lenders' shares), `last_time`, `room` (how many atoms may still leave in this window).
- **Portfolio**: a list of `(listing, amount)`, a list of `(pool, debt shares)`, and a `flag`. No number appears twice, and an entry of zero is free.
- **Stake**: `pool`, `shares`.

**Limits of the settings**, which `valid` checks: `0 < initial < maintenance ≤ 9,500`, `least_bonus ≤ bonus ≤ 2,000`, `maintenance · (BPS + bonus) ≤ BPS²`, `BPS ≤ weight ≤ 50,000`, `0 < max_price < 2^56`, `0 < max_age ≤ 604,800` (7 days), `max_age + 600 ≤ expiry ≤ 2,592,000` (ten minutes, 30 days), `0 < kink < BPS`, `base + slope_1 + slope_2 ≤ 10^5`, `debt_cap ≤ 2^56` in atoms, `loss_limit ≤ debt_cap`, `0 < min_debt ≤ debt_cap`, `cut ≤ 5,000`, and `outflow` and `window` above 0. Of the circuit breaker of section 6: `100 ≤ band ≤ 10,000` and `steady ≤ 600`.

These are what the proofs need, and not what is wise. They allow a bonus of 0, a `min_debt` of one atom and `initial` just below `maintenance`. What is wise depends on the asset, so it is up to each program.

## 4. Interest

Borrowers pay it. A part of it, `cut`, goes to the pool's reserve, and the rest to its lenders. Nobody else gets any. With `debt = performing + flagged`:

- `owed_total = ⌈debt · index / ONE⌉`, and `utilization = ⌊BPS · owed_total / (cash + owed_total)⌋`, or 0 for an empty pool.
- Up to `kink`, `rate = base + ⌊slope_1 · utilization / kink⌋`. Above it, `rate = base + slope_1 + ⌊slope_2 · (utilization − kink) / (BPS − kink)⌋`.
- `accrue(now)` sets `index := min(MAX_INDEX, index + ⌊index · rate · (now − last_time) / 10^12⌋)` and `last_time := now`.
- With `Δ` for the rise of `index`, `reserve := min(2^122, reserve + ⌊performing · Δ / BPS⌋ · cut)`. Each accrual loses less than `cut` parts in `ONE` of an atom by rounding, and no pool can reach 2^122. Flagged debts give nothing to it, since their interest may never be paid.

Every operation that reads a pool's debt accrues it first, so the rate was constant since `last_time`. If the program's clock were behind `last_time`, the operation would be refused until it has caught up. At `MAX_INDEX`, which is 128 times the start, interest stops for good. That is better than an overflow, which would block repayment.

A borrower of `a` atoms gets `⌈a · ONE / index⌉` debt shares, and owes `⌈s · index / ONE⌉` atoms for `s` shares.

**A payment** with a limit clears all shares if the limit is at least what is owed. Otherwise it clears `s = ⌊limit · ONE / index⌋` shares, and is refused if that is 0. It costs `⌈s · index / ONE⌉`, which is never above the limit, and not the limit itself.

## 5. Lenders

A pool has two values, in atoms times `ONE`, both exact:

- `entry = cash · ONE + (performing + flagged) · index − reserve`
- `exit = cash · ONE + performing · index − max(0, reserve − flagged · index)`, which is the smaller of `entry` and `cash · ONE + performing · index`

**The reserve** is a part of what the pool has and is owed that belongs to nobody. It is always at most `cash · ONE + (performing + flagged) · index`, so neither value is below 0. It covers flagged debts for those who leave, as far as it goes, and it pays a loss first when debts are written off. No operation takes it out. If all lenders leave, it stays, also against later losses. Its own part of the interest goes to the lenders, though, and not to it: whoever supplies first to a pool that only has a reserve earns that on all of it, however little they supply. A share is then worth many atoms, so small supplies lose more by rounding. With `cut = 0` there is none.

Lenders enter at the first and leave at the second. So a newcomer can't buy a flagged debt cheaply and gain when it is repaid, and nobody can leave ahead of a loss that is already flagged, unless a lying price takes the flag away first.

- **Supply** `a`: mints `⌊a · shares / ⌈entry / ONE⌉⌋`. The first supply is above 1,000 atoms and mints `a`, of which 1,000 shares belong to nobody for good. The lender gets the others, and `least` is about those. Afterwards the pool may not have and be owed more than 2^62 atoms, `⌈cash + (performing + flagged) · index / ONE⌉`, nor have more than 2^63 shares. If there are shares and `entry = 0`, the pool is dead and refuses. A closed pool (section 8) refuses too, since a newcomer pays for flagged debts in full.
- **Redeem** `s`: pays `⌊s · ⌊exit / ONE⌋ / shares⌋`, out of cash.

Tokens that someone sends to a program without being asked count for nothing.

**The outflow limit.** Within one window no more than `outflow` atoms leave a pool, net of what comes in, so that a mistake or a theft anywhere can't empty it before somebody notices. Windows begin at the multiples of `window`, the same for all. `accrue(now)` sets `room := outflow` if `last_time` lies in an earlier window. A `redeem` or `borrow` of more than `room` is refused, and lowers it by what it pays. What a `supply`, a repayment or a liquidation brings in raises it, up to 2^64 − 1. So whoever takes atoms out and brings them back in the same transaction uses nothing up. With `outflow = 2^64 − 1` there is no limit. What it costs:

- *Leaving can take longer.* If everybody wants out, they get `outflow` in each window, and whoever asks first gets it. **Somebody who has `outflow` atoms in the pool can keep everybody else in, for good:** they redeem all of it when a window begins, supply it again in its last second, and do the same in the next. That costs them only the interest of the time. So `outflow` should be large next to what any one lender or borrower has, and a program shouldn't promise that lenders can leave by a certain day. Who stays can still leave with a claim's own atoms, as below.
- *Twice as much can go around the end of a window,* at the end of one and the start of the next.
- *Collateral isn't limited.* Withdrawing what backs no loan can't be made to wait without locking its owner in, and what somebody else's mistake lets out there stays unbounded.
- Repaying, supplying and liquidating never wait.

**Leaving a pool without cash.** What somebody lends can leave at once, by anybody's claim (`lent_can_leave`). So one who holds a claim on a pool through something else, such as a share of a vault, and finds the pool lent out, can lend it a little, leave with those very atoms by the claim, and do that again, all in one transaction. Then they have a stake of their own instead of the claim, for an atom or two each time. That is so while the pool has no flagged debts beyond its reserve. If it has some, lending pays the entry value and the claim leaves at the exit value, and that difference is lost to them, even if the flag goes later. A closed pool refuses the lending, and so does one that is as large as a pool may be (2^62 atoms), so there they have to wait.

## 6. Prices

A quote has a `low` and a `high` price, the time of the observation, and whether it is `settled`. The program says what it is, from any source that it trusts. The kernel can't tell whether a quote is true. One that is malformed is no quote to it, and expired. Section 10 bounds what false ones can cost others.

| State | When |
|---|---|
| Expired | Older than `expiry`, or malformed: a time in the future, or not `0 < low ≤ high < 2^56` |
| Fresh | Not malformed, at most `max_age` old, and settled |
| Stale | Anything between |

Three prices come from it:

| | Collateral | Debt |
|---|---|---|
| What it *counts* for | `min(low, max_price)` | `min(high, max_price)` |
| What it is *sold* for in a liquidation | `low`, the whole of it | – |
| What a *loss* is counted by | as it counts, but for setting a flag `min(low, 4 · max_price)` | `min(high, 4 · max_price)`, by the quote that is there, however old |

So a price that is too high gives a bounded amount of credit, and takes a bounded amount of collateral. If a pool's asset trades above its `max_price`, nobody can borrow or take collateral out while they owe it, and a liquidator is paid only for `max_price`, so there may be nobody who wants to. The loss still comes to light, so a flag can be set and lenders who are quick don't leave it to the others. **The `max_price` of a pool should therefore be several times what the asset costs.**

**Why four times and not all of it.** Without a limit, whoever controls the price of one pool could borrow a single atom of it, name the largest price there is, and so flag any loan that they have, however sound. That closes good pools and lowers what their lenders get when they leave. With it, each atom of a debt that lies counts for at most four times `max_price` (`whole_capped`). All that the pool may lend then counts for at most four times its exposure limit. So a liar can flag a loan, of whatever size, only if that much more debt would make it insolvent. With an `initial` near the point where a loan is insolvent, that can be a loan many times larger than the pool's limit. A price that rises by more than that above its limit is seen only up to there. Below, *whole price* of a debt always means this one.

A stale price still has its last quote. An expired one counts as 0, for collateral and for debt, but not where a loss is counted: a debt whose oracle has stopped goes on costing what it last did there. The time doesn't matter for that, so a quote from the future counts there too. But a quote that isn't `0 < low ≤ high < 2^56` counts as 0 there as well, and the kernel remembers no earlier one. **So a program must not let such a quote replace a good one.** The lending circle refuses it.

**The circuit breaker** is a tool that a program may use, and no operation needs it: `Track::publish` says whether a new quote is settled. A program without one says `settled` always. It compares each quote with a reference (`ref_low`, `ref_high`, `ref_time`), by the settings `band` and `steady`. Two numbers are *apart* if the larger times `BPS` is more than the smaller times `BPS + band`. A publication is a **jump** if its `low` is apart from `ref_low`, or its `high` from `ref_high`. It becomes the quote in any case. Then:

- After a jump, it also becomes the reference, and is settled only if `steady = 0`.
- Otherwise, if it is at least `steady` seconds younger than the reference, it becomes the reference, and is settled.
- Otherwise the reference stays, and so does `settled`.

So a quote is settled if its time is at least `steady` seconds after that of the last jump (`settled_since`). The first publication is a jump, as 0 is apart from every price that isn't malformed. Times are those of the observations, and not of the transactions, so a price can't settle by growing older: somebody has to publish another observation, `steady` seconds later, that is still near. A settled quote differs by at most `(1 + band / BPS)^3` from every quote that was published before it and observed less than `steady` seconds before, settled or not (`published_near`): from the one to a reference, to the next, and to the other.

A price that has jumped counts as stale until it has settled. So it gives no new credit, it neither buys collateral nor pays for a debt, and it doesn't take a flag away. It still counts for whether a portfolio may be liquidated, and it can set a flag, which protects lenders who stay. Section 10 says what that costs.

## 7. Health

- `value(c) = ⌊amount · price / PRICE_ONE⌋`, and `cost(d) = ⌈owed · price / PRICE_ONE⌉`
- `credit(w) = Σ ⌊value(c) · w(c) / BPS⌋` over all collateral
- `burden = Σ ⌈cost(d) · weight / BPS⌉` over all debts

| Test | Condition | Collateral, if stale | Debt, if stale |
|---|---|---|---|
| `healthy` | No debt, or `burden < credit(initial)`, with `owed + 1` for each `owed`, and `high ≤ max_price` for each debt | 0 | Refuses the operation |
| `covered` | `burden ≤ credit(maintenance)`, with the whole `high` of each debt | 0 | Not covered |
| `liquidatable` | `credit(maintenance) < burden` | Its last quote | Its last quote |
| `insolvent` | `Σ ⌊value(c) · BPS / (BPS + bonus(c))⌋ < Σ cost(d)`, with the whole `high` of each debt: liquidators wouldn't pay for all of it | Its last quote | Its last quote, also once expired |
| `short` | The same, with `min(low, 4 · max_price)` for each collateral | If a debt has a fresh price, as in `insolvent`. If none has, `min(low, 4 · max_price)` by its last quote, also once expired | Its last quote, also once expired |

**`short` is what somebody has to show to set a flag.** A liquidation goes by the stricter `insolvent`, since the bound on bad assets rests on it. But that compares collateral which is cut at `max_price` with debts that aren't, or not so soon. If both assets of a sound loan rose above their limits together, or all feeds stopped, anybody could flag it and close its pools. With `short` both sides count by the same measure. Whoever is `short` is `insolvent` too (`short_insolvent`).

If some debt has a fresh price, the feeds haven't all stopped, and collateral without a fresh price counts for what it does elsewhere. So neither a dead feed nor a price that keeps jumping holds a flag off, and nor does a debt of a few atoms in a pool whose own feed is dead. A feed that ends for collateral and debt at about the same time makes neither flaggable: the debt's price stops being fresh at least ten minutes before the collateral's expires, if both have the same settings.

*What is left:*

- A collateral with a *fresh* price above its limit, true or not, keeps a flag off for up to four times what it gives credit for. It can be liquidated then, as soon as the loan is `liquidatable` and the debt's price is fresh too. If the debt's feed is dead, neither works until that is back or the collateral's price falls.
- If no debt has a fresh price, only the last quotes speak, also when the collateral has lost its worth since.
- If the collateral's feed stops while any debt of the portfolio has a fresh price, however small, or comes back later than the debt's, a sound loan can be flagged between `expiry` and its next price. With all prices fresh, anybody can take that flag off again if the loan is `covered`. If it isn't, it can be liquidated. A publisher should send the prices of collateral first, or all in one transaction.
- Above four times a limit, only the debt is cut or only the collateral, whichever comes first, so a sound loan can be flagged there too. With a jump, or a price that is late, that can already happen above the limit itself, for as long as one side is fresh and the other isn't.
- **A liquidation leaves a flag by `insolvent`.** So a loan that is `liquidatable`, though sound by its real prices, gets one from a payment of a few atoms, and its pools may close. That can be if an asset is above its limit, or if one of several collaterals has expired.

What has expired is worth 0 in each, but for a debt in the last two and for the case above, and isn't fresh either. The first two let someone out, so they trust only fresh prices. The others never refuse because of a price, so a speck of an asset whose oracle has stopped can't block a liquidation. They take the last quote as it is, whom it favours or not, and a debt whose price has expired costs nothing in `liquidatable`. So collateral whose price jumped up by mistake can hold off a liquidation or a flag, until a better price is published. All of them need every collateral and every debt of the portfolio, which the program has to pass.

A portfolio **may be liquidated** if it is liquidatable, or if it has a flag and isn't covered. So anyone can clear the flag of a covered portfolio, and liquidate one that isn't, as long as it has a debt and a collateral that both have a fresh price, and the payment buys an atom of that collateral (section 8 says when). The liquidation ends the flag if the portfolio is covered after it or has no debts left, as when its last collateral goes and the rest is written off. Otherwise the flag can stay: section 10 says what that means.

A portfolio that is healthy is covered, and one that is covered may not be liquidated. One that is insolvent is liquidatable, as long as each of its debts has a fresh price that isn't above `max_price`. Otherwise only a flag tells. The extra atom in `healthy` leaves room for the rounding of interest.

## 8. Operations

All refuse a zero amount, and a place in the portfolio that is out of range. "All pools" means every pool that the portfolio owes. A new amount goes to the entry that has the asset already, or to a free one if none has. Who may ask for an operation is up to the program: the second column says who should agree.

| Operation | Who agrees | Accrues | Effect | Refused if |
|---|---|---|---|---|
| `supply(a, least)` | Owner | The pool | Section 5 | The pool is closed; or fewer shares than `least`, or none |
| `redeem(s, least)` | Owner | The pool | Section 5 | Less than `least`, nothing, or more than `cash` or `room` |
| `deposit(a)` | Owner | – | Collateral in | `total` would pass `cap`, or there is no free entry |
| `withdraw(a)` | Owner | All pools | Collateral out | It isn't there; or, with a debt left, there is a flag, a pool is closed, or the rest isn't healthy |
| `borrow(a)` | Owner | All pools | Cash out, debt shares up | A flag, a closed pool, not healthy afterwards, `a > cash`, `a > room`, owes less than `min_debt`, no free entry, or `owed_total + lost > debt_cap` |
| `repay(limit)` | Anyone | The pool | A payment | Nothing is owed, or something below `min_debt` is left |
| `liquidate(limit, least)` | Anyone | All pools | Below | It may not be liquidated, or `taken · limit < least · paid` |
| `flag`, `unflag` | Anyone | All pools | Moves all its debts between `performing` and `flagged` | `flag`: there is one, or not `short`. `unflag`: there is none, or not covered |

A pool is **closed** if `lost + ⌈flagged · index / ONE⌉ > loss_limit`. This is a circuit breaker. While it is on, nobody supplies to the pool or borrows from it, and nobody who owes it borrows elsewhere or takes out collateral, unless they clear their debts. Redeeming, repaying, depositing and liquidating go on.

**Liquidate** names one debt and one kind of collateral, whose prices have to be fresh. The liquidator makes a payment, which costs `p`, and gets

`min(amount, ⌊⌊⌊p · price_d / PRICE_ONE⌋ · (BPS + b) / BPS⌋ · PRICE_ONE / price_c⌋)`

atoms, and is refused if that is 0. `price_d` is what the debt counts for, and `price_c` the whole price of the collateral, so borrowers and lenders lose nothing to its `max_price`. Here `b` depends on the portfolio:

- 0, if it isn't liquidatable.
- The collateral's `bonus`, if it is and isn't insolvent.
- If it is insolvent too, only what the debts leave over: `min(bonus, least_bonus + max(0, ⌊(BPS + least_bonus) · P / C⌋ − (BPS + least_bonus)))`, where `P = Σ ⌊value(c) · BPS / (BPS + least_bonus(c))⌋` is what all of the collateral would pay for with the least bonuses, and `C = Σ cost(d)` by the whole prices of the debts.

So lenders are never made to pay for more than the least bonus. The more a loan is under water, the less there is to gain, down to `least_bonus`, which they do pay, since otherwise nobody would liquidate it. If it were always the whole `bonus`, then with a collateral and a debt of 900 each, a bonus of 5% would cost the lenders 42.9. With a least bonus of 1%, it is 8.9. **What it costs:** liquidators earn less on loans that are nearly under water, and a `least_bonus` that is too small for their costs leaves such loans to wait, with a flag.

So a portfolio that may be liquidated only for its flag loses no bonus. A price that was wrong for a second can set a flag on a sound one, and the right price is a jump too, which has to settle before the flag can go. Until then anyone may swap its collateral for its debt at fresh prices, and nobody gains more by that than what lies between `low` and `high`. The payment has a limit of its own, `enough`, next to the liquidator's:

- With `missing = burden − credit(initial)`, with prices read as in `liquidatable`, `worth = ⌈missing · BPS² / (weight · BPS − sold)⌉`, `sold = ⌈initial · (BPS + bonus) · counted / price_c⌉` with what an atom of the collateral counts for, and `enough = ⌈worth · PRICE_ONE / price_d⌉`. The numbers `weight`, `initial` and `bonus` are those of the named debt and collateral. With the whole `bonus`, that is what brings the portfolio back to `healthy`, up to rounding and to prices that aren't fresh (`sold` is a whole number of 10^−8 parts, so a payment can go beyond health, in value, by up to that part of itself), since each unit of value that is paid lowers the burden by `weight` and the credit by `sold`.
- There is no such limit if the portfolio isn't liquidatable or is insolvent, if `worth` is at least the cost of the debt, if `sold ≥ weight · BPS`, if less than `min_debt` could be left (`enough + min_debt > owed`), or if a payment of `enough` buys no atom or all of the collateral. Nor if `missing ≥ 2^100`, which keeps the numbers within 128 bits: that is 2^100 quote units, more than there are of any token.

A liquidator who offers more pays and gets less, and isn't refused. So `least` is a rate, of `least` atoms for `limit`: a liquidation is refused if `taken · limit < least · paid`. Somebody else's payment just before can make this one smaller, but not worse, up to rounding. For a rate that means something, `limit` has to be near what is owed, and not 2^64 − 1, and `least` a little below the exact rate. If an atom of the collateral is worth a lot, rounding down can cost more than the bonus. Then the best `limit` is the cost of a whole number of atoms, not above `enough`. If the portfolio may still be liquidated afterwards, the next one can follow at once.

There is one exception to the refusal: if the portfolio has a flag and the payment clears its last debt, it gets at least one atom, whatever that is worth. Nobody else is owed anything then, so the excess is only the borrower's, and it is bounded: the atom at its maintenance weight is worth no more than the debt counted for. That is less strict than the bonus. The atom can be worth up to `weight / maintenance` times the debt, so up to 1.18 times with a weight of 1 and a maintenance of 85%, and twice with 50%. Without a flag the borrower keeps the atom, since no pool is closed for them, and nobody needs to act until the price has fallen further. `min_debt` applies to what is left, unless the liquidator took all of that kind of collateral. Then, in the same step:

- If the portfolio has no collateral left, **all** its debts are written off: their shares leave the pools, and each pool's `lost` rises by what was owed to it, up to 2^64 − 1. Its `reserve` falls by the shares times the index, down to 0 at most.
- Otherwise the flag is set if the portfolio is insolvent. One that was set already stays, unless the portfolio is covered.

A portfolio without debts has no flag. With debts, a flag goes away only once the portfolio is covered. If it were enough to be solvent, a lying price could set the flag, a deposit could clear it, and the pool would never close. If it had to be healthy, a price that dips for a second could keep a pool closed over a portfolio that nobody can liquidate. And if one with a flag had to be liquidatable, a debt whose price stops could do the same.

A portfolio with debts always holds some collateral, so there is no other way to a write-off, and no operation for it.

**New settings** of a listing or a pool can come at any time (`Listing::reset`, `Pool::reset`), if they are within the limits of section 3, a new `cap` isn't below `total`, and a new `debt_cap` isn't below the pool's debt shares. A pool is charged interest until then at the old rate. The kernel changes nothing else: no amount, no index, no value of a share. Three things follow that no kernel could prevent, and one that is about the outflow limit:

- *A borrower can lose.* A healthy loan can become liquidatable.
- *Lenders can lose, at a price that is true.* With a lower `max_price`, collateral counts for less than it is worth, and with a higher `bonus` it would pay for less, so a liquidation can leave a flag on a sound loan, which takes it out of the exit value. Anybody can set one at once if the bonus is high enough, if the price is more than four times the new limit, or if a shorter `expiry` has passed. Lower weights make a loan liquidatable, but set no flag. It is sold at its whole price, so the liquidation itself costs the lenders nothing (`a_lower_max_price_costs_no_lender` in [`rust/tests/own_rules.rs`](../rust/tests/own_rules.rs)). A lower `max_price` of the *pool* makes its debts count for less, and pays liquidators less.
- *A pool can open or close*, by a new `loss_limit`. And a longer `max_age` or `expiry` makes an old quote count again.
- *The room of a window* becomes at most the new `outflow`. A higher one counts from the next window on. A shorter `window` also brings that sooner.

A higher `min_debt` also refuses part payments that leave less. So who may change settings, and how long before the change people are told, is for the program.

## 9. Who bears a loss

1. The borrower's collateral, as far as it goes at its whole price, less the liquidators' bonus, which is only the least one where there is nothing left over.
2. The reserve of each pool that is still owed, for its own debts.
3. The lenders of those pools, in proportion to their shares, for the rest. They bear it at the exit value from the moment of the flag, and at the entry value from the write-off.

No other pool and no other portfolio ever pays. A reserve counts nothing towards `loss_limit`: a pool closes at the same moment with it as without. So a pool can close for good over a loss that its reserve has paid in full. What is left of the reserve then stays behind, as nobody owns it.

If a portfolio owes several pools and can't pay them all, liquidators choose which debt to repay and which collateral to take. The loss may fall on one pool alone, and the worst collateral tends to stay until the end.

## 10. A bad asset

Lenders can lose through any asset of their market, so what counts is by how much.

**The exposure limit** of an asset is what each other pool can lose to it, beyond that pool's `loss_limit`:

- for a listing, `cap · max_price / PRICE_ONE`, the most that all of its collateral ever counts for;
- for a pool, `debt_cap · max_price / PRICE_ONE`, times `index / ONE`, which is all interest since the pool was made, and at most 128. For new loans that is more than they can come to. Whoever doubts an asset should give it a low rate as well as a low cap.

**What a pool can lose to bad assets.** Take any listings and pools of the market as bad: their prices may say anything at any time. The set has to hold every asset whose price may lie, so all whose prices have the same source. Take a pool that isn't one of them. The amounts below are in quote units. What the pool lost and its `loss_limit` are at the pool's own price now, which is `min(high, max_price)`, and 0 once expired.

*Bad prices alone* (`bad_prices_alone`). Begin at any moment at which the pool is open. As long as nothing changes from then on but the bad assets' prices, gifts of tokens, and what the kernel's operations do, in any order, all that the pool has ever lost is at most:

| Part | What it is |
|---|---|
| Its `loss_limit` | Until that much is lost or flagged, the pool stays open |
| The exposure limits of all bad assets, once | They count for no more at one time (`exposure_capped`) |
| Two atoms for each liquidation in the market since the pool was last open | For rounding, where an atom is the highest `max_price` of one atom of any pool of the market, rounded up to a whole quote unit. For a cheap token that is many of its atoms |
| What was *hidden* at the beginning | What was missing in portfolios without a flag that no collateral covered, not even the bad, counted at `max_price`. It is 0 at the start of a market |

So a lying price can't be used over and over to take more: each round needs new room under the same limits. Time may pass in such a history only if it brings no interest and lets no other price expire.

*Any history* (`loss_bounded`). Take the last time that the pool was open, which every history has (`last_open`). All that the pool has ever lost, or may still lose, goes beyond its limit by at most the last three of these parts, as they were at that time, and what the prices of good assets, time and interest added since, less what they took away, each at the prices of its step.

What is hidden comes only from good prices, time and interest as well, less what they took away since the market began (`hidden_bounded`): no operation of the kernel adds to it (`step_hidden`). That part has no bound. It is the ordinary risk that a price falls faster than anybody liquidates, and also that a portfolio which only a lie holds up can't be liquidated at all while the good prices fall. The loss in the second case may then be in this part and in the exposure limits, so the bound can count it twice. Nothing here says that somebody can flag such a loan: section 7 says when.

"Has lost or may lose" is `lost`, and for each portfolio what would be missing if its bad collateral were worth nothing and its debts in bad pools were paid first, up to what it owes the pool.

- It holds because whoever takes good collateral pays its counted value for it, less the bonus. A payment in a bad pool's asset may be worth nothing, but it uses up debt that counts in that pool's exposure. And a portfolio that would be insolvent without its bad collateral either has a flag, which counts towards `loss_limit`, or is held up by bad collateral, which takes up its `cap`.
- *The bound is for each pool.* With several good pools, each can lose this much to the same bad asset, since its collateral can back new loans of the next pool once the first is closed. No theorem bounds the sum better than that.
- *What it doesn't say.* It doesn't bound what a lender loses who leaves while a flag is set, since the exit value leaves out all of a flagged debt, whether it is bad or not. While the pool's own price is expired it says nothing, since the debts then count for nothing. And if an asset is worth more than its `max_price`, the real loss is larger than what is counted here.
- *A bad pool's own lenders* have no such bound. If its price is too low, they lose what is borrowed from it, up to `debt_cap` and interest. If it is too high, its borrowers can be liquidated for a few atoms, and the rest of their debts is written off.

**True prices are enough to gain by a flag.** Somebody who lends and borrows in the same pool can flag their own sound loan while the collateral's price has expired and the debt's is fresh (section 7). Lenders who redeem then, without a `least`, get nothing for that debt, and those who stay, the borrower among them, gain it once the flag is off. So every redemption should name a `least` close to what is expected, and whoever sees a price missing can publish it where the program lets anyone.

Someone with a lying price can also set a flag, or take it away for as long as it takes to redeem. That moves losses between lenders, and the thief may be one of them. **The bound above says nothing of that.** A flag by a lying debt can reach loans whose gap to insolvency is up to four times that pool's exposure limit, close every pool that they owe, and lower the bonus of whoever liquidates them to the least one.

Borrowers are exposed as well. Who holds a listing or owes a pool whose price lies can be liquidated at that price.

So a thief who controls the price of some assets can cost each other pool of the market its whole `loss_limit`, and all their exposure limits on top. Lenders should read `loss_limit` as what they stake on the worst asset of the market, and a doubtful asset needs a low exposure limit.

If only one listing lies, its own share seems to be smaller, `maintenance` of its exposure limit, since a flag comes off at that weight. That is an argument and not a theorem. With two, one can hold a portfolio solvent while the other is taken, so the whole limit counts.

**After new settings** the bound is counted from the change, and what the change itself takes from the worth of collateral is a part of its own (`Shut.changes`): `loss_bounded` takes the largest atom since the start of the history, and `bad_prices_alone` begins at any moment, but speaks of a time without a change.

**An oracle that stops.** Its collateral gives no new credit at once, keeps its last quote in liquidations, and counts for nothing after `expiry`. A pool's debts can't be liquidated while its own price isn't fresh. They keep the last quote until `expiry` too. After that they cost nothing in `liquidatable`, but `insolvent` and `short` go on with the last quote, so a loss that comes to light can still be flagged, as far as that quote is right. If only the collateral's oracle has stopped, anybody can flag the loan after `expiry`, also one that was sound, since nobody knows what it is worth. If the debts' have stopped too, so that none of their prices is fresh, both sides keep their last quotes, and a loan that was sound by those can't be flagged (section 7). They stay in the book at face value. Its borrowers can still repay, and can't borrow or withdraw.

A flag can get stuck in two ways by the rules alone, and both need a price that isn't fresh: one that has stopped, or one that jumps again and again and so never settles. With a `band` of 1% and a `steady` of ten minutes, a price that is published every five minutes and moves by 1.1% each time does that for as long as it goes on. Apart from those, it stays while a liquidation can't run at all, as with tokens that somebody froze. Repaying still works then, unless those are the debt's own. If none of the collateral has a fresh price, the portfolio isn't covered, since stale collateral counts for nothing there, and it can't be liquidated, since that needs a fresh price for what is taken. If a debt has no fresh price, the portfolio isn't covered either, and nobody can liquidate that debt, however much good collateral there is. Meanwhile its pools stay closed if the flag closed them, and lenders who leave get nothing for its debts. Repaying needs no price. If the collateral has none, the flag ends when somebody repays enough that nothing is owed, adds fresh collateral, or the oracle is back. If a debt has none, that debt has to be repaid or its oracle be back, and more collateral doesn't help. If all collateral goes for the other debts, the rest is written off, which also ends the flag.

**A price that jumps.** If the program uses the circuit breaker, it is for prices that are wrong for a moment: a thin market that somebody pushes, a publisher's mistake, or a second of a halt that is over. Then nobody can borrow, withdraw, liquidate or take off a flag at such a price before it has held for `steady` seconds. What it costs, and what it leaves:

- *Real crashes.* A price has jumped if it changed by the factor `1 + band / BPS`: a `band` of 10% means a rise of 10% or a fall of 9.1%, and one of 100% a fall by half. Collateral whose price jumped can't be taken for `steady` seconds, and each further jump starts that again. As long as a price goes on falling that fast, nobody can take that collateral, and lenders bear what it loses meanwhile. The same goes for a debt whose price rises. So `band` should be more than what the asset moves by in `steady` seconds on a bad day, and `steady` should be a minute or so. A small `band` with a long `steady` is a trap.
- *Wrong prices within the band.* Those aren't caught, and count at once. Prices are compared with the reference, so one can go from the lowest that is near it to the highest in a second, by a factor of `(1 + band / BPS)²`. A loan at such a moment can be worth more than its collateral, unless `initial` times that factor, and times the same for the debt, is below 1. With an `initial` of 80%, a debt that doesn't move and a `band` of 25% it isn't: 1.25.
- *Slow moves.* A price that moves by less than `band` in `steady` seconds plus the longest time between two publications never jumps. If publications are rare, a slow move can look like a jump, even again and again. So whoever keeps a price going should publish at least every `steady / 4` seconds while it moves, and `steady` seconds after each jump.
- *Uncertain prices.* `low` and `high` are each compared, so an interval of an oracle that widens and narrows is a move too. `band` should be more than the widest interval that the program accepts, plus what the price moves.
- *Two observations.* The kernel knows only what is published. Somebody who finds two moments, `steady` seconds apart, at which the price was wrong in the same way can settle it, if nobody publishes one of those in between.
- *A lying publisher* only has to wait for `steady` seconds, or stay within the band. The bounds of this section on bad assets are the same with it as without.
- *Other assets.* A jump makes only its own asset stale. If it makes a portfolio liquidatable, its other collateral can be taken for its other debts at once. If it makes one `short`, somebody can set a flag, and it stays until the right price has settled, as may a closed pool. Once the right price is there, nobody gets a bonus unless the portfolio is liquidatable at that price, and then no more than with no flag.

**With fresh prices anybody can end a flag.** If one debt and one kind of collateral have a fresh price, anyone can repay the other debts, and then the flag can be cleared, or payments for the last debt are accepted and end it. It can take more than one, as the first may be limited by `enough`. That is proved of the model (`flag_can_end`), for payments in the same second by someone who has the tokens. It needs no act of the borrower. It isn't always worth it. If every debt is worth less than an atom, whoever repays all but one of them pays for those and gets at most the atom for the last, and nothing if the portfolio is covered by then. So a borrower who splits a loan into four such debts makes it dearer to end the flag.

## 11. What a program must do

[`Contract.antt`](../kernel/model/src/Contract.antt) states it exactly, as `Faithful`, and proves that every history of a program that does it is a history of these rules (`faithful_keeps`), and so has all the properties of section 12. The contract is about one market. In a program with several, each keeps it by itself, and that two of them don't share a vault is the program's to prove besides: as `circles_apart` does for the lending circle. For its program, each has to say what its states are, how it begins and goes on, and which book they show. Those definitions are a part of the claim, and whoever relies on it has to read them. The circle is proved to do it (`circle_faithful`), and so is a program in the abstract with any number of listings, pools and portfolios (`many_faithful` in [`Example.antt`](../kernel/model/src/Example.antt)).

| Duty | What it is |
|---|---|
| Begin well | A market begins empty, and its settings pass `valid` |
| One book | It keeps one value of each listing, pool, portfolio and stake, and calls with that one |
| All of it | It passes every collateral and every debt of the portfolio, each with its own listing or pool, with the quote of now, and with the interest until now |
| The result | It goes on only with what the kernel gave, so not at all after an error |
| All stored | It stores everything that the kernel gave, and changes nothing else |
| Time | It never goes back, and the book's time is the time there is |
| Settings | They change only by `reset` |
| The tokens | It holds at least what the kernel counts, `total` of each listing and `cash` of each pool, and each of these in a vault of its own, so that nothing is counted twice. A program with several markets keeps the vaults of each apart, too |

What the contract can't say, since the kernel knows of no people: that whoever asks may ask, that whoever pays gets it booked, that tokens go to whom they belong, and that quotes are true. A program that takes a deposit and books nothing holds more than the kernel counts, and so keeps the contract. A program that gets these wrong keeps all the properties, and robs its users.

## 12. What to prove

About every state that a program with the contract can reach, for any number of portfolios and stakes:

1. **Accounting**: each `total` is the sum of the portfolios' amounts, each pool's `performing` and `flagged` the sums of the debt shares of the portfolios without and with a flag, and `shares` the sum of the stakes and the 1,000 that nobody owns. The program holds at least `total` of each listing and `cash` of each pool. No portfolio has a listing or a pool twice.
2. **Health**: after a `borrow` or a `withdraw`, the portfolio has no debt or is `healthy`, and a `healthy` one is not `liquidatable`. An `insolvent` one is `liquidatable`, if each debt has a price that is fresh and not above its limit. A `healthy` one is `covered`, and a `covered` one may not be liquidated. One with a flag is covered or may be liquidated. If it is covered, its flag can be cleared. If not, a payment of all of a debt with a fresh price, for a collateral with a fresh price that it buys at least an atom of, is accepted.
3. **No dilution**: no operation lowers `entry / shares` except a write-off, and none lowers `exit / shares` except a write-off and a flag, which lower it by no more than the debts that they are about, or by nothing if those had a flag before. So a liquidation that ends without either lowers neither, also if it takes all collateral and clears all debt.
4. **Losses**: a write-off lowers the entry value of each pool by exactly the shares that the portfolio owed it, times the index, less what the reserve pays of that, raises its `lost` by what was owed to it, up to 2^64 − 1, and changes no other portfolio or stake. Nothing else changes `lost`. A portfolio with debts holds collateral.
5. **Isolation**: an operation changes only the listing that it names, the pools that the portfolio owes or borrows from, and that portfolio or stake. A listing's `credit(initial)` over all portfolios is at most `initial / BPS` of its exposure limit. Nobody supplies to a closed pool, borrows from it, or withdraws while owing it. `flag`, `unflag` and `liquidate` leave a portfolio that had a flag with a flag, without debts, or covered.
6. **Liquidation**: before it is settled, it doesn't raise `burden − credit(maintenance)` by more than the price of one atom of the debt, rounded up. For a portfolio that may be liquidated, with a fresh debt and a fresh collateral, an offer to clear the debt or to take all of the collateral is always accepted, if that buys at least one atom, also where `enough` makes the payment smaller. The one that clears the last debt of a portfolio with a flag always does. It may raise the difference by more, if it takes a single atom, and that atom at its maintenance weight is worth no more than the burden was. With one fresh debt and one fresh collateral, repayments of the other debts and then `unflag` or a few of `liquidate` can always end a flag.
7. **Settings**: no operation changes one but `reset`. That leaves every balance, share and index as it was after the interest, and all properties here hold after it.
8. **Bounds**: every portfolio has 8 entries for collateral and 4 for debts. A pool never has more than 2^56 debt shares or 2^63 lenders' shares. No product or sum of sections 4 to 8 reaches 2^128, if there are less than 2^64 atoms of each token and the time is below 2^56. An offer of 2^64 − 1 atoms always pays all of a debt, whatever the index, and costs at most 2^63.
9. **Leaving**: an offer of 2^64 − 1 atoms for a debt is always accepted and clears it, whatever the flag, the prices and the state of the pool, if the pool's cash and the payment are below 2^64 together. They are, if there are less than 2^64 atoms of the token. Collateral of a portfolio without debts can always be withdrawn. A stake can be redeemed if its value is at least one atom and the pool has that much cash and room. After somebody lends `a` atoms, any stake in that pool can be redeemed for up to `a`.
10. **Bad assets**: the bound of section 10 on what a pool loses to assets whose prices lie.
11. Not used here. A program may have a rule of its own under this number.
12. **The reserve**: it is never more than what the pool has and is owed, so neither value of the pool is below 0. Only a write-off lowers it, by what the portfolio owed or to 0. Accrual raises it by at most `cut` of the interest on unflagged debts, and nothing else does. A write-off that it covers lowers neither value of a share, if the debts had a flag before.
13. The same.
14. **Enough**: a payment of `enough` leaves at least `min_debt`, clears a share and buys an atom, so an offer of 2^64 − 1 is accepted with that limit as it is without it. Counted in fractions, `enough` pays for all that is missing, and for less than one quote unit and one atom of the debt more, with `sold` as it is after rounding. A portfolio that isn't liquidatable never loses a bonus. What lenders are short of, with the least bonuses counted, never grows by a liquidation by more than the price of one atom of the debt and one quote unit, whatever bonus was paid (`liquidation_no_dearer`), and for a portfolio that is liquidatable and insolvent that bonus is never below the least one. That compares the portfolio before and after, but before the rest of its debts is written off.
15. **The circuit breaker**: a quote is settled only if it was observed at least `steady` seconds after the last jump. It differs by at most `(1 + band / BPS)^3` from every quote that was published before it and observed less than `steady` seconds before it.
16. **The contract**: every step of a program that keeps section 11 is one of these rules, and every step of these rules is one that such a program may make.
17. **The code**: each function that succeeds is the operation of these rules on what it was given, and each that refuses does so where the rules do.
19. **The outflow limit**: from the first use of a pool in a window to the window's end, and without new settings between, its cash never falls by more than `outflow` below what it was at that first use, whatever operations there are and in whatever order. What came in since may leave besides. With `outflow = 2^64 − 1` from the start, or from the window after such a setting, nothing is ever refused for it.

## 13. Assumptions and accepted risks

- Quotes tell the truth, within `max_price`. Someone runs liquidations in time.
- The program keeps the contract of section 11, and asks the right people.
- What the proofs themselves trust is in [assumptions.md](assumptions.md).

Known and accepted in this version:

- A portfolio just past the limit loses the bonus on what brings it back to `healthy`, not on its whole debt (section 8). It can still lose the bonus on all of a debt that is small, or that would be left below `min_debt`, if a payment of `enough` would buy nothing or all of that collateral, or if it is insolvent.
- If a pool's asset rises above its `max_price` after it was borrowed, lenders of that pool aren't covered for the rest: the loan can get a flag, but liquidators are paid only for `max_price`.
- A wide gap between `low` and `high` costs borrowers, and pays liquidators.
- `loss_limit` can close a pool after honest losses too, and never reopens for what was written off.
- A price that a program derives from a pool or a vault may be moved within one transaction. The kernel can't tell.
- One atom of collateral may be worth more than a whole debt, as with a token without decimals. No payment buys an atom then, unless it is for the last debt of a portfolio with a flag. So a loan can be liquidatable, and wait for a lower price or a flag. An atom should be worth much less than `min_debt`.
- A flag puts such a borrower at risk of losing an atom worth up to `weight / maintenance` times the last debt, also after the price has recovered, and also if only a stale price keeps the portfolio from being covered. A borrower should clear a flag as soon as the portfolio is covered. And with several debts below an atom, ending a flag costs whoever does it money (section 10), so it may wait until the price has fallen further, and the pools stay closed meanwhile.
- A flag can stay, and keep pools closed, while no collateral of its portfolio has a fresh price, or one of its debts has none, also because they keep jumping, or a liquidation can't run, as with frozen tokens.
- A flagged portfolio that is solvent again but not covered keeps its pools' exit value down until it adds collateral, repays, or is liquidated. It can be liquidated, without a bonus or for a single atom, also if only a stale price keeps it from being covered. Without a bonus there may be nobody who wants to.
- A newcomer pays the entry value, so for flagged debts too, and may never get that back. The pool refuses supply once they pass `loss_limit`, which bounds it. Clients should show both values, `entry_value` and `exit_value`.
- Anyone can fill a listing's `cap` or a pool's `debt_cap` with their own money, and keep others out.
- At a high index one debt share is worth many atoms, up to 128. A payment below that clears nothing, and a loan of one atom owes more than one.
- A repayment by someone else just before one's own can leave less than one's part payment allows for, so that it is refused for `min_debt`. Paying everything always works.
- Loans of `min_debt` can be too small to be worth liquidating. The program sets it. The same goes for a portfolio just past the limit if `initial` and `maintenance` are close: `enough` is small then, and so is the bonus, until the price has fallen further. With a bonus of 5% on a collateral of 1,000, it is 14.7 for 80% and 85%, 2.2 for 84.5% and 85%, and 0.05 for 84.99% and 85%.
- A flag counts all of a loan as doubtful, also one that is covered for the most part. Counting only what is missing would need every debt's own price in the pool's book, and would have to change with each price. `loss_limit` should be set with that in mind.
- Whoever liquidates an insolvent portfolio chooses which of its pools bears the loss.
- Collateral without a price can be deposited, also into a portfolio with a flag. One atom of it keeps the rest of the debts from being written off, until somebody takes it, which needs a fresh price. The flag has taken them out of the exit value by then.
- The outflow limit has the costs that section 5 names.
- 8 kinds of collateral and 4 debts for a portfolio are fixed in the types of the kernel. More would be another kernel to prove. Somebody who needs more can open several portfolios.

- Someone who owns nearly all of a new pool can write off their own debts until it has far more shares than atoms, and then it takes no real supply. It costs a few atoms and needs a price that lies or crashes. A real first supply should come with the pool.
