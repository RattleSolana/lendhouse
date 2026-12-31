#!/usr/bin/env python3
"""Breaks a copy of the models in one place at a time, and checks that the proofs refuse each: tools/mutations.py [WORD]

With a WORD, it does only those faults whose name or file has it. The faults of a program's model are in its faults/model.py.
"""
import pathlib
import shutil
import subprocess
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "tools"))
import programs  # noqa: E402

ANTT = REPO / ".toolchain/antt/target/release/antt"

# (name, file, old text, new text)
RULES = [
    ("borrow while flagged", "kernel/model/src/Spec.antt", "isEmpty p.debts || (not p.flag && eachOwed", "isEmpty p.debts || (eachOwed"),
    ("a closed pool lends", "kernel/model/src/Spec.antt", "&& eachOwed w (λ b. not (closed b)) p && healthy w p", "&& healthy w p"),
    ("no health check", "kernel/model/src/Spec.antt", "(λ b. not (closed b)) p && healthy w p", "(λ b. not (closed b)) p"),
    ("healthy at a stale price", "kernel/model/src/Spec.antt", "(λ b. fresh b.quote b.maxAge w.now && withinLimit b)", "withinLimit"),
    ("a loan above the pool's limit", "kernel/model/src/Spec.antt", " && withinLimit b) p", ") p"),
    ("no spare atom", "kernel/model/src/Spec.antt", "(owedAt b.index e.amount + 1) * debtPrice", "owedAt b.index e.amount * debtPrice"),
    ("a flag goes once solvent", "kernel/model/src/Spec.antt", "(insolvent w p || (p.flag && not (covered w p)))", "insolvent w p"),
    ("unflag once solvent", "kernel/model/src/Spec.antt", "(p.flag && covered w p)", "(p.flag && not (insolvent w p))"),
    ("covered at a stale debt price", "kernel/model/src/Spec.antt", "eachOwed w (λ b. fresh b.quote b.maxAge w.now) p && leb", "leb"),
    ("supply to a closed pool", "kernel/model/src/Spec.antt", "          && not (closed b)\n", ""),
    ("no limit on shares", "kernel/model/src/Spec.antt", "          && leb b'.shares MAX-SHARES)", ")"),
    ("flag a solvent portfolio", "kernel/model/src/Spec.antt", "(not p.flag && short w p)", "(not p.flag)"),
    ("collateral at the high price", "kernel/model/src/Spec.antt", "strict l.quote l.maxAge now l.quote.low", "strict l.quote l.maxAge now l.quote.high"),
    ("collateral without a limit", "kernel/model/src/Spec.antt", "(fresh q maxAge now) (min price limit) 0", "(fresh q maxAge now) price 0"),
    ("a stale price counts for a loan", "kernel/model/src/Spec.antt", "cond (fresh q maxAge now) (min price limit) 0", "min price limit"),
    ("expired prices still count", "kernel/model/src/Spec.antt", "cond (expired q expiry now) 0 (min price limit)", "min price limit"),
    ("stale collateral counts for nothing", "kernel/model/src/Spec.antt", "lenient l.quote l.expiry now", "lenient l.quote l.maxAge now"),
    ("a stale debt counts for nothing", "kernel/model/src/Spec.antt", "lenient b.quote b.expiry now", "lenient b.quote b.maxAge now"),
    ("a quote from the future", "kernel/model/src/Spec.antt", " || ltb now q.time", ""),
    ("`lost` doesn't close a pool", "kernel/model/src/Spec.antt", "(b.lost + owedAt b.index b.flagged)", "(owedAt b.index b.flagged)"),
    ("borrow under the least debt", "kernel/model/src/Spec.antt", "            && leb b.minDebt (owedAt b.index (owing k p'))\n", ""),
    ("no limit on debt", "kernel/model/src/Spec.antt", "            && leb (owedAt b.index (debtShares b + s) + b.lost) b.debtCap\n", ""),
    ("no limit on collateral", "kernel/model/src/Spec.antt", "(ltb 0 a && leb (l.total + a) l.cap)", "(ltb 0 a)"),
    ("round a loan's shares down", "kernel/model/src/Spec.antt", "ceilDiv (a * ONE) b.index", "a * ONE / b.index"),
    ("round a payment's cost down", "kernel/model/src/Spec.antt", "cost = owedAt index cleared", "cost = cleared * index / ONE"),
    ("enter at the exit value", "kernel/model/src/Spec.antt", "ceilDiv (entryBook b) ONE) in", "ceilDiv (exitBook b) ONE) in"),
    ("leave at the entry value", "kernel/model/src/Spec.antt", "n * (exitBook b / ONE)", "n * (entryBook b / ONE)"),
    ("nobody's shares go to the first lender", "kernel/model/src/Spec.antt", "cond first (a - DEAD)", "cond first a"),
    ("a bonus on the bonus", "kernel/model/src/Spec.antt", "(BPS + bonus) / BPS * PRICE-ONE", "(BPS + bonus + bonus) / BPS * PRICE-ONE"),
    ("liquidate a healthy portfolio", "kernel/model/src/Spec.antt", "(mayLiquidate w p\n              && fresh", "(fresh"),
    ("a flagged portfolio gets stuck", "kernel/model/src/Spec.antt", "liquidatable w p || (p.flag && not (covered w p))", "liquidatable w p"),
    ("the last debt may buy nothing", "kernel/model/src/Spec.antt", "let last : Bool = p.flag && isEmpty (leave", "let last : Bool = false && isEmpty (leave"),
    ("the last debt buys an atom without a flag", "kernel/model/src/Spec.antt", "let last : Bool = p.flag && isEmpty (leave", "let last : Bool = isEmpty (leave"),
    ("a debt that isn't the last buys an atom", "kernel/model/src/Spec.antt", "let last : Bool = p.flag && isEmpty (leave p.debts dslot d (d.amount - r.cleared)) in", "let last : Bool = p.flag in"),
    ("a lying price counts without a limit for a loss", "kernel/model/src/Spec.antt", "0 (min q.high (LOSS * limit))", "0 q.high"),
    ("a loss counts at the limit and no more", "kernel/model/src/Spec.antt", "0 (min q.high (LOSS * limit))", "0 (min q.high limit)"),
    ("liquidate at a stale debt price", "kernel/model/src/Spec.antt", "              && fresh b.quote b.maxAge w.now\n", ""),
    ("dust is left after a liquidation", "kernel/model/src/Spec.antt",
     "\n              && (eqb got c.amount || enoughLeft b (d.amount - r.cleared))", ""),
    ("a write-off isn't recorded", "kernel/model/src/Spec.antt", "lost = min (b.lost + owedAt b.index s) U64MAX", "lost = b.lost"),
    ("debts outlive the last collateral", "kernel/model/src/Spec.antt", "cond (isEmpty p.held) (writeOff w i p) (reflag", "cond false (writeOff w i p) (reflag"),
    ("interest beyond the largest index", "kernel/model/src/Spec.antt", "min MAX-INDEX (b.index", "(b.index"),
    ("two entries of one asset", "kernel/model/src/Spec.antt", " && eqb others 0", ""),
    ("a price that jumped is fresh", "kernel/model/src/Spec.antt", " && leb (now - q.time) maxAge && q.settled", " && leb (now - q.time) maxAge"),
    ("a payment without a limit", "kernel/model/src/Spec.antt", "(min limit (enough missing weight sold priceD)) limit;", "limit limit;"),
    ("a limit also for the insolvent", "kernel/model/src/Spec.antt", "cond (due && not broke && limited", "cond (due && limited"),
    ("a bonus for a flag alone", "kernel/model/src/Spec.antt", "bonus = cond due (cond broke spare bonus) 0;", "bonus = cond broke spare bonus;"),
    ("a limit that rounds down", "kernel/model/src/Spec.antt", "* PRICE-ONE) priceD\n\n-- Whether less", "* PRICE-ONE - priceD) priceD\n\n-- Whether less"),
    ("a limit that leaves a speck", "kernel/model/src/Spec.antt", "      && leb (most + least) owed\n", "      && leb most owed\n"),
    ("a limit that buys nothing", "kernel/model/src/Spec.antt", "      && ltb 0 got\n      && ltb got held", "      && ltb got held"),
    ("a limit that buys all", "kernel/model/src/Spec.antt", "      && ltb 0 got\n      && ltb got held", "      && ltb 0 got"),
    ("a limit that aims at the maintenance weights", "kernel/model/src/Spec.antt", "(burden w p - lastCredit w p)", "(burden w p - maintenanceCredit w p)"),
    ("`least` for less than was offered", "kernel/model/src/Spec.antt", "leb (least * r.cost) (got * limit)", "leb least got"),
    ("no pool saves", "kernel/model/src/Spec.antt", "(b.reserve + b.performing * (index - b.index) / BPS * b.cut)", "b.reserve"),
    ("debts with a flag save too", "kernel/model/src/Spec.antt", "(b.reserve + b.performing * (index", "(b.reserve + debtShares b * (index"),
    ("newcomers pay for the reserve", "kernel/model/src/Spec.antt", "entryBook b = grossBook b - b.reserve", "entryBook b = grossBook b"),
    ("who leaves takes the reserve along", "kernel/model/src/Spec.antt", "exitBook b = min (sureBook b) (entryBook b)", "exitBook b = sureBook b"),
    ("the reserve pays for no flagged debt", "kernel/model/src/Spec.antt", "exitBook b = min (sureBook b) (entryBook b)", "exitBook b = sureBook b - b.reserve"),
    ("the reserve pays no loss", "kernel/model/src/Spec.antt", "  reserve = b.reserve - s * b.index;\n", ""),
    ("the reserve is gone after a loss", "kernel/model/src/Spec.antt", "  reserve = b.reserve - s * b.index;\n", "  reserve = 0;\n"),
    ("a pool's limit leaves the reserve out", "kernel/model/src/Spec.antt", "ceilDiv (grossBook b') ONE", "ceilDiv (entryBook b') ONE"),
    ("lenders pay for a bonus", "kernel/model/src/Spec.antt", "cond due (cond broke spare bonus) 0", "cond due bonus 0"),
    ("the spare bonus is all of it", "kernel/model/src/Spec.antt", "    min bonus (least + ((BPS + least) * proceeds / costs - (BPS + least)))", "    bonus"),
    ("no least bonus", "kernel/model/src/Spec.antt", "    min bonus (least + ((BPS", "    min bonus (0 + ((BPS"),
    ("collateral is sold for what it counts", "kernel/model/src/Spec.antt", "(fresh l.quote l.maxAge now) l.quote.low 0", "(fresh l.quote l.maxAge now) (min l.quote.low l.maxPrice) 0"),
    ("a limit on a debt's price hides a loss", "kernel/model/src/Spec.antt", "* lastPrice b.quote b.maxPrice) PRICE-ONE", "* debtPrice b w.now) PRICE-ONE"),
    ("a flag by what collateral gives credit for", "kernel/model/src/Spec.antt", "(lastLow l.quote l.maxPrice)", "(min (lastLow l.quote l.maxPrice) l.maxPrice)"),
    ("a flag when all feeds have stopped", "kernel/model/src/Spec.antt", "cond (live && not (fresh l.quote l.maxAge now)) (lenientPrice l now)", "cond (not (fresh l.quote l.maxAge now)) (lenientPrice l now)"),
    ("a dead feed of collateral hides a loss", "kernel/model/src/Spec.antt", "cond (live && not (fresh l.quote l.maxAge now)) (lenientPrice l now)", "cond false (lenientPrice l now)"),
    ("one dead debt hides the others", "kernel/model/src/Spec.antt", "anyFresh w p = not (eachOwed w (λ b. not (fresh b.quote b.maxAge w.now)) p)", "anyFresh w p = eachOwed w (λ b. fresh b.quote b.maxAge w.now) p"),
    ("a loan beyond what may go", "kernel/model/src/Spec.antt", "            && leb a b.room\n", ""),
    ("an exit beyond what may go", "kernel/model/src/Spec.antt", " && leb out b.cash && leb out b.room)", " && leb out b.cash)"),
    ("a loan leaves as much room", "kernel/model/src/Spec.antt", "              room = b.room - a;\n", ""),
    ("an exit leaves as much room", "kernel/model/src/Spec.antt", "                  room = b.room - out;\n", ""),
    ("a supply makes no room", "kernel/model/src/Spec.antt", "        room = roomier b.room a;\n", ""),
    ("a payment makes no room", "kernel/model/src/Spec.antt", " room = roomier b.room r.cost;", ""),
    ("no window ever starts", "kernel/model/src/Spec.antt", "cond (eqb (now / b.window) (b.lastTime / b.window)) b.room b.outflow", "b.room"),
    ("every second starts a window", "kernel/model/src/Spec.antt", "cond (eqb (now / b.window) (b.lastTime / b.window)) b.room b.outflow", "cond (eqb now b.lastTime) b.room b.outflow"),
    ("a window may have no length", "kernel/model/src/Health.antt", "(0 < b.outflow) × (0 < b.window)", "(0 < b.outflow) × (0 < b.outflow)"),
    ("nothing is a jump", "kernel/model/src/Breaker.antt", "jumps t low high = apart t.band low t.refLow || apart t.band high t.refHigh", "jumps t low high = false"),
    ("a jump is settled at once", "kernel/model/src/Breaker.antt", "settled = leb t.steady 0; refLow", "settled = true; refLow"),
    ("any second observation settles", "kernel/model/src/Breaker.antt", "(cond (leb t.steady (time - t.refTime))", "(cond true"),
    ("a jump doesn't start the time again", "kernel/model/src/Breaker.antt", "settled = leb t.steady 0; refLow = low; refHigh = high; refTime = time })", "settled = leb t.steady 0; refLow = low; refHigh = high })"),
    ("the reference creeps along", "kernel/model/src/Breaker.antt", "(record t { low = low; high = high; time = time }))\n\n", "(record t { low = low; high = high; time = time; refLow = low; refHigh = high }))\n\n"),
]

