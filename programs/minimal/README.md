# The lending circle

A program around [the kernel](../../docs/kernel.md), as small as one can be: one account, prices that its owner says, and settings that change. **Experimental, and not for real funds.**

A circle is up to 16 people who know each other. Its owner gives out the seats, says what the collateral and the cash are worth, and may change every setting. Members lend cash, put up collateral, borrow, and liquidate one another.

**Members trust the owner completely, with all that they put in.** Someone who sets the price can have anybody liquidated for nothing. They can also give their own collateral any price, and borrow all the cash of the lenders against one atom. New settings hold at once, without notice. A seat can't be taken back, the owner can't be replaced, and a circle can't be closed. If the owner's key is lost, the prices go stale, and then nobody borrows, liquidates, or withdraws while they owe something. The kernel only makes sure that the books stay right. Another program can be the opposite, with prices from an oracle and settings that nobody can change.

## Its one account

1,384 bytes: a tag, the owner, the two vaults, how many seats are taken, the settings, the counts of the listing and the pool, both quotes, and 16 seats of 64 bytes. `src/layout.rt` has the places, and `model/src/Book.antt` says what they mean.

## Its instructions

Numbers are little-endian, and the length has to be exact. Where the table says 0, anything will do. (s) signs, (w) is writable. The accounts are:

0 the circle (w), 1 whoever asks (s), 2 their token account (w), 3 the vault that is paid or pays (w), 4 the vaults' authority, 5 the token program.

| Code | Instruction | Data after the code | Accounts |
|---|---|---|---|
| 0 | Create | the settings (104 bytes), the authority's bump | 0 (s, w) the new circle, 1 (s) its owner, 2 the vault of collateral, 3 the vault of cash |
| 1 | New settings | the settings | 0, 1 the owner |
| 2 | Prices | the collateral's low and high, the cash's low and high (u64 each) | 0, 1 the owner |
| 3 | Give the next seat | the member's address | 0, 1 the owner |
| 4 | Supply cash | seat, 0, atoms (u64), least shares (u64) | all six |
| 5 | Redeem shares | seat, 0, shares, least atoms | all six |
| 6 | Deposit collateral | seat, 0, atoms, 0 (u64) | all six |
| 7 | Withdraw collateral | seat, 0, atoms, 0 | all six |
| 8 | Borrow cash | seat, 0, atoms, 0 | all six |
| 9 | Repay | seat, 0, most atoms, 0 | all six |
| 10 | Liquidate | own seat, the other's seat (a byte each), most atoms to pay, least collateral for it | all six |
| 11 | Flag a member who is `short`: who couldn't pay | the member's seat, 0 (17 bytes) | 0, 1 anybody (s) |
| 12 | Take a flag off a member whose debt is covered again | the same | 0, 1 anybody (s) |

The settings are `initial`, `maintenance`, `bonus`, `weight`, `kink`, `cut` (u16), `base`, `slope_1`, `slope_2` (u32), `max_price`, `max_age`, `expiry`, `cap` of the collateral, and `debt_cap`, `loss_limit`, `min_debt`, `max_price`, `max_age`, `expiry` of the cash (u64). [The kernel's rules](../../docs/kernel.md#3-state) say what each is. The other two of the kernel's are fixed: the least bonus is 0, so a liquidator gets nothing on top once a member's collateral is worth no more than the debt, and nothing limits how much cash may leave at once. A liquidator gets the collateral into their own seat. Whoever withdraws, borrows or redeems may name any token account to be paid. Only members repay, and each only their own debt, unless by a liquidation. The kernel would let anyone repay, and a program for strangers should too.

A flag says that a debt may not be paid in full. While it is there, whoever redeems gets less, so that nobody leaves before a loss at the others' cost, and the member can neither borrow nor withdraw. The kernel says when one may come or go. If the debts with a flag come to more than `loss_limit`, nobody supplies or borrows, and nobody who owes withdraws, until they are paid or the flags are off. What was written off counts too, and for good, so after that only new settings of the owner open it again.

Collateral whose price has expired counts for nothing while the price of the cash is still fresh. So then anybody can flag every member who owes, until the owner says a price again. The owner should say both prices together. If neither is fresh, the last prices of both still say who may be flagged.

**What members should know before they join.** The owner's prices have no circuit breaker. Between a move of the market and the owner's next price, a member can borrow at the old one, and lenders bear the difference, so `max_age` and `initial` should be low. The circle has no pause after a halt of Solana. If the owner loses their key, no price is told any more: nobody can borrow or liquidate, and lenders get back only what borrowers repay of their own will.

**Before it is created**, the circle has to be an account of the program with 1,384 bytes that are zero, which the system program can make in the same transaction. The authority of both vaults is the address that the program derives from `"vault"`, the circle's address and the bump. The vaults have to be two different accounts of the first token program, of 165 bytes, with that authority, not frozen, and with neither a delegate nor somebody who may close them. Nothing is asked of their mints, not even that they differ, so members should look at them.

## What is proved

- `circle_faithful` in `model/src/Faithful.antt`: the program keeps [the kernel's contract](../../docs/kernel.md#11-what-a-program-must-do), so every circle has the kernel's properties, whoever does what (`circle_kept`).
- `solana/claim/Chain.antt`: the file that Solana runs does just that, down to its bytes. Its hash is in `solana/program.sha256`.

No proof says that it accepts what is fine. The tests compare each refusal.

`test.sh` tests that file against the reference ledger, in LiteSVM and on a local validator. An instruction takes up to 330,000 compute units, so a transaction has to ask for more than the usual 200,000.
