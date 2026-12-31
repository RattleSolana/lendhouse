#!/usr/bin/env python3
"""Has AnTT compute the steps of the cross-margin model that the reference ledger took or refused.

    cross_traces.py OUT.antt [--steps N] [--seed N]

tests/cross_margin_reference.py is written from docs/kernel.md, not from the model. Its
self-test makes the worlds and operations. Each step becomes a proof by `refl` that `step` of
kernel/model/src/Spec.antt gives the same world, or refuses where the reference does.
"""
import argparse
import collections
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import cross_margin_reference as ref  # noqa: E402

# At least this many steps of each outcome in a run of 3,000 or more
NEEDED = {
    "supply": 100, "redeem": 100, "deposit": 100, "withdraw": 100, "borrow": 100, "repay": 50, "liquidate": 50,
    "mark": 10, "liquidate: written off": 10, "liquidate: flagged": 10, "liquidate: flag cleared": 1,
    "liquidate: paid by a reserve": 1, "liquidate: limited": 10, "reset_listing": 20, "reset_pool": 20,
    **{f"refused: {r}": 1 for r in (*ref.REASONS, ref.OVER_OUTFLOW) if r not in (ref.NO_SUCH, ref.MINTS_NOTHING, ref.BUYS_NOTHING)},
}
# Steps on listings and pools that don't exist: the model has one for every number.
PLACES = {"open_stake": 0, "deposit": 2, "borrow": 2, "quote_listing": 0, "quote_pool": 0, "donate_listing": 0,
          "donate_pool": 0}
SIMPLE = {"open_portfolio", "open_stake", "quote_listing", "quote_pool", "donate_listing", "donate_pool", "tick"}
NAMES = {"open_portfolio": "open-portfolio", "open_stake": "open-stake", "supply": "supplies", "redeem": "redeems",
         "deposit": "deposits", "withdraw": "withdraws", "borrow": "borrows", "repay": "repays",
         "liquidate": "liquidates", "mark": "marks", "quote_listing": "quote-listing", "quote_pool": "quote-pool",
         "donate_listing": "donate-listing", "donate_pool": "donate-pool", "tick": "tick"}


def text(x):
    if isinstance(x, bool):
        return str(x).lower()
    if isinstance(x, int):
        return str(x)
    if isinstance(x, tuple):
        return f"[ {', '.join(map(text, x))} ]" if x else "[]"
    if isinstance(x, ref.Quote):
        return f"(quote {text(x.formed)} {x.low} {x.high} {x.time} {text(x.settled)})"
    if isinstance(x, ref.Entry):
        return f"entry {x.asset} {x.amount}"
    if isinstance(x, ref.Stake):
        return f"stake {x.pool} {x.shares}"
    if isinstance(x, ref.Portfolio):
        return f"portfolio {text(x.held)} {text(x.debts)} {text(x.flag)}"
    if isinstance(x, ref.Listing):
        return "listing " + " ".join(text(v) for v in (
            x.price, x.max_price, x.max_age, x.expiry, x.initial, x.maintenance, x.bonus, x.least_bonus, x.cap, x.total, x.vault))
    if isinstance(x, ref.Pool):
        return "pool " + " ".join(text(v) for v in (
            x.price, x.max_price, x.max_age, x.expiry, x.weight, x.base, x.kink, x.slope_1, x.slope_2, x.debt_cap,
            x.loss_limit, x.min_debt, x.cut, x.outflow, x.window, x.cash, x.performing, x.flagged, x.lost, x.reserve, x.index,
            x.shares, x.last_time, x.room, x.vault))
    if isinstance(x, ref.World):
        return " ".join(f"({text(v)})" for v in (x.listings, x.pools, x.portfolios, x.stakes)) + f" {x.now}"
    raise TypeError(type(x))