# In the functions that the kernel's contracts are about, which the proofs tie to the model
RULES += [
    ("the kernel reports no cost", "kernel/model/src/Standing.antt", "record { cost = r.cost; seized = got })))", "record { cost = 0; seized = got })))"),
    ("the kernel repays for nothing", "kernel/model/src/Standing.antt", "collect p.flag r b), r.cost))", "collect p.flag r b), 0))"),
    ("the kernel seizes at a stale price", "kernel/model/src/Standing.antt", "\n                  && x.price.fresh\n", "\n"),
    ("the kernel's flag stays behind", "kernel/model/src/Standing.antt", "a.portfolio.debts a.loans;\n    })", "[] a.loans;\n    })"),
    ("the kernel leaves without a test", "kernel/model/src/Standing.antt", "leb amount e.amount && local-may-leave a')", "leb amount e.amount)"),
    ("the kernel counts stale collateral", "kernel/model/src/Local.antt", "sure-value a c = cond c.price.fresh (value c.price.low a) 0", "sure-value a c = value c.price.low a"),
    ("the kernel forgets the weight of a debt", "kernel/model/src/Local.antt", "l.price.high) PRICE-ONE * l.pool.weight) BPS)", "l.price.high) PRICE-ONE * BPS) BPS)"),
]

# In the contract of a program with the kernel. Each duty is replaced by something that is always true, `NOTHING`, and then
# the proof of the kernel's promises has to fail, since it uses that line. That programs which keep the duty don't fit the weaker contract any more would prove
# nothing, so the converse, `step_calls`, is cut out, and only the kernel's own proofs are asked.
CONTRACT = "kernel/model/src/Contract.antt"
NOTHING = "w.now ≡ w.now"
DUTIES = [
    ("a program passes another portfolio", "  pub portfolio : get_elem? w.portfolios i ≡ some a.portfolio\n", f"  pub portfolio : {NOTHING}\n"),
    ("a program leaves out collateral", "  pub collateral : Seen (λ k. collateral-of w.now (w.listings k)) a.portfolio.held a.collateral\n", f"  pub collateral : {NOTHING}\n"),
    ("a program leaves out a debt", "  pub loans : Seen (λ k. loan-of w.now (w.pools k)) a.portfolio.debts a.loans\n", f"  pub loans : {NOTHING}\n"),
    ("a program charges no interest before a withdrawal", "      → Passes (now-owed w a.portfolio) i a\n      → local-withdraw", "      → Passes w i a\n      → local-withdraw"),
    ("a program charges no interest before a loan", "      → Passes (now-borrowed w a.portfolio k) i a\n", "      → Passes w i a\n"),
    ("a program charges no interest on the pool that lends", "      → get_elem? a.loans slot ≡ some (loan-of w.now (accruePool w.now (w.pools k)))\n", "      → get_elem? a.loans slot ≡ some (loan-of w.now (w.pools k))\n"),
    ("a program charges no interest before a liquidation", "      → Passes (now-owed w a.portfolio) i a\n      → local-liquidate", "      → Passes w i a\n      → local-liquidate"),
    ("a program charges no interest before a flag", "      → Passes (now-owed w a.portfolio) i a\n      → local-mark", "      → Passes w i a\n      → local-mark"),
    ("a program charges no interest before a supply", "local-supply (accruePool w.now (w.pools s.pool))", "local-supply (w.pools s.pool)"),
    ("a program charges no interest before a redemption", "local-redeem (accruePool w.now (w.pools s.pool))", "local-redeem (w.pools s.pool)"),
    ("a program charges no interest before a payment", "local-repay p (accruePool w.now (w.pools e.asset))", "local-repay p (w.pools e.asset)"),
    ("a program borrows from another pool", "      → get_elem? a.loans slot ≡ some (loan-of w.now (accruePool w.now (w.pools k)))\n", f"      → {NOTHING}\n"),
    ("a program supplies for another stake", "      → get_elem? w.stakes i ≡ some s\n      → local-supply", f"      → {NOTHING}\n      → local-supply"),
    ("a program redeems another stake", "      → get_elem? w.stakes i ≡ some s\n      → local-redeem", f"      → {NOTHING}\n      → local-redeem"),
    ("a program goes on after a refused supply", "      → local-supply (accruePool w.now (w.pools s.pool)) amount least ≡ some (b, minted)\n", f"      → {NOTHING}\n"),
    ("a program goes on after a refused redemption", "      → local-redeem (accruePool w.now (w.pools s.pool)) s.shares shares least ≡ some (b, atoms)\n", f"      → {NOTHING}\n"),
    ("a program goes on after a refused deposit", "      → local-deposit p (w.listings k) slot k amount ≡ some (p', l)\n", f"      → {NOTHING}\n"),
    ("a program goes on after a refused payment", "      → local-repay p (accruePool w.now (w.pools e.asset)) slot limit ≡ some ((p', b), cost)\n", f"      → {NOTHING}\n"),
    ("a program goes on after a refused withdrawal", "      → local-withdraw a slot amount ≡ some a'\n", f"      → {NOTHING}\n"),
    ("a program goes on after a refused loan", "      → local-borrow a slot k amount ≡ some a'\n", f"      → {NOTHING}\n"),
    ("a program goes on after a refused liquidation", "      → local-liquidate a dslot cslot limit least ≡ some (a', t)\n", f"      → {NOTHING}\n"),
    ("a program goes on after a refused flag", "      → local-mark a flag ≡ some a'\n", f"      → {NOTHING}\n"),
    ("a program doesn't store the portfolio", "  pub portfolio : w'.portfolios ≡ set w.portfolios i a'.portfolio\n", f"  pub portfolio : {NOTHING}\n"),
    ("a program doesn't store a pool", "  pub pools : Seen w'.pools es (pools-of a'.loans)\n", f"  pub pools : {NOTHING}\n"),
    ("a program changes a pool besides", "  pub other-pools : (k : ℕ) → sumOf (amountIn k) es ≡ 0 → w'.pools k ≡ w.pools k\n", f"  pub other-pools : (k : ℕ) → sumOf (amountIn k) es ≡ 0 → {NOTHING}\n"),
    ("a program changes a stake besides", "  pub stakes : w'.stakes ≡ w.stakes\n", f"  pub stakes : {NOTHING}\n"),
    ("a program moves its clock besides", "  pub time : w'.now ≡ w.now\n", f"  pub time : {NOTHING}\n"),
    ("a program changes collateral at a loan", "      → w'.listings ≡ w.listings\n      → Call w w'\n  -- Pays", f"      → {NOTHING}\n      → Call w w'\n  -- Pays"),
    ("a program doesn't store less collateral after a withdrawal", "      → w'.listings ≡ (takeOut w e amount).listings\n", f"      → {NOTHING}\n"),
    ("a program doesn't store less collateral after a liquidation", "      → w'.listings ≡ (takeOut w e t.seized).listings\n", f"      → {NOTHING}\n"),
    ("a program doesn't store a supply", "      → w' ≡ with-stake w i s b (s.shares + minted)\n", f"      → {NOTHING}\n"),
    ("a program doesn't store a redemption", "      → w' ≡ with-stake w i s b (s.shares - shares)\n", f"      → {NOTHING}\n"),
    ("a program doesn't store a deposit", "      → w' ≡ with-listing w i k (p', l)\n", f"      → {NOTHING}\n"),
    ("a program doesn't store a payment", "      → w' ≡ with-paid w i e.asset (p', b)\n", f"      → {NOTHING}\n"),
    ("a program deposits for another portfolio", "      → get_elem? w.portfolios i ≡ some p\n      → local-deposit", f"      → {NOTHING}\n      → local-deposit"),
    ("a program pays for another portfolio", "      → get_elem? w.portfolios i ≡ some p\n      → get_elem? p.debts", f"      → {NOTHING}\n      → get_elem? p.debts"),
    ("a program pays another debt", "      → get_elem? p.debts slot ≡ some e\n", f"      → {NOTHING}\n"),
    ("a program withdraws from another entry", "      → get_elem? a.portfolio.held slot ≡ some e\n", f"      → {NOTHING}\n"),
    ("a program seizes from another entry", "      → get_elem? a.portfolio.held cslot ≡ some e\n", f"      → {NOTHING}\n"),
    ("a program changes collateral at a flag", "      → w'.listings ≡ w.listings\n      → Call w w'\n  -- Prices", f"      → {NOTHING}\n      → Call w w'\n  -- Prices"),
    ("a program changes more than the time", "w.now ≤ t → w' ≡ record w { now = t } →", f"w.now ≤ t → {NOTHING} →"),
    ("a program opens more than a portfolio", "        w' ≡ record w { portfolios = w.portfolios ++ [ emptyPortfolio ] }\n", f"        {NOTHING}\n"),
    ("a program opens more than a stake", "      → w' ≡ record w { stakes = w.stakes ++ [ record { pool = k; shares = 0 } ] }\n", f"      → {NOTHING}\n"),
    ("a program changes more than a listing's price", "      → w' ≡ record w { listings = update w.listings k (record (w.listings k) { quote = q }) }\n", f"      → {NOTHING}\n"),
    ("a program changes more than a pool's price", "      → w' ≡ record w { pools = update w.pools k (record (w.pools k) { quote = q }) }\n", f"      → {NOTHING}\n"),
    ("a program lets time go back", "  waits : (t : ℕ) → w.now ≤ t → ", f"  waits : (t : ℕ) → {NOTHING} → "),
    ("a program changes settings by itself", "  resets : Reset w w' → Call w w'\n", f"  resets : {NOTHING} → Call w w'\n"),
    ("a program begins with debts", "P.Book s w × Start w × Valid w\n  -- Each", f"P.Book s w × ({NOTHING}) × Valid w\n  -- Each"),
    ("a program begins with any settings", "P.Book s w × Start w × Valid w\n  -- Each", f"P.Book s w × Start w × ({NOTHING})\n  -- Each"),
    ("a program's book is of another time", "P.Book s w → w.now ≡ P.now s\n  -- It", f"P.Book s w → {NOTHING}\n  -- It"),
    ("a program doesn't hold the tokens", "P.KeptIn s p v × (counted w p ≤ P.holds s v))\n  -- and", "P.KeptIn s p v × (0 ≤ P.holds s v))\n  -- and"),
    ("a program counts the same tokens twice", "      → P.KeptIn s q v\n      → p ≡ q\n", "      → P.KeptIn s q v\n      → p ≡ p\n"),
]
CONVERSE = "-- No more than that: every step", "-- Whole histories"

