#!/usr/bin/env python3
"""Writes steps of the reference ledger for the test of the kernel's Rust crate: crate_steps.py [--steps N] [--seed N]

rust/tests/ledger.rs reads them, and says what a line is.
"""
import argparse
import random

import cross_margin_reference as ref

SKIPPED = ("donate_listing", "donate_pool")  # The kernel doesn't know of these.


def words(x) -> list:
    if isinstance(x, ref.Quote):
        # One that fits in no record is none.
        if not all(0 <= n < 1 << 64 for n in (x.low, x.high, x.time)):
            return [False, 0, 0, 0, False]
        return [x.formed, x.low, x.high, x.time, x.settled]
    if isinstance(x, ref.Listing):
        return [x.initial, x.maintenance, x.bonus, x.least_bonus, x.max_price, x.max_age, x.expiry, x.cap]
    if isinstance(x, ref.Pool):
        return [x.weight, x.base, x.kink, x.slope_1, x.slope_2, x.debt_cap, x.loss_limit, x.min_debt, x.cut, x.outflow, x.window,
                x.max_price, x.max_age, x.expiry]
    return [x]


def numbers(w: ref.World) -> list:
    out = [w.now]
    for l in w.listings:
        out += [*words(l), l.total]
    for p in w.pools:
        out += [p.weight, p.kink, p.cut, p.base, p.slope_1, p.slope_2, p.debt_cap, p.loss_limit, p.min_debt, p.outflow, p.window,
                p.max_price, p.max_age, p.expiry, p.cash, p.performing, p.flagged, p.lost, p.index, p.shares, p.last_time, p.room, p.reserve]
    for pf in w.portfolios:
        out += [n for e in (*pf.held, *pf.debts) for n in ((e.asset, e.amount) if e.amount else (0, 0))] + [pf.flag]
    return out + [n for s in w.stakes for n in (s.pool, s.shares)]


def line(*xs) -> str:
    return " ".join(str(int(x)) if isinstance(x, (bool, int)) else x for x in xs)


def begin(w: ref.World) -> None:
    print(line("new", len(w.listings), len(w.pools), w.now, *(n for x in (*w.listings, *w.pools) for n in words(x))))
    now = ref.World(w.listings, w.pools, now=w.now)
    for name, args in [("open_portfolio", ())] * len(w.portfolios) + [("open_stake", (s.pool,)) for s in w.stakes]:
        now = ref.OPERATIONS[name](now, *args)
        print(line(name, *args), "=", line(*numbers(now)))


def publications(r: random.Random) -> None:
    """A price record, and observations of which some jump and some don't"""
    band, steady = r.choice((100, 10_000, r.randint(100, 10_000))), r.choice((0, 1, 600, r.randint(2, 60)))
    held, at, time = ref.Track(band, steady), r.randint(1, 1 << 50), r.randint(1, 1 << 30)
    print(line("track", band, steady))
    for _ in range(12):
        time += r.choice((0, 1, steady, r.randint(0, steady + 1)))
        # Near the last reference, at the band itself, just past it, or anywhere
        mark = held.ref_low or at
        at = r.choice((mark, mark * (ref.BPS + band) // ref.BPS, mark * (ref.BPS + band) // ref.BPS + 1,
                       ref.ceil_div(mark * ref.BPS, ref.BPS + band), mark * ref.BPS // (ref.BPS + band) - 1, r.randint(1, 1 << 50)))
        at = max(1, min(ref.PRICE_LIMIT - 1, at))
        high = min(ref.PRICE_LIMIT - 1, r.choice((at, max(at, held.ref_high), max(at, held.ref_high * (ref.BPS + band) // ref.BPS + 1))))
        held = ref.publish(held, at, high, time)
        print(line("publish", at, high, time), "=", line(held.settled, held.ref_low, held.ref_high, held.ref_time))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--steps", type=int, default=20_000)
    parser.add_argument("--seed", type=int, default=1)
    options = parser.parse_args()
    test = ref.SelfTest(options.seed, resets=True)
    done = turn = 0
    prices = random.Random(~options.seed)
    while done < options.steps:
        if turn % test.EPISODE == 0:
            test.new_world()
            publications(prices)
            begin(test.w)
        turn += 1
        w, (name, args) = test.w, test.pick()
        if name in SKIPPED:
            continue
        try:
            test.w, reason = ref.OPERATIONS[name](w, *args), None
        except ref.Refused as refusal:
            reason = refusal.reason
        # An object that isn't there, or a number that no program could pass, isn't the kernel's to refuse.
        known = {"borrow": (2, w.pools), "deposit": (2, w.listings), "open_stake": (0, w.pools)}
        known |= {f"{verb}_{kind}": (0, getattr(w, kind + "s")) for verb in ("quote", "reset") for kind in ("listing", "pool")}
        at, there = known.get(name, (0, None))
        plain = [n for x in args for n in words(x)]
        if there is not None and args[at] >= len(there) or any(not 0 <= n < 1 << 64 for n in plain) or name == "tick" and reason:
            continue
        code = reason and ref.kernel_code(reason)
        print(line(name, *plain), "=", f"!{code}" if reason else line(*numbers(test.w)))
        done += 1


main()