HEADER = """\
-- Written by tools/cross_traces.py. Each line is a step that the reference ledger took or refused.
from Prim.Native.Nat use suc, zero, ℕ
from std.Bool use Bool, false, true
from std.List use List, [], ◌∷◌
from std.Option use Option, none, some
from std.Path use refl, ◌≡◌

from lendhouse.Resets use reset-listing, reset-pool
from lendhouse.Spec use *

abbrev quote : Bool → ℕ → ℕ → ℕ → Bool → Quote
quote formed low high time settled = record { formed = formed; low = low; high = high; time = time; settled = settled }

abbrev entry : ℕ → ℕ → Entry
entry asset amount = record { asset = asset; amount = amount }

abbrev stake : ℕ → ℕ → Stake
stake pool shares = record { pool = pool; shares = shares }

abbrev portfolio : List Entry → List Entry → Bool → Portfolio
portfolio held debts flag = record { held = held; debts = debts; flag = flag }

abbrev listing : Quote → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → Listing
listing q maxPrice maxAge expiry initial maintenance bonus leastBonus cap total vault = record {
  quote = q; maxPrice = maxPrice; maxAge = maxAge; expiry = expiry; initial = initial;
  maintenance = maintenance; bonus = bonus; leastBonus = leastBonus; cap = cap; total = total; vault = vault;
}

abbrev pool : Quote → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → ℕ → Pool
pool q maxPrice maxAge expiry weight base kink slope1 slope2 debtCap lossLimit minDebt cut outflow window cash performing flagged lost reserve index shares lastTime room vault = record {
  quote = q; maxPrice = maxPrice; maxAge = maxAge; expiry = expiry; weight = weight;
  base = base; kink = kink; slope1 = slope1; slope2 = slope2;
  debtCap = debtCap; lossLimit = lossLimit; minDebt = minDebt; cut = cut; outflow = outflow; window = window;
  cash = cash; performing = performing; flagged = flagged; lost = lost; reserve = reserve;
  index = index; shares = shares; lastTime = lastTime; room = room; vault = vault;
}

-- A list as a function of the number, with its last element for all numbers beyond.
abbrev at : {A : Type 0} → A → List A → ℕ → A
at d [] n = d
at d (x ∷ xs) zero = x
at d (x ∷ xs) (suc n) = at d xs n

abbrev upTo : {A : Type 0} → ℕ → (ℕ → A) → List A
upTo zero f = []
upTo (suc n) f = f 0 ∷ upTo n (λ k. f (suc k))

abbrev size : {A : Type 0} → List A → ℕ
size [] = 0
size (x ∷ xs) = suc (size xs)

-- What a world says of its first listings and pools
record View : Type 0 where
  listings : List Listing
  pools : List Pool
  portfolios : List Portfolio
  stakes : List Stake
  now : ℕ

abbrev view : List Listing → List Pool → List Portfolio → List Stake → ℕ → View
view ls bs ps ss now = record { listings = ls; pools = bs; portfolios = ps; stakes = ss; now = now }

abbrev world : List Listing → List Pool → List Portfolio → List Stake → ℕ → World
world ls bs ps ss now = record {
  listings = at (listing (quote false 0 0 0 false) 0 0 0 0 0 0 0 0 0 0) ls;
  pools = at (pool (quote false 0 0 0 false) 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0) bs;
  portfolios = ps; stakes = ss; now = now;
}

abbrev after : Op → List Listing → List Pool → List Portfolio → List Stake → ℕ → Option View
after op ls bs ps ss now =
    andThen (step op (world ls bs ps ss now)) λ w.
      some (view (upTo (size ls) w.listings) (upTo (size bs) w.pools) w.portfolios w.stakes w.now)

abbrev with-listing : ℕ → Listing → List Listing → List Pool → List Portfolio → List Stake → ℕ → Option View
with-listing k new ls bs ps ss now =
    let w : World = world ls bs ps ss now in
    some (view (upTo (size ls) (update w.listings k (reset-listing (w.listings k) new))) bs ps ss now)

abbrev with-pool : ℕ → Pool → List Listing → List Pool → List Portfolio → List Stake → ℕ → Option View
with-pool k new ls bs ps ss now =
    let w : World = world ls bs ps ss now in
    some (view ls (upTo (size bs) (update w.pools k (reset-pool (accruePool now (w.pools k)) new))) ps ss now)
"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("out")
    parser.add_argument("--steps", type=int, default=4000)
    parser.add_argument("--seed", type=int, default=24)
    args = parser.parse_args()
    spec = (ROOT / "kernel/model/src/Spec.antt").read_text()
    unfold = " ".join(re.findall(r"^unfoldable pub ([\w-]+)", spec, re.M))
    test = ref.SelfTest(args.seed, resets=True)
    seen, lines, steps = collections.Counter(), [], 0
    needed = NEEDED if args.steps >= 3000 else {}
    thin = lambda: {k: seen[k] for k, n in needed.items() if seen[k] < n}
    # Some outcomes are so rare that whether a run has them is luck. After `--steps`, it goes on for those alone.
    while len(lines) < args.steps or thin() and steps < 100 * args.steps:
        if steps % test.EPISODE == 0:
            test.new_world()
        steps += 1
        name, values = test.pick()
        old = test.w
        place = PLACES.get(name)
        if place is not None and values[place] >= len(old.listings if "listing" in name or name == "deposit" else old.pools):
            continue
        if name in ("donate_listing", "donate_pool", "tick") and values[-1] == 0:
            continue
        try:
            new = test.w = ref.OPERATIONS[name](old, *values)
            what, also = name, set()
            if name == "liquidate":
                was, now = old.portfolios[values[0]].flag, new.portfolios[values[0]].flag
                if any(a.lost != b.lost for a, b in zip(old.pools, new.pools)):
                    also.add("liquidate: written off")
                elif was != now:
                    also.add("liquidate: flagged" if now else "liquidate: flag cleared")
                if any(b.reserve < a.reserve for a, b in zip(old.pools, new.pools)):
                    also.add("liquidate: paid by a reserve")
                number, debt, held, limit, _ = values
                most = ref.enough_for(ref.accrue_pools(old, ref.pools_owed(old.portfolios[number])), number, debt, held)
                if most is not None and most < limit:
                    also.add("liquidate: limited")
        except ref.Refused as e:
            if name in ref.RESETS:  # The model says which settings are valid, and doesn't compute it.
                continue
            new, what, also = None, f"refused: {e.reason}", set()
        if len(lines) >= args.steps and not {what, *also} & set(thin()):
            continue
        # Liquidations and flags are rare and matter most, so there is a limit on the others.
        if what not in ("liquidate", "mark") and seen[what] >= args.steps // (100 if name in SIMPLE else 20):
            continue
        seen.update({what, *also})
        if name == "tick":
            values = (new.now,)
        if name in ref.RESETS:
            op = f"with-{name.split('_')[1]} {values[0]} ({text(values[1])})"
        else:
            op = f"after ({' '.join([NAMES[name], *map(text, values)])})"
        n = len(lines)
        lines.append(f"\nt{n} : {op} {text(old)} ≡ {'none' if new is None else f'some (view {text(new)})'}\n"
                     f"unfolding {unfold}\nt{n} = refl\n")
    used = ["Entry", "Listing", "Op", "Pool", "Portfolio", "Quote", "Stake", "World", "andThen", *unfold.split(),
            "update", "accruePool",
            *sorted({line.split("after (")[1].split()[0].rstrip(")") for line in lines if " : after (" in line})]
    pathlib.Path(args.out).write_text(HEADER.replace("use *", "use " + ", ".join(used)) + "".join(lines))
    print(", ".join(f"{k} {v}" for k, v in sorted(seen.items())))
    if thin():
        sys.exit(f"too few steps of: {thin()}")


main()