# In what new settings may be, and when they count
RESETS = "kernel/model/src/Resets.antt"
RULES += [
    ("a cap below the collateral there", RESETS, "      → (w.listings k).total ≤ new.cap\n", ""),
    ("a debt cap below the debts", RESETS, "      → debtShares (w.pools k) ≤ new.debtCap\n", ""),
    ("new settings of collateral that aren't valid", RESETS, "      → ValidListing (reset-listing (w.listings k) new)\n", ""),
    ("new settings of a pool that aren't valid", RESETS, "      → ValidPool (reset-pool (w.pools k) new)\n", ""),
    ("new settings before the interest", RESETS, "{ pools = update w.pools k (reset-pool (accruePool w.now (w.pools k)) new) }", "{ pools = update w.pools k (reset-pool (w.pools k) new) }"),
    ("new settings forget the losses", RESETS, "  minDebt = new.minDebt;\n", "  minDebt = new.minDebt;\n  lost = 0;\n"),
    ("new settings raise the index", RESETS, "  minDebt = new.minDebt;\n", "  minDebt = new.minDebt;\n  index = new.index;\n"),
    ("new settings start a window", RESETS, "  room = min b.room new.outflow;\n", "  room = new.outflow;\n"),
    ("a lower limit waits for the next window", RESETS, "  room = min b.room new.outflow;\n", "  room = b.room;\n"),
]


MODELS = ["kernel/model", "solana/accounts/model", *(f"programs/{name}/model" for name in programs.uses())]


def check(folder, env):
    return subprocess.run([ANTT, "check", "src"], cwd=folder, env=env, capture_output=True, text=True)


def main():
    failed = False
    with tempfile.TemporaryDirectory() as folder:
        root = pathlib.Path(folder)
        (root / ".toolchain").symlink_to((REPO / ".toolchain").resolve())
        for model in MODELS:
            shutil.copytree(REPO / model, root / model, ignore=shutil.ignore_patterns(".antt*", "build"))
        # The example keeps the contract as it is, so it would refuse any other, whether the kernel's proofs need the line or not.
        (root / "kernel/model/src/Example.antt").unlink()
        listed = root / "kernel/model/src/Lib.antt"
        listed.write_text(listed.read_text().replace("pub mod Example\n", ""))
        env = {"PATH": "/usr/bin:/bin", "HOME": folder, "ANTT_CACHE_DIR": f"{folder}/cache"}
        for model in MODELS:
            if check(root / model, env).returncode:
                sys.exit(f"{model} doesn't check before any fault")
        path = root / CONTRACT
        whole = path.read_text()
        start, end = map(whole.index, CONVERSE)
        promises = whole[:start] + whole[end:]
        # What the model stores is compared with a copy of the duty. So a fault is only refused where the duty is used, and
        # not because the proof can't build it any more.
        duty = promises[promises.index("pub record Stores "):promises.index("-- A call of each function")]
        duties_end = promises.index("-- Books that agree")
        proof = promises[duties_end:].replace("→ Stores w v i", "→ Gives w v i").replace("→ Stores w w' i a", "→ Gives w w' i a")
        promises = promises[:duties_end] + duty.replace("Stores", "Gives").replace("pub ", "") + proof
        # A duty that nothing needs has to go unnoticed, or what follows would say nothing.
        useless = promises.replace("  pub time : w'.now ≡ w.now\n", f"  pub time : w'.now ≡ w.now\n  pub useless : {NOTHING}\n")
        for text in (promises, useless):
            path.write_text(text)
            if check(root / "kernel/model", env).returncode:
                sys.exit("the kernel's promises don't check without the converse, or not with a useless duty")
        duties = [d for d in DUTIES if all(word in d[0] + CONTRACT for word in sys.argv[1:])]
        for name, old, new in duties:
            if promises.count(old) != 1:
                sys.exit(f"{name}: its text stands {promises.count(old)} times in the contract")
            path.write_text(promises.replace(old, new))
            refused = check(root / "kernel/model", env).returncode
            print(f"refused by the kernel's promises: {name}" if refused else f"NOT REFUSED: {name}", flush=True)
            failed |= not refused
        path.write_text(whole)
        own = [f for name in programs.uses() if (REPO / f"programs/{name}/faults/model.py").exists() for f in programs.faults(f"programs/{name}", "model").FAULTS]
        faults = [f for f in RULES + own if all(word in f[0] + f[1] for word in sys.argv[1:])]
        for name, file, old, new in faults:
            path = root / file
            text = path.read_text()
            if text.count(old) != 1:
                sys.exit(f"{name}: its text stands {text.count(old)} times in {file}")
            path.write_text(text.replace(old, new))
            # A program's proofs are only asked about a fault that the rules' own proofs accept.
            by = next((model for model in MODELS if check(root / model, env).returncode), None)
            path.write_text(text)
            print(f"refused by the proofs of {by}: {name}" if by else f"NOT REFUSED: {name}", flush=True)
            failed |= not by
    print(f"{len(duties) + len(faults)} faults")
    sys.exit(failed)


main()
