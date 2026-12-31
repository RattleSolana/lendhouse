#!/usr/bin/env python3
"""Independent executable reference ledger for docs/kernel.md, revision 12.

Written from revision 2 of the specification alone, and then changed with it, to be compared step by step with a formal
model that another party wrote from the same text.  Experimental: a reference for
differential testing, not evidence about any deployed program. A program around the kernel that has rules of its own
extends `World`, `OPERATIONS` and `SelfTest`.

* All quantities are exact integers.  Worlds are immutable: an operation
  ``op(world, ...)`` returns a new world, or raises ``Refused(reason)``.
* Left out: signers, users' own token balances, and u64/u128 overflow except where the specification gives a limit.
* When several refusals apply, which reason is raised is this file's choice: the
  specification gives no order.  Compare acceptance, not reasons.
* ``SPEC_QUESTIONS`` lists where the text is ambiguous, with the reading taken.

Self-test: ``python3 tests/cross_margin_reference.py --steps 20000 --seed 1``.
It exits with status 1 if a property of section 12 failed or, in a run of at least
20,000 steps, if some outcome was never reached.
"""

from __future__ import annotations

import argparse
import random
import sys
from collections import Counter
from dataclasses import dataclass, fields, replace
from fractions import Fraction
from math import ceil, floor

SPEC_QUESTIONS = [
    "Q2 (8) 'All refuse a zero amount': applies to a, s and limit; `least` may be 0.",
    "Q3 (8) borrow: 'a closed pool' covers the pool borrowed from and every pool owed already; "
    "it accrues all of them.",
    "Q4 (8) borrow: `owed_total + lost > debt_cap` and 'owes less than min_debt' are read after the borrow, "
    "the latter for the debt that is named.",
    "Q6 (8) repay never re-evaluates a flag; it only clears it with the last debt.",
    "Q7 (3) 'No number appears twice' is read about entries that aren't zero: a zero entry keeps its old number.",
    "Q8 (8) redeem of more shares than the stake has isn't in the table; it is refused.",
    "Q10 (8) liquidate: the flag and a write-off are settled at the same time, quotes and accrued indexes. "
    "Without debts left nothing is written off, and the flag is cleared.",
    "Q11 (12.1) `shares` is the stakes and 1,000 only after the first supply; before it, 0.",
    "Q12 (3) `cap` has no limit at creation; below 2^64 is assumed, as for any amount.",
    "Q13 (12.6) 'the price of one atom of the debt' is min(high, max_price) / PRICE_ONE, without the weight.",
]

BPS = 10_000
PRICE_ONE = 1 << 24
PRICE_LIMIT = 1 << 56
LOSS = 4  # how many times its `max_price` a debt's price may count where a loss is counted
ONE = 1 << 48
MAX_INDEX = 1 << 55
RATE_ONE = 10**12
MAX_RATE = 10**5
MAX_BOOK = 1 << 62
MAX_SHARES = 1 << 63
U64_MAX = (1 << 64) - 1
NOBODYS_SHARES = 1_000
SCALE = ONE * PRICE_ONE
HELD_ENTRIES, DEBT_ENTRIES = 8, 4
MAX_ASSETS = 64
MAX_RESERVE = 1 << 122
WIDE = 1 << 100

REASONS = (
    ZERO_AMOUNT := "zero amount",
    NO_SUCH := "no such object or entry",
    SLOT_TAKEN := "entry holds another asset",
    ELSEWHERE := "asset is in another entry",
    OVER_CAP := "total would pass cap",
    NOT_THERE := "more than is held",
    FLAGGED := "portfolio is flagged",
    CLOSED := "pool is closed",
    DEBT_PRICE := "price of a debt isn't fresh",
    ABOVE_LIMIT := "a debt trades above its pool's max_price",
    UNHEALTHY := "not healthy",
    NO_CASH := "more than cash",
    BELOW_MIN_DEBT := "below min_debt",
    OVER_DEBT_CAP := "debt_cap",
    NOTHING_OWED := "nothing is owed",
    CLEARS_NOTHING := "limit clears no share",
    NOT_LIQUIDATABLE := "not liquidatable",
    NAMED_PRICE := "a named price isn't fresh",
    BUYS_NOTHING := "buys no atom",
    BELOW_LEAST := "less than least",
    DEAD_POOL := "dead pool",
    SMALL_FIRST := "first supply too small",
    OVER_BOOK := "cash and debts above 2^62",
    OVER_SHARES := "shares above 2^63",
    MINTS_NOTHING := "mints no share",
    PAYS_NOTHING := "pays nothing",
    OVER_STAKE := "more shares than the stake has",
    NOT_INSOLVENT := "not insolvent",
    NOT_COVERED := "not covered",
    SAME_FLAG := "the flag is so already",
)
SETTINGS = "settings out of bounds, or a cap below what is there"
OVER_OUTFLOW = "more than the window lets go"


def kernel_code(reason: str) -> int | None:
    """The number of a reason in the kernel, or None if only a program has it. 130 is an overflow, which isn't here."""
    if reason in REASONS:
        return 100 + REASONS.index(reason)
    return {SETTINGS: 21, OVER_OUTFLOW: 131}.get(reason)


class Refused(Exception):
    """The operation is refused and changes nothing."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def refuse_if(condition: bool, reason: str) -> None:
    if condition:
        raise Refused(reason)


# ------------------------------------------------------------------ state ---
@dataclass(frozen=True, slots=True)
class Quote:
    formed: bool  # the account has the right owner, length and tag
    low: int
    high: int
    time: int
    settled: bool = True  # the price hasn't jumped lately


NO_QUOTE = Quote(False, 0, 0, 0, False)


@dataclass(frozen=True, slots=True)
class Track:
    """What a price record holds (section 6)"""
    band: int  # in basis points: what is further apart is a jump
    steady: int  # seconds without a jump that settle a price
    low: int = 0
    high: int = 0
    time: int = 0
    ref_low: int = 0
    ref_high: int = 0
    ref_time: int = 0
    settled: bool = False

    def quote(self) -> Quote:
        return Quote(True, self.low, self.high, self.time, self.settled)


def bad_policy(band: int, steady: int) -> bool:
    return not (100 <= band <= 10_000 and 0 <= steady <= 600)


def apart(a: int, b: int, band: int) -> bool:
    return max(a, b) * BPS > min(a, b) * (BPS + band)


def publish(a: Track, low: int, high: int, time: int) -> Track:
    """A quote that the kernel accepts: its time isn't in the future, nor before the last one's."""
    a = replace(a, low=low, high=high, time=time)
    jump = apart(low, a.ref_low, a.band) or apart(high, a.ref_high, a.band)
    if not jump and time - a.ref_time < a.steady:
        return a
    return replace(a, ref_low=low, ref_high=high, ref_time=time, settled=not jump or a.steady == 0)


@dataclass(frozen=True, slots=True)
class Listing:
    initial: int
    maintenance: int
    bonus: int
    least_bonus: int  # what is left of the bonus once the collateral can't pay for more
    max_price: int
    max_age: int
    expiry: int
    cap: int
    price: Quote = NO_QUOTE
    total: int = 0
    vault: int = 0


@dataclass(frozen=True, slots=True)
class Pool:
    weight: int
    max_price: int
    max_age: int
    expiry: int
    base: int
    kink: int
    slope_1: int
    slope_2: int
    debt_cap: int
    loss_limit: int
    min_debt: int
    last_time: int  # at creation: the time of creation
    cut: int = 0  # basis points of the interest that go to the reserve
    outflow: int = U64_MAX  # the most atoms by which a window may leave the pool with less cash
    window: int = 86_400  # in seconds; one starts at each multiple of it
    price: Quote = NO_QUOTE
    cash: int = 0
    performing: int = 0
    flagged: int = 0
    lost: int = 0
    reserve: int = 0  # atoms times ONE, of the cash and the debts, that pay losses first
    index: int = ONE
    shares: int = 0
    room: int = U64_MAX  # what may still go in the window of last_time; at creation: outflow
    vault: int = 0


@dataclass(frozen=True, slots=True)
class Entry:
    asset: int = 0
    amount: int = 0  # atoms of a listing, or debt shares of a pool


@dataclass(frozen=True, slots=True)
class Portfolio:
    held: tuple[Entry, ...] = (Entry(),) * HELD_ENTRIES
    debts: tuple[Entry, ...] = (Entry(),) * DEBT_ENTRIES
    flag: bool = False


@dataclass(frozen=True, slots=True)
class Stake:
    pool: int
    shares: int = 0


@dataclass(frozen=True, slots=True)
class World:
    listings: tuple[Listing, ...]
    pools: tuple[Pool, ...]
    portfolios: tuple[Portfolio, ...] = ()
    stakes: tuple[Stake, ...] = ()
    now: int = 0

    def lends(self, charged: bool) -> None:
        """A program can refuse here to lend, and to let go of the collateral of who owes: first of all, and then once more
        after the pools were charged. The kernel never does."""


LISTING_STATE = {"price", "total", "vault"}
POOL_STATE = {"price", "cash", "performing", "flagged", "lost", "index", "shares", "last_time", "vault", "reserve", "room"}
LISTING_SETTINGS = tuple(f.name for f in fields(Listing) if f.name not in LISTING_STATE)
POOL_SETTINGS = tuple(f.name for f in fields(Pool) if f.name not in POOL_STATE)


def bad_settings(world: World) -> list[str]:
    """The limits of section 3 that some listing or pool breaks."""
    bad = []

    def need(ok: bool, what: str) -> None:
        if not ok:
            bad.append(what)

    def price_settings(name, x):
        need(0 < x.max_price < PRICE_LIMIT, f"{name}: max_price")
        need(0 < x.max_age <= 604_800, f"{name}: max_age")
        need(x.max_age + 600 <= x.expiry <= 2_592_000, f"{name}: expiry")

    need(len(world.listings) <= MAX_ASSETS, "too many listings")
    need(len(world.pools) <= MAX_ASSETS, "too many pools")
    for k, l in enumerate(world.listings):
        name = f"listing {k}"
        need(0 < l.initial < l.maintenance <= 9_500, f"{name}: initial, maintenance")
        need(0 <= l.least_bonus <= l.bonus <= 2_000, f"{name}: bonus")
        need(l.maintenance * (BPS + l.bonus) <= BPS * BPS, f"{name}: maintenance with bonus")
        need(0 <= l.cap <= U64_MAX, f"{name}: cap")
        price_settings(name, l)
    for k, p in enumerate(world.pools):
        name = f"pool {k}"
        need(BPS <= p.weight <= 50_000, f"{name}: weight")
        need(0 < p.kink < BPS, f"{name}: kink")
        need(min(p.base, p.slope_1, p.slope_2) >= 0, f"{name}: curve")
        need(p.base + p.slope_1 + p.slope_2 <= MAX_RATE, f"{name}: rate")
        need(p.debt_cap <= 1 << 56, f"{name}: debt_cap")
        need(0 <= p.loss_limit <= p.debt_cap, f"{name}: loss_limit")
        need(0 < p.min_debt <= p.debt_cap, f"{name}: min_debt")
        need(0 <= p.cut <= 5_000, f"{name}: cut")
        need(0 < p.outflow <= U64_MAX, f"{name}: outflow")
        need(0 < p.window <= U64_MAX, f"{name}: window")
        price_settings(name, p)
    return bad


# -------------------------------------------------------------- arithmetic ---
def ceil_div(a: int, b: int) -> int:
    return -(-a // b)


def owed(shares: int, index: int) -> int:
    return ceil_div(shares * index, ONE)


def owed_total(p: Pool) -> int:
    return owed(p.performing + p.flagged, p.index)


def rate(p: Pool) -> int:
    debt = owed_total(p)
    utilization = BPS * debt // (p.cash + debt) if p.cash + debt else 0
    if utilization <= p.kink:
        return p.base + p.slope_1 * utilization // p.kink
    return p.base + p.slope_1 + p.slope_2 * (utilization - p.kink) // (BPS - p.kink)


def accrue(p: Pool, now: int) -> Pool:
    if now == p.last_time:
        return p
    index = min(MAX_INDEX, p.index + p.index * rate(p) * (now - p.last_time) // RATE_ONE)
    kept = p.performing * (index - p.index) // BPS * p.cut
    room = p.room if now // p.window == p.last_time // p.window else p.outflow
    return replace(p, index=index, reserve=min(MAX_RESERVE, p.reserve + kept), last_time=now, room=room)


def cash_in(p: Pool, a: int) -> Pool:
    """What comes in may go again in the same window."""
    return replace(p, cash=p.cash + a, vault=p.vault + a, room=min(U64_MAX, p.room + a))


def cash_out(p: Pool, a: int) -> Pool:
    refuse_if(a > p.cash, NO_CASH)
    refuse_if(a > p.room, OVER_OUTFLOW)
    return replace(p, cash=p.cash - a, vault=p.vault - a, room=p.room - a)


def entry_value(p: Pool) -> int:
    return p.cash * ONE + (p.performing + p.flagged) * p.index - p.reserve


def exit_value(p: Pool) -> int:
    """The reserve covers the flagged debts as far as it goes, and the rest of it is nobody's."""
    return p.cash * ONE + p.performing * p.index - max(0, p.reserve - p.flagged * p.index)


def closed(p: Pool) -> bool:
    return p.lost + owed(p.flagged, p.index) > p.loss_limit


def payment(shares: int, index: int, limit: int) -> tuple[int, int]:
    """(shares cleared, atoms paid) of a payment with a limit."""
    refuse_if(limit <= 0, ZERO_AMOUNT)
    if limit < owed(shares, index):
        shares = limit * ONE // index
        refuse_if(shares == 0, CLEARS_NOTHING)
    return shares, owed(shares, index)


# ------------------------------------------------------------------ prices ---
FRESH, STALE, EXPIRED = "fresh", "stale", "expired"
ONLY_FRESH, LAST_KNOWN = (FRESH,), (FRESH, STALE)


def price_state(x: Listing | Pool, now: int) -> str:
    q = x.price
    if not q.formed or q.time > now or not 0 < q.low <= q.high < PRICE_LIMIT:
        return EXPIRED
    age = now - q.time
    if age > x.expiry:
        return EXPIRED
    return FRESH if age <= x.max_age and q.settled else STALE


def collateral_price(l: Listing) -> int:
    return min(l.price.low, l.max_price)


def debt_price(p: Pool) -> int:
    return min(p.price.high, p.max_price)


# ------------------------------------------------------------------ health ---
def live(entries: tuple[Entry, ...]) -> list[Entry]:
    return [e for e in entries if e.amount]


def values(w: World, pf: Portfolio, trusted: tuple[str, ...]) -> list[tuple[Listing, int]]:
    """value(c) of each collateral.  A price in a state that isn't `trusted` counts as 0."""
    out = []
    for e in live(pf.held):
        l = w.listings[e.asset]
        state = price_state(l, w.now)
        price = collateral_price(l) if state in trusted else 0
        out.append((l, e.amount * price // PRICE_ONE))
    return out


def costs(w: World, pf: Portfolio) -> list[tuple[Pool, int]]:
    """cost(d) of each debt: 0 if its price has expired."""
    out = []
    for e in live(pf.debts):
        p = w.pools[e.asset]
        price = debt_price(p) if price_state(p, w.now) != EXPIRED else 0
        out.append((p, ceil_div(owed(e.amount, p.index) * price, PRICE_ONE)))
    return out


def is_healthy(w: World, pf: Portfolio) -> bool:
    """`healthy`, where a price that isn't fresh means no instead of a refusal."""
    try:
        return healthy(w, pf)
    except Refused:
        return False


def healthy(w: World, pf: Portfolio) -> bool:
    burden = 0
    debts = live(pf.debts)
    if not debts:
        return True
    for e in debts:
        p = w.pools[e.asset]
        refuse_if(price_state(p, w.now) != FRESH, DEBT_PRICE)
        refuse_if(p.price.high > p.max_price, ABOVE_LIMIT)
        cost = ceil_div((owed(e.amount, p.index) + 1) * debt_price(p), PRICE_ONE)
        burden += ceil_div(cost * p.weight, BPS)
    return burden < sum(v * l.initial // BPS for l, v in values(w, pf, ONLY_FRESH))


def whole_costs(w: World, pf: Portfolio) -> list[tuple[Pool, int]]:
    """What the debts cost by the last quotes, however old they are and also beyond `max_price`, so that neither an oracle
    that stops nor a price above its limit can hide a loss. But only up to `LOSS` times that limit."""
    out = []
    for e in live(pf.debts):
        p = w.pools[e.asset]
        price = p.price.high if p.price.formed and 0 < p.price.low <= p.price.high < PRICE_LIMIT else 0
        out.append((p, ceil_div(owed(e.amount, p.index) * min(price, LOSS * p.max_price), PRICE_ONE)))
    return out


def whole_cost(w: World, pf: Portfolio) -> int:
    return sum(cost for _, cost in whole_costs(w, pf))


def least_proceeds(w: World, pf: Portfolio) -> int:
    """What liquidators would pay for all of the collateral if they got no more than the least bonus."""
    return sum(v * BPS // (BPS + l.least_bonus) for l, v in values(w, pf, LAST_KNOWN))


def bonus_for(w: World, pf: Portfolio, l: Listing) -> int:
    """The bonus on a payment. Whoever isn't liquidatable pays none, and of an insolvent portfolio it is at most what the
    collateral is worth beyond the debts, so that lenders don't pay for it, but never below the least one."""
    if not liquidatable(w, pf):
        return 0
    if not insolvent(w, pf):
        return l.bonus
    spared = (BPS + l.least_bonus) * least_proceeds(w, pf) // whole_cost(w, pf) - BPS
    return min(l.bonus, max(l.least_bonus, spared))


def covered(w: World, pf: Portfolio) -> bool:
    """What clears a flag: maintenance, by fresh prices alone, and by the whole ones of the debts."""
    if any(price_state(w.pools[k], w.now) != FRESH for k in pools_owed(pf)):
        return False
    burden = sum(ceil_div(cost * p.weight, BPS) for p, cost in whole_costs(w, pf))
    return burden <= sum(v * l.maintenance // BPS for l, v in values(w, pf, ONLY_FRESH))


def shortfall(w: World, pf: Portfolio) -> int:
    """burden - credit(maintenance), as `liquidatable` reads them."""
    burden = sum(ceil_div(cost * p.weight, BPS) for p, cost in costs(w, pf))
    return burden - sum(v * l.maintenance // BPS for l, v in values(w, pf, LAST_KNOWN))


def liquidatable(w: World, pf: Portfolio) -> bool:
    return shortfall(w, pf) > 0


def may_liquidate(w: World, pf: Portfolio) -> bool:
    """Liquidatable, or flagged and not covered, so that no flag is stuck"""
    return liquidatable(w, pf) or pf.flag and not covered(w, pf)


def insolvent(w: World, pf: Portfolio) -> bool:
    recoverable = sum(v * BPS // (BPS + l.bonus) for l, v in values(w, pf, LAST_KNOWN))
    return recoverable < whole_cost(w, pf)


def short(w: World, pf: Portfolio) -> bool:
    """What sets a flag when somebody asks: insolvent also if the collateral counts by the same measure as the debts, by
    its last quote and up to `LOSS` times its limit. But where some debt has a fresh price, collateral without one counts
    as it does elsewhere."""
    live_debt = any(price_state(w.pools[k], w.now) == FRESH for k in pools_owed(pf))
    recoverable = 0
    for e in live(pf.held):
        l = w.listings[e.asset]
        state = price_state(l, w.now)
        if live_debt and state != FRESH:
            price = 0 if state == EXPIRED else min(l.price.low, l.max_price)
        else:
            sane = l.price.formed and 0 < l.price.low <= l.price.high < PRICE_LIMIT
            price = min(l.price.low, LOSS * l.max_price) if sane else 0
        recoverable += e.amount * price // PRICE_ONE * BPS // (BPS + l.bonus)
    return recoverable < whole_cost(w, pf)


# ----------------------------------------------------------------- helpers ---
def put(items: tuple, k: int, item) -> tuple:
    return items[:k] + (item,) + items[k + 1:]


def get(items: tuple, k: int):
    refuse_if(not 0 <= k < len(items), NO_SUCH)
    return items[k]


def with_listing(w: World, k: int, l: Listing) -> World:
    return replace(w, listings=put(w.listings, k, l))


def with_pool(w: World, k: int, p: Pool) -> World:
    return replace(w, pools=put(w.pools, k, p))


def with_portfolio(w: World, k: int, pf: Portfolio) -> World:
    return replace(w, portfolios=put(w.portfolios, k, pf))


def accrue_pools(w: World, numbers) -> World:
    for k in numbers:
        w = with_pool(w, k, accrue(w.pools[k], w.now))
    return w


def pools_owed(pf: Portfolio) -> set[int]:
    return {e.asset for e in live(pf.debts)}


def add_entry(entries: tuple[Entry, ...], slot: int, asset: int, amount: int) -> tuple[Entry, ...]:
    old = get(entries, slot)
    refuse_if(old.amount != 0 and old.asset != asset, SLOT_TAKEN)
    refuse_if(any(e.amount and e.asset == asset for i, e in enumerate(entries) if i != slot), ELSEWHERE)
    return put(entries, slot, Entry(asset, old.amount + amount))


def take_entry(entries: tuple[Entry, ...], slot: int, amount: int) -> tuple[Entry, ...]:
    old = entries[slot]
    return put(entries, slot, Entry(old.asset, old.amount - amount))


def move_debt(p: Pool, flag: bool, shares: int) -> Pool:
    """Add debt shares (or remove, if negative) of a portfolio with this flag."""
    if flag:
        return replace(p, flagged=p.flagged + shares)
    return replace(p, performing=p.performing + shares)


def pay_debt(w: World, portfolio: int, slot: int, limit: int) -> tuple[World, int, int]:
    """A payment for one debt whose pool has accrued: (world, atoms paid, atoms still owed)."""
    pf = w.portfolios[portfolio]
    debt = pf.debts[slot]
    p = w.pools[debt.asset]
    cleared, paid = payment(debt.amount, p.index, limit)
    p = move_debt(cash_in(p, paid), pf.flag, -cleared)
    pf = replace(pf, debts=take_entry(pf.debts, slot, cleared))
    w = with_portfolio(with_pool(w, debt.asset, p), portfolio, pf)
    return w, paid, owed(debt.amount - cleared, p.index)


def set_flag(w: World, portfolio: int, flag: bool) -> World:
    pf = w.portfolios[portfolio]
    if pf.flag != flag:
        for e in live(pf.debts):
            p = move_debt(move_debt(w.pools[e.asset], pf.flag, -e.amount), flag, e.amount)
            w = with_pool(w, e.asset, p)
        w = with_portfolio(w, portfolio, replace(pf, flag=flag))
    return w


# -------------------------------------------------------------- operations ---
def open_portfolio(w: World) -> World:
    return replace(w, portfolios=w.portfolios + (Portfolio(),))


def open_stake(w: World, pool: int) -> World:
    get(w.pools, pool)
    return replace(w, stakes=w.stakes + (Stake(pool),))


def supply(w: World, stake: int, a: int, least: int) -> World:
    st = get(w.stakes, stake)
    refuse_if(a <= 0, ZERO_AMOUNT)
    p = accrue(w.pools[st.pool], w.now)
    refuse_if(closed(p), CLOSED)
    if p.shares == 0:
        refuse_if(a <= NOBODYS_SHARES, SMALL_FIRST)
        minted, received = a, a - NOBODYS_SHARES
    else:
        refuse_if(entry_value(p) == 0, DEAD_POOL)
        minted = received = a * p.shares // ceil_div(entry_value(p), ONE)
    refuse_if(received == 0, MINTS_NOTHING)
    refuse_if(received < least, BELOW_LEAST)
    p = replace(cash_in(p, a), shares=p.shares + minted)
    refuse_if(ceil_div(p.cash * ONE + (p.performing + p.flagged) * p.index, ONE) > MAX_BOOK, OVER_BOOK)
    refuse_if(p.shares > MAX_SHARES, OVER_SHARES)
    w = with_pool(w, st.pool, p)
    return replace(w, stakes=put(w.stakes, stake, replace(st, shares=st.shares + received)))


def redeem(w: World, stake: int, s: int, least: int) -> World:
    st = get(w.stakes, stake)
    refuse_if(s <= 0, ZERO_AMOUNT)
    refuse_if(s > st.shares, OVER_STAKE)
    p = accrue(w.pools[st.pool], w.now)
    paid = s * (exit_value(p) // ONE) // p.shares
    refuse_if(paid == 0, PAYS_NOTHING)
    refuse_if(paid < least, BELOW_LEAST)
    p = replace(cash_out(p, paid), shares=p.shares - s)
    w = with_pool(w, st.pool, p)
    return replace(w, stakes=put(w.stakes, stake, replace(st, shares=st.shares - s)))


def deposit(w: World, portfolio: int, slot: int, listing: int, a: int) -> World:
    pf, l = get(w.portfolios, portfolio), get(w.listings, listing)
    refuse_if(a <= 0, ZERO_AMOUNT)
    pf = replace(pf, held=add_entry(pf.held, slot, listing, a))
    refuse_if(l.total + a > l.cap, OVER_CAP)
    w = with_listing(w, listing, replace(l, total=l.total + a, vault=l.vault + a))
    return with_portfolio(w, portfolio, pf)


def take_collateral(w: World, portfolio: int, slot: int, a: int) -> World:
    pf = w.portfolios[portfolio]
    k = pf.held[slot].asset
    l = w.listings[k]
    w = with_listing(w, k, replace(l, total=l.total - a, vault=l.vault - a))
    return with_portfolio(w, portfolio, replace(pf, held=take_entry(pf.held, slot, a)))


def withdraw(w: World, portfolio: int, slot: int, a: int) -> World:
    pf = get(w.portfolios, portfolio)
    if pools_owed(pf):
        w.lends(charged=False)
    entry = get(pf.held, slot)
    refuse_if(a <= 0, ZERO_AMOUNT)
    refuse_if(a > entry.amount, NOT_THERE)
    numbers = pools_owed(pf)
    w = take_collateral(accrue_pools(w, numbers), portfolio, slot, a)
    if numbers:
        refuse_if(pf.flag, FLAGGED)
        refuse_if(any(closed(w.pools[k]) for k in numbers), CLOSED)
        w.lends(charged=True)
        refuse_if(not healthy(w, w.portfolios[portfolio]), UNHEALTHY)
    return w


def borrow(w: World, portfolio: int, slot: int, pool: int, a: int) -> World:
    w.lends(charged=False)
    pf = get(w.portfolios, portfolio)
    get(w.pools, pool)
    refuse_if(a <= 0, ZERO_AMOUNT)
    refuse_if(pf.flag, FLAGGED)
    numbers = pools_owed(pf) | {pool}
    w = accrue_pools(w, numbers)
    refuse_if(any(closed(w.pools[k]) for k in numbers), CLOSED)
    w.lends(charged=True)
    p = w.pools[pool]
    paid = cash_out(p, a)
    new = ceil_div(a * ONE, p.index)
    pf = replace(pf, debts=add_entry(pf.debts, slot, pool, new))
    p = replace(paid, performing=p.performing + new)
    refuse_if(owed(pf.debts[slot].amount, p.index) < p.min_debt, BELOW_MIN_DEBT)
    refuse_if(owed_total(p) + p.lost > p.debt_cap, OVER_DEBT_CAP)
    w = with_portfolio(with_pool(w, pool, p), portfolio, pf)
    refuse_if(not healthy(w, pf), UNHEALTHY)
    return w


def repay(w: World, portfolio: int, slot: int, limit: int) -> World:
    pf = get(w.portfolios, portfolio)
    debt = get(pf.debts, slot)
    refuse_if(limit <= 0, ZERO_AMOUNT)
    refuse_if(debt.amount == 0, NOTHING_OWED)
    w, _, left = pay_debt(accrue_pools(w, [debt.asset]), portfolio, slot, limit)
    refuse_if(0 < left < w.pools[debt.asset].min_debt, BELOW_MIN_DEBT)
    if not live(w.portfolios[portfolio].debts):
        w = set_flag(w, portfolio, False)
    return w


def bought(p: Pool, l: Listing, paid: int, bonus: int) -> int:
    """The atoms of collateral that a payment is worth, with the bonus. Collateral is sold for its whole price, also where
    it counts for less."""
    return paid * debt_price(p) // PRICE_ONE * (BPS + bonus) // BPS * PRICE_ONE // l.price.low


def enough(w: World, pf: Portfolio, debt: Entry, held: Entry) -> int | None:
    """The most that a liquidation may pay, as it brings the portfolio back to health, or None if there is no limit."""
    p, l = w.pools[debt.asset], w.listings[held.asset]
    if not liquidatable(w, pf) or insolvent(w, pf):
        return None
    burden = sum(ceil_div(cost * q.weight, BPS) for q, cost in costs(w, pf))
    missing = burden - sum(v * m.initial // BPS for m, v in values(w, pf, LAST_KNOWN))
    if missing >= WIDE:
        return None
    # Collateral that is sold for more than it counts for takes less credit away.
    sold = ceil_div(l.initial * (BPS + l.bonus) * collateral_price(l), l.price.low)
    worth = ceil_div(missing * BPS * BPS, p.weight * BPS - sold)
    due = owed(debt.amount, p.index)
    if worth >= ceil_div(due * debt_price(p), PRICE_ONE):
        return None
    atoms = ceil_div(worth * PRICE_ONE, debt_price(p))
    shares = atoms * ONE // p.index
    if atoms + p.min_debt > due or not 0 < bought(p, l, owed(shares, p.index), l.bonus) < held.amount:
        return None
    return atoms


def liquidate_unsettled(w: World, portfolio: int, debt_slot: int, held_slot: int, limit: int, least: int) -> World:
    """The payment and the collateral for it, before the write-off or the flag."""
    pf = get(w.portfolios, portfolio)
    debt, held = get(pf.debts, debt_slot), get(pf.held, held_slot)
    refuse_if(limit <= 0, ZERO_AMOUNT)
    refuse_if(debt.amount == 0, NOTHING_OWED)
    refuse_if(held.amount == 0, NOT_THERE)
    w = accrue_pools(w, pools_owed(pf))
    refuse_if(not may_liquidate(w, pf), NOT_LIQUIDATABLE)
    l, p = w.listings[held.asset], w.pools[debt.asset]
    refuse_if(price_state(l, w.now) != FRESH or price_state(p, w.now) != FRESH, NAMED_PRICE)
    most = enough(w, pf, debt, held)
    bonus = bonus_for(w, pf, l)
    w, paid, left = pay_debt(w, portfolio, debt_slot, limit if most is None else min(limit, most))
    # The last debt of a flagged portfolio buys at least an atom.
    last = pf.flag and not live(w.portfolios[portfolio].debts)
    taken = min(held.amount, max(bought(p, l, paid, bonus), int(last)))
    refuse_if(taken == 0, BUYS_NOTHING)
    refuse_if(taken * limit < least * paid, BELOW_LEAST)
    refuse_if(0 < left < p.min_debt and taken < held.amount, BELOW_MIN_DEBT)
    return take_collateral(w, portfolio, held_slot, taken)


def settle(w: World, portfolio: int) -> World:
    pf = w.portfolios[portfolio]
    if live(pf.held):
        return set_flag(w, portfolio, insolvent(w, pf) or bool(live(pf.debts)) and pf.flag and not covered(w, pf))
    for e in live(pf.debts):
        p = w.pools[e.asset]
        loss = owed(e.amount, p.index)
        p = replace(p, lost=min(U64_MAX, p.lost + loss), reserve=max(0, p.reserve - e.amount * p.index))
        w = with_pool(w, e.asset, move_debt(p, pf.flag, -e.amount))
    debts = tuple(Entry(e.asset, 0) for e in pf.debts)
    return with_portfolio(w, portfolio, replace(pf, debts=debts, flag=False))


def liquidate(w: World, portfolio: int, debt_slot: int, held_slot: int, limit: int, least: int) -> World:
    return settle(liquidate_unsettled(w, portfolio, debt_slot, held_slot, limit, least), portfolio)


def mark(w: World, portfolio: int, flag: bool) -> World:
    """`flag` (True) or `unflag` (False)."""
    pf = get(w.portfolios, portfolio)
    w = accrue_pools(w, pools_owed(pf))
    refuse_if(pf.flag == flag, SAME_FLAG)
    if flag:
        refuse_if(not short(w, pf), NOT_INSOLVENT)
    else:
        refuse_if(not covered(w, pf), NOT_COVERED)
    return set_flag(w, portfolio, flag)


# ------------------------------------------------------------- environment ---
def quote_listing(w: World, k: int, quote: Quote) -> World:
    return with_listing(w, k, replace(get(w.listings, k), price=quote))


def quote_pool(w: World, k: int, quote: Quote) -> World:
    return with_pool(w, k, replace(get(w.pools, k), price=quote))


def donate_listing(w: World, k: int, a: int) -> World:
    """Someone sends tokens straight to the vault."""
    l = get(w.listings, k)
    refuse_if(a <= 0, ZERO_AMOUNT)
    return with_listing(w, k, replace(l, vault=l.vault + a))


def donate_pool(w: World, k: int, a: int) -> World:
    p = get(w.pools, k)
    refuse_if(a <= 0, ZERO_AMOUNT)
    return with_pool(w, k, replace(p, vault=p.vault + a))


def tick(w: World, t: int) -> World:
    """`t` seconds pass."""
    refuse_if(t <= 0, ZERO_AMOUNT)
    return replace(w, now=w.now + t)


# ---------------------------------------------------------------- settings ---
# For a program that lets them change.
def reset_listing(w: World, k: int, new: Listing) -> World:
    """The listing gets the settings of `new`."""
    l = get(w.listings, k)
    l = replace(l, **{name: getattr(new, name) for name in LISTING_SETTINGS})
    refuse_if(bool(bad_settings(World((l,), ()))) or l.total > l.cap, SETTINGS)
    return with_listing(w, k, l)


def reset_pool(w: World, k: int, new: Pool) -> World:
    """The pool gets the settings of `new`, once it was charged interest until now at the old rate. No more may go in
    this window than before."""
    p = accrue(get(w.pools, k), w.now)
    p = replace(p, room=min(p.room, new.outflow), **{name: getattr(new, name) for name in POOL_SETTINGS})
    refuse_if(bool(bad_settings(World((), (p,)))) or p.performing + p.flagged > p.debt_cap, SETTINGS)
    return with_pool(w, k, p)


RESETS = ("reset_listing", "reset_pool")
OPERATIONS = {f.__name__: f for f in (
    open_portfolio, open_stake, supply, redeem, deposit, withdraw, borrow, repay, liquidate, mark,
    quote_listing, quote_pool, donate_listing, donate_pool, tick, reset_listing, reset_pool)}


# ------------------------------------------------- properties of section 12 ---
class PropertyFailed(AssertionError):
    pass


def hold(condition: bool, what: str) -> None:
    if not condition:
        raise PropertyFailed(what)


def check(w: World) -> None:
    """Properties 1 and 4, as far as they are about one state."""
    for k, l in enumerate(w.listings):
        total = sum(e.amount for pf in w.portfolios for e in pf.held if e.asset == k)
        hold(l.total == total, f"1: total of listing {k}")
        hold(l.vault >= l.total, f"1: vault of listing {k}")
    for k, p in enumerate(w.pools):
        for flag, booked in ((False, p.performing), (True, p.flagged)):
            debt = sum(e.amount for pf in w.portfolios if pf.flag == flag for e in pf.debts if e.asset == k)
            hold(booked == debt, f"1: debt shares of pool {k}, flag {flag}")
        staked = sum(s.shares for s in w.stakes if s.pool == k)
        hold(p.shares == staked + NOBODYS_SHARES or p.shares == staked == 0, f"1: shares of pool {k}")
        hold(p.vault >= p.cash >= 0, f"1: vault of pool {k}")
        hold(0 <= p.reserve <= p.cash * ONE + (p.performing + p.flagged) * p.index, f"12: reserve of pool {k}")
        hold(0 <= exit_value(p) <= entry_value(p), f"12: values of pool {k}")
    for k, pf in enumerate(w.portfolios):
        for entries in (pf.held, pf.debts):
            numbers = [e.asset for e in entries if e.amount]
            hold(len(numbers) == len(set(numbers)), f"3: portfolio {k} has a number twice")
            hold(all(e.amount >= 0 for e in entries), f"1: portfolio {k} has a negative entry")
        has_debt = any(e.amount for e in pf.debts)
        hold(not has_debt or any(e.amount for e in pf.held), f"4: portfolio {k} has debts and no collateral")
        hold(has_debt or not pf.flag, f"8: portfolio {k} has a flag and no debts")


def exact_sums(w: World, pf: Portfolio, weight: str, spare: int) -> tuple[int, int] | None:
    """The burden and the credit at fresh prices, straight from section 7 with rationals.  None if
    the price of a debt isn't fresh."""
    burden = credit = 0
    for e in live(pf.debts):
        p = w.pools[e.asset]
        q = p.price
        if not (q.formed and q.settled and 0 < q.low <= q.high < PRICE_LIMIT and 0 <= w.now - q.time <= p.max_age):
            return None
        atoms = ceil(Fraction(e.amount * p.index, ONE)) + spare
        cost = ceil(Fraction(atoms * min(q.high, 4 * p.max_price), PRICE_ONE))
        burden += ceil(Fraction(cost * p.weight, BPS))
    for e in live(pf.held):
        l = w.listings[e.asset]
        q = l.price
        if q.formed and q.settled and 0 < q.low <= q.high < PRICE_LIMIT and 0 <= w.now - q.time <= l.max_age:
            value = floor(Fraction(e.amount * min(q.low, l.max_price), PRICE_ONE))
            credit += floor(Fraction(value * getattr(l, weight), BPS))
    return burden, credit


def exact_healthy(w: World, pf: Portfolio) -> bool:
    if any(w.pools[k].price.high > w.pools[k].max_price for k in pools_owed(pf)):
        return False
    sums = exact_sums(w, pf, "initial", 1)
    return sums is not None and sums[0] < sums[1]


def exact_covered(w: World, pf: Portfolio) -> bool:
    sums = exact_sums(w, pf, "maintenance", 0)
    return sums is not None and sums[0] <= sums[1]


def check_health(w: World) -> None:
    """The second half of property 2, and the exposure limit of property 5."""
    credit = [0] * len(w.listings)
    for k, pf in enumerate(w.portfolios):
        ok = is_healthy(w, pf)
        hold(not ok or not liquidatable(w, pf), f"2: portfolio {k} is healthy and liquidatable")
        hold(not covered(w, pf) or not may_liquidate(w, pf), f"2: portfolio {k} is covered and may be liquidated")
        hold(not pf.flag or covered(w, pf) or may_liquidate(w, pf), f"2: the flag of portfolio {k} is stuck")
        for e, (l, v) in zip(live(pf.held), values(w, pf, ONLY_FRESH)):
            credit[e.asset] += v * l.initial // BPS
    for k, l in enumerate(w.listings):
        hold(credit[k] * PRICE_ONE * BPS <= l.cap * l.max_price * l.initial, f"5: exposure limit of listing {k}")


def touched(w: World, name: str, args: tuple) -> dict[str, set[int]]:
    """The objects that an operation may change (property 5)."""
    may = dict(listings=set(), pools=set(), portfolios=set(), stakes=set())
    if name in ("supply", "redeem"):
        may["stakes"], may["pools"] = {args[0]}, {w.stakes[args[0]].pool}
    elif name in ("quote_listing", "donate_listing", "reset_listing"):
        may["listings"] = {args[0]}
    elif name in ("quote_pool", "donate_pool", "reset_pool"):
        may["pools"] = {args[0]}
    elif name in ("deposit", "withdraw", "borrow", "repay", "liquidate", "mark"):
        pf = w.portfolios[args[0]]
        may["portfolios"] = {args[0]}
        if name == "deposit":
            may["listings"] = {args[2]}
        elif name == "repay":
            may["pools"] = {pf.debts[args[1]].asset}
        else:
            may["pools"] = pools_owed(pf)
        if name == "withdraw":
            may["listings"] = {pf.held[args[1]].asset}
        elif name == "borrow":
            may["pools"] |= {args[2]}
        elif name == "liquidate":
            may["listings"] = {pf.held[args[2]].asset}
    return may


def check_step(old: World, name: str, args: tuple, new: World) -> None:
    """Properties 2 to 7, as far as they are about one successful step."""
    for kind, may in touched(old, name, args).items():
        before, after = getattr(old, kind), getattr(new, kind)
        for k, x in enumerate(before):
            hold(k in may or after[k] == x, f"5: {name} changes {kind} {k}")
    for before, after, names in ((old.listings, new.listings, LISTING_SETTINGS), (old.pools, new.pools, POOL_SETTINGS)):
        for a, b in zip(before, after):
            hold(name in RESETS or a is b or all(getattr(a, n) == getattr(b, n) for n in names), f"7: {name} changes a setting")
    if not name.startswith("donate"):
        for a, b in zip(old.listings, new.listings):
            hold(a.vault - a.total == b.vault - b.total, f"1: {name} moves donated collateral")
        for a, b in zip(old.pools, new.pools):
            hold(a.vault - a.cash == b.vault - b.cash, f"1: {name} moves donated cash")

    written_off, newly_flagged = {}, set()
    if name in ("liquidate", "mark"):
        before, after = old.portfolios[args[0]], new.portfolios[args[0]]
        hold(not before.flag or after.flag or not pools_owed(after) or exact_covered(new, after),
             f"5: {name} clears the flag of a portfolio that isn't covered")
        if after.flag and not before.flag:
            newly_flagged = pools_owed(after)
    if name == "liquidate":
        written_off = check_liquidation(old, args, new)
    for k, (a, b) in enumerate(zip(old.pools, new.pools)):
        if a is b or not a.shares:
            continue
        hold(b.index >= a.index, f"4: {name} lowers the index of pool {k}")
        hold(k in written_off or entry_value(b) * a.shares >= entry_value(a) * b.shares,
             f"3: {name} lowers entry / shares of pool {k}")
        hold(k in written_off or k in newly_flagged or exit_value(b) * a.shares >= exit_value(a) * b.shares,
             f"3: {name} lowers exit / shares of pool {k}")
        hold(k in written_off or a.lost == b.lost, f"4: {name} changes lost of pool {k}")
        hold(k in written_off or b.reserve >= a.reserve, f"12: {name} lowers the reserve of pool {k}")
        if k not in written_off:
            paid = Fraction(a.performing * (b.index - a.index), ONE)
            less = paid * a.cut * ONE - (b.reserve - a.reserve) * BPS
            hold(0 <= less <= a.cut * BPS, f"12: {name} doesn't take the cut in pool {k}")

    if name == "supply":
        hold(not closed(new.pools[old.stakes[args[0]].pool]), "5: supply to a closed pool")
    if name in ("borrow", "withdraw"):
        pf = new.portfolios[args[0]]
        owes = pools_owed(pf)
        hold(not owes or exact_healthy(new, pf), f"2: not healthy after {name}")
        hold(not any(closed(new.pools[k]) for k in owes), f"5: {name} with a closed pool")
        named = args[2] if name == "borrow" else None
        hold(all(new.pools[k] == accrue(old.pools[k], old.now) for k in owes if k != named),
             f"5: {name} changes more than the index of another pool")


def check_enough(start: World, args: tuple, middle: World) -> None:
    """Property 14: a portfolio that isn't insolvent pays no more than what brings it back to health, or all of a debt
    or of a collateral if less won't do.  And who isn't liquidatable loses no bonus."""
    number, debt_slot, held_slot = args[:3]
    before, after = start.portfolios[number], middle.portfolios[number]
    p, l = start.pools[before.debts[debt_slot].asset], start.listings[before.held[held_slot].asset]
    if not liquidatable(start, before):
        paid = start.pools[before.debts[debt_slot].asset].cash
        paid = middle.pools[before.debts[debt_slot].asset].cash - paid
        taken = before.held[held_slot].amount - after.held[held_slot].amount
        hold(taken * l.price.low <= paid * debt_price(p) or taken == 1 and before.flag and not live(after.debts),
             "14: a bonus from a portfolio that isn't liquidatable")
    if least_proceeds(start, before) >= whole_cost(start, before):
        short = whole_cost(middle, after) - least_proceeds(middle, after)
        atom = ceil_div(p.price.high, PRICE_ONE)
        hold(short <= atom + 2 * (HELD_ENTRIES + DEBT_ENTRIES), f"15: a bonus costs the lenders {short}, one atom is {atom}")
    most = enough_for(start, *args[:3])
    if most is None:
        return

    def spare(w: World, pf: Portfolio) -> int:
        return (sum(v * m.initial // BPS for m, v in values(w, pf, LAST_KNOWN))
                - sum(ceil_div(cost * q.weight, BPS) for q, cost in costs(w, pf)))

    # One atom of the debt more than needed, and what rounding the sums can do.
    slack = ceil_div((ceil_div(p.index, ONE) + 1) * debt_price(p), PRICE_ONE) * p.weight // BPS + 2 * (HELD_ENTRIES + DEBT_ENTRIES)
    # What the credit falls by for each unit that is paid is rounded up to the next 10^-8.
    slack += ceil_div(most * debt_price(p), PRICE_ONE * BPS * BPS)
    hold(spare(middle, after) <= slack + ceil_div(collateral_price(l), PRICE_ONE), f"14: a liquidation goes {spare(middle, after)} beyond health")


def check_liquidation(old: World, args: tuple, new: World) -> dict[int, int]:
    """Properties 4 and 6 for one liquidation; returns the shares written off by pool."""
    number, debt_slot = args[:2]
    start = accrue_pools(old, pools_owed(old.portfolios[number]))
    middle = liquidate_unsettled(old, *args)
    pf = middle.portfolios[number]
    written_off = {} if live(pf.held) else {e.asset: e.amount for e in live(pf.debts)}
    for k, (a, b) in enumerate(zip(middle.pools, new.pools)):
        gone = written_off.get(k, 0)
        spent = min(a.reserve, gone * a.index)
        hold(b.reserve == a.reserve - spent, f"12: reserve of pool {k} at a write-off")
        hold(entry_value(a) - entry_value(b) == gone * a.index - spent, f"4: entry value of pool {k} at a write-off")
        hold(b.lost - a.lost == owed(gone, a.index), f"4: lost of pool {k} at a write-off")
    check_enough(start, args, middle)
    rise = shortfall(middle, pf) - shortfall(start, start.portfolios[number])
    atom = ceil_div(debt_price(old.pools[pf.debts[debt_slot].asset]), PRICE_ONE)
    if live(pf.debts):
        hold(rise <= atom, f"6: liquidation raises burden - credit by {rise}, one atom is {atom}")
        return written_off
    slot = args[2]
    was, now = start.portfolios[number].held[slot], pf.held[slot]
    l = start.listings[was.asset]
    worth = floor(Fraction(floor(Fraction((was.amount - now.amount) * collateral_price(l), PRICE_ONE)) * l.maintenance, BPS))
    burden = sum(ceil_div(cost * q.weight, BPS) for q, cost in whole_costs(start, start.portfolios[number]))
    hold(worth <= burden, f"6: {worth} is taken for a last debt of {burden}")
    hold(rise <= atom or pf.flag and was.amount - now.amount == 1, f"6: the last debt raises burden - credit by {rise}")
    return written_off


def measures(w: World, bad: tuple[frozenset, frozenset], pool: int) -> tuple[int, int, int]:
    """What is hidden, what `pool` has lost and may lose, and what the bad assets count for: section 10.

    `bad` has the numbers of the listings and of the pools whose prices may lie. In quote units times SCALE, all with
    interest up to now, and an expired price as nothing, as in `insolvent`. The model has the same in `lendhouse.Losses`.
    """
    pools = [accrue(p, w.now) for p in w.pools]
    costs_of = [debt_price(p) if price_state(p, w.now) != EXPIRED else 0 for p in w.pools]
    worths = [collateral_price(l) if price_state(l, w.now) != EXPIRED else 0 for l in w.listings]
    hidden, loss, exposed = 0, pools[pool].lost * ONE * costs_of[pool], 0
    for pf in w.portfolios:
        debt = held = junk = doubt = 0
        for e in live(pf.debts):
            p = pools[e.asset]
            if e.asset in bad[1]:
                doubt += e.amount * p.index * p.max_price // SCALE
            else:
                debt += ceil_div(owed(e.amount, p.index) * costs_of[e.asset], PRICE_ONE)
        for e in live(pf.held):
            l = w.listings[e.asset]
            if e.asset in bad[0]:
                junk += e.amount * l.max_price // PRICE_ONE
            else:
                held += e.amount * worths[e.asset] // PRICE_ONE * BPS // (BPS + l.bonus)
        owing = sum(e.amount for e in pf.debts if e.asset == pool)
        hidden += 0 if pf.flag else max(0, debt - held - junk)
        loss += min(owing * pools[pool].index * costs_of[pool], max(0, debt + doubt - held) * SCALE)
        exposed += junk + doubt
    return hidden * SCALE, loss, exposed * SCALE


def check_bad(old: World, name: str, args: tuple, new: World, bad: tuple[frozenset, frozenset]) -> int:
    """Property 10 for one step: how many times a pool that isn't bad was open after it had more to lose."""
    told = (name == "quote_listing" and args[0] in bad[0]) or (name == "quote_pool" and args[0] in bad[1])
    # New settings are like new prices here: they may add to what is hidden, and to what is at stake.
    if (name.startswith("quote") and not told) or name == "tick" or name in RESETS:
        return 0
    opened = 0
    atom = max(ceil_div(p.max_price, PRICE_ONE) for p in new.pools)
    for k, p in enumerate(new.pools):
        if k in bad[1]:
            continue
        (hid, had, _), (hides, has, exposed) = measures(old, bad, k), measures(new, bad, k)
        hold(hides <= hid, f"10: {name} hides a loss to a bad asset")
        if has > had + (2 * atom * SCALE if name == "liquidate" else 0):
            hold(not closed(p), f"10: {name} puts more at stake in the closed pool {k}")
            at = debt_price(p) if price_state(p, new.now) != EXPIRED else 0
            hold(has <= p.loss_limit * ONE * at + exposed + hides, f"10: more at stake in pool {k} than the bound")
            opened += 1
    return opened


class Windows:
    """Property 19 over a history: since the start of a window, the cash of a pool has fallen by `outflow` at most, or
    after new settings by what could still go. It doesn't read `room`, except at new settings."""

    def __init__(self, w: World):
        self.began = [(self.number(w, k), p.cash, p.outflow) for k, p in enumerate(w.pools)]

    @staticmethod
    def number(w: World, k: int) -> int:
        return w.now // w.pools[k].window

    def check(self, name: str, args: tuple, w: World) -> int:
        """How many pools have less than they had when their window began."""
        fell = 0
        for k, p in enumerate(w.pools):
            number, cash, most = self.began[k]
            if name == "reset_pool" and args[0] == k:
                hold(p.room <= min(p.outflow, most + p.cash - cash), "19: new settings let more go")
                self.began[k] = self.number(w, k), p.cash, p.room
            elif number != self.number(w, k):
                self.began[k] = self.number(w, k), p.cash, p.outflow
            else:
                hold(cash - p.cash <= most, f"19: {name} lets {cash - p.cash} go from pool {k} in a window of {most}")
                fell += p.cash < cash
        return fell


def check_exit(w: World, stake: int) -> str:
    """Property 9: a lender gets the exit value of all of their shares, unless the cash or the window lacks it."""
    st = w.stakes[stake]
    if not st.shares:
        return "none"
    p = accrue(w.pools[st.pool], w.now)
    worth = st.shares * (exit_value(p) // ONE) // p.shares
    wanted = PAYS_NOTHING if not worth else NO_CASH if worth > p.cash else OVER_OUTFLOW if worth > p.room else "paid"
    try:
        after = redeem(w, stake, st.shares, worth)
    except Refused as r:
        hold(r.reason == wanted, f"9: a lender can't leave: {r}")
        if wanted == OVER_OUTFLOW:  # The next window lets them have as much as the limit.
            later = accrue(w.pools[st.pool], (w.now // p.window + 1) * p.window)
            hold(later.room == p.outflow, "9: a new window doesn't let its whole limit go")
        return wanted
    hold(wanted == "paid" and p.cash - after.pools[st.pool].cash == worth, "9: a lender gets something else")
    return wanted


def buys_one_atom(old: World, args: tuple, new: World) -> bool:
    """Whether a liquidation got its atom only because it paid the last debt of a flagged portfolio."""
    number, debt_slot, held_slot = args[:3]
    was, now = old.portfolios[number], new.portfolios[number]
    if any(e.amount for k, e in enumerate(was.debts) if k != debt_slot) or now.debts[debt_slot].amount:
        return False
    p, l = accrue(old.pools[was.debts[debt_slot].asset], old.now), old.listings[was.held[held_slot].asset]
    bonus = bonus_for(accrue_pools(old, pools_owed(was)), was, l)
    worth = owed(was.debts[debt_slot].amount, p.index) * debt_price(p) // PRICE_ONE * (BPS + bonus) // BPS
    return worth * PRICE_ONE < l.price.low


def check_payable(w: World, number: int) -> int:
    """Properties 6 and 8, by trial: whoever pays all of a debt, or enough for all of a
    collateral, isn't refused.  Returns the number of liquidations tried."""
    pf = w.portfolios[number]
    tried = 0
    for i, debt in enumerate(pf.debts):
        if not debt.amount:
            continue
        try:
            repay(w, number, i, U64_MAX)
        except Refused as r:
            raise PropertyFailed(f"8: a full repayment is refused: {r}")
        now = accrue_pools(w, pools_owed(pf))
        p = now.pools[debt.asset]
        if not may_liquidate(now, pf) or price_state(p, w.now) != FRESH:
            continue
        for j, held in enumerate(pf.held):
            l = w.listings[held.asset]
            if not held.amount or price_state(l, w.now) != FRESH:
                continue
            # The least limit that takes everything, up to rounding, and some around it.
            bonus = bonus_for(now, pf, l)
            value = Fraction(held.amount * l.price.low * BPS, BPS + bonus)
            whole = ceil(value / debt_price(p))
            unit = ceil_div(p.index, ONE)
            for limit in {U64_MAX, whole, whole + 1, whole + unit, whole + 2 * unit + 1}:
                limit = min(limit, U64_MAX)
                cleared = min(debt.amount, limit * ONE // p.index)
                paid = owed(cleared, p.index)
                gets = floor(Fraction(floor(Fraction(floor(Fraction(paid * debt_price(p), PRICE_ONE))
                                                     * (BPS + bonus), BPS)) * PRICE_ONE, l.price.low))
                if cleared == debt.amount and len(live(pf.debts)) == 1 and pf.flag:
                    gets = max(gets, 1)
                if gets and (cleared == debt.amount or gets >= held.amount or enough_for(now, number, i, j) is not None):
                    tried += 1
                    try:
                        liquidate(w, number, i, j, limit, 1)
                    except Refused as r:
                        raise PropertyFailed(f"6: a full liquidation is refused: {r}")
            most = enough_for(now, number, i, j)
            if most is not None:
                try:
                    after = liquidate(w, number, i, j, U64_MAX, 1)
                except Refused as r:
                    raise PropertyFailed(f"14: a limited liquidation is refused: {r}")
                tried += 1
                left = after.portfolios[number]
                hold(left.debts[i].amount > 0 and left.held[j].amount > 0, "14: a limited liquidation takes everything")
    return tried


def enough_for(w: World, number: int, debt_slot: int, held_slot: int) -> int | None:
    pf = w.portfolios[number]
    return enough(w, pf, pf.debts[debt_slot], pf.held[held_slot])


def check_flag_can_end(w: World, number: int) -> int:
    """Property 6, by trial: if a debt and a collateral of a portfolio with a flag have fresh prices, whoever
    repays its other debts can end the flag then.  Returns the number of ways tried."""
    pf = w.portfolios[number]
    if not pf.flag:
        return 0
    debts = [k for k, e in enumerate(pf.debts) if e.amount and price_state(w.pools[e.asset], w.now) == FRESH]
    held = [k for k, e in enumerate(pf.held) if e.amount and price_state(w.listings[e.asset], w.now) == FRESH]
    for i in debts:
        alone = w
        for k, e in enumerate(pf.debts):
            if e.amount and k != i:
                alone = repay(alone, number, k, U64_MAX)
        ends = covered(accrue_pools(alone, pools_owed(alone.portfolios[number])), alone.portfolios[number])
        for j in held:
            after, turns = alone, 0
            while after.portfolios[number].flag:
                # A limited payment can leave the flag for another kind of collateral whose price is old.
                hold(turns < 4, "6: a flag is left after four payments")
                turns += 1
                try:
                    after = mark(after, number, False) if ends else liquidate(after, number, i, j, U64_MAX, 1)
                except Refused as r:
                    raise PropertyFailed(f"6: nobody can end a flag: {r}")
    return len(debts) * len(held)


def check_publications(r: random.Random) -> int:
    """Property 15 for one price record, over random publications: how many settled quotes there were."""
    band, steady = r.randint(100, 10_000), r.choice((0, 1, r.randint(2, 60), 600))
    assert not bad_policy(band, steady)
    account, at, time = Track(band, steady), r.randint(1, 1 << 50), r.randint(1, 1 << 30)
    assert price_state(replace(NO_POOL, price=account.quote()), time) == EXPIRED
    settled: list[Track] = []
    jump = None
    for _ in range(40):
        time += r.choice((0, 0, 1, r.randint(0, steady + 1), r.randint(0, 2 * steady + 2)))
        at = max(1, min(PRICE_LIMIT - 1, r.choice((at, at * (BPS + r.randint(0, band)) // BPS, at * BPS // (BPS + r.randint(0, band)),
                                                    at * r.randint(1, 30_000) // BPS))))
        old, high = account, min(PRICE_LIMIT - 1, at + at * r.choice((0, 0, r.randint(0, 100))) // BPS)
        account = publish(old, at, high, time)
        hold((account.low, account.high, account.time) == (at, high, time), "15: a publication changes the quote")
        far = any(Fraction(max(a, b), min(a, b) or Fraction(1, 1 << 200)) > Fraction(BPS + band, BPS)
                  for a, b in ((at, old.ref_low), (high, old.ref_high)))
        jump = time if far else jump
        hold(account.settled == (time - jump >= steady), "15: settled is something else than the time since the last jump")
        if account.settled:
            for other in settled:
                near = time - other.time < steady
                hold(not near or all(max(a, b) * BPS**3 <= min(a, b) * (BPS + band)**3 for a, b in (
                    (at, other.low), (high, other.high))), "15: settled quotes of about the same time are far apart")
            settled.append(account)
    return len(settled)


NO_POOL = Pool(BPS, 1 << 50, 60, 700, 0, 1, 0, 0, 1, 0, 1, 0)


# --------------------------------------------------------------- self-test ---
class SelfTest:
    """Random worlds, and random steps that mostly make sense in them."""

    EPISODE = 250  # steps in one world
    # What a program with rules of its own has more of
    World, OPERATIONS, REASONS = World, OPERATIONS, (*REASONS, OVER_OUTFLOW)
    check_step = staticmethod(check_step)

    def __init__(self, seed: int, resets: bool = False):
        self.rng = random.Random(seed)
        # What picks new settings. It is apart, so that the other steps are the same without them.
        self.resets = random.Random(seed ^ 0x5e77) if resets else None
        # And what picks the limits of what leaves a pool
        self.flows = random.Random(seed ^ 0xf10e)
        self.outcomes, self.events = Counter(), Counter()
        self.failures: dict[str, list] = {}
        self.queue: list = []

    # Worlds.  True prices are kept apart from the quotes that report them.
    def new_world(self) -> None:
        r = self.rng
        settled = self.tested(check_publications, random.Random(r.random()))
        self.events["settled quotes"] += settled if isinstance(settled, int) else 0
        self.profile = r.choice(("normal", "normal", "normal", "tiny", "coarse", "wipe", "wipe"))
        tiny, wipe = self.profile in ("tiny", "coarse"), self.profile == "wipe"
        many = r.random() < 0.15
        now = 10**7  # further from 0 than any price may be old
        # Value of one asset, in quote units.
        size = r.randint(10**3, 10**6) if tiny else r.randint(10**12, 10**16)

        def price() -> int:
            if tiny:
                return r.randint(PRICE_ONE // 50, PRICE_ONE * 5)
            dollars_e3 = r.randint(1, 999) * 10 ** r.randint(0, 5)
            return max(1000, min(PRICE_LIMIT // 8, dollars_e3 * 10**6 * PRICE_ONE // 10 ** r.choice((2, 6, 8, 9, 11))))

        def age() -> dict:
            if r.random() < 0.1:  # a price that is only told now and then
                max_age = r.randint(3_600, 604_800)
                return dict(max_age=max_age, expiry=r.randint(max_age + 600, 2_592_000))
            max_age = r.randint(20, 3_600)
            return dict(max_age=max_age, expiry=r.randint(max_age + 600, 16_000))

        def atoms(value: int, at: int, most: int) -> int:
            return max(1, min(most, value * PRICE_ONE // at))

        self.true_l = [price() for _ in range(r.randint(9, 11) if many else r.randint(2, 5))]
        if self.profile == "coarse":  # One atom is worth a large part of all there is, as of a token without decimals.
            self.true_l = [size * PRICE_ONE // r.randint(1, 12) for _ in self.true_l]
        self.true_p = [r.randint(100, 10**6) if wipe else price() for _ in range(6 if many else r.randint(2, 4))]
        listings, pools = [], []
        for at in self.true_l:
            bonus = r.choice((0, 500, 1_000, r.randint(0, 2_000)))
            maintenance = r.randint(3_000, min(9_500, BPS * BPS // (BPS + bonus)))
            listings.append(Listing(
                initial=r.randint(maintenance * 3 // 4, maintenance - 1), maintenance=maintenance, bonus=bonus,
                least_bonus=r.choice((0, bonus, r.randint(0, bonus))), max_price=min(PRICE_LIMIT - 1, at * r.randint(90, 400) // 100),
                cap=U64_MAX if wipe else atoms(size * r.randint(1, 5), at, U64_MAX), **age()))
        for at in self.true_p:
            debt_cap = r.randint(1 << 40, 1 << 56) if wipe else max(100, atoms(size * r.randint(1, 5), at, 1 << 56))
            base, slope_1 = r.randint(0, 5_000), r.randint(0, 20_000)
            pools.append(Pool(
                weight=r.choice((BPS, r.randint(BPS, 15_000), r.randint(BPS, 50_000))),
                max_price=min(PRICE_LIMIT - 1, at * r.randint(90, 400) // 100),
                base=base, kink=r.randint(1, BPS - 1), slope_1=slope_1,
                slope_2=r.randint(0, MAX_RATE - base - slope_1), debt_cap=debt_cap,
                loss_limit=debt_cap * r.choice((0, 5, 30, 100)) // 100,
                min_debt=max(1, debt_cap // r.choice((20, 100, 10_000, 1 << 60))), last_time=now,
                cut=r.choice((0, 1_000, 5_000, r.randint(0, 5_000))), **age(), **self.flow(debt_cap)))
        w = self.World(tuple(listings), tuple(pools), now=now)
        assert not bad_settings(w), bad_settings(w)
        self.start_p = list(self.true_p)
        self.start_l = list(self.true_l)
        for _ in range(r.randint(2, 5)):
            w = open_portfolio(w)
        for k in range(len(pools)):
            for _ in range(r.randint(1, 2)):
                w = open_stake(w, k)
        self.w = w
        self.windows = Windows(w)
        self.bad = (frozenset(k for k in range(len(listings)) if r.random() < 0.5),
                    frozenset(k for k in range(len(pools)) if r.random() < 0.3))
        self.queue = [lambda k=k: self.fresh_listing(k) for k in range(len(listings))]
        self.queue += [lambda k=k: self.fresh_pool(k) for k in range(len(pools))]
        if r.random() < 0.2:
            self.queue.append(self.pick_supply)
        self.queue += [lambda k=k: self.big_supply(k) for k in range(len(pools))]
        if wipe:
            self.queue += self.wipe_out()
        if self.profile == "coarse":
            self.queue += self.one_atom()

    def flow(self, size: int) -> dict:
        """No limit, one that is seldom reached, or a tight one"""
        r = self.flows
        outflow = r.choice((U64_MAX, U64_MAX, r.randint(size // 4, 2 * size) + 1, r.randint(size // 100, size // 5) + 1))
        return dict(outflow=outflow, room=outflow, window=r.choice((1, 60, 3_600, 86_400, 86_400, r.randint(1, 10**6))))

    def one_atom(self) -> list:
        """A portfolio with one atom of collateral borrows against it, gets a flag in a crash, and still isn't
        covered when the price comes back to what the atom alone can pay for."""
        r = self.rng
        owner, k = len(self.w.portfolios), r.randrange(len(self.w.listings))
        j = r.randrange(len(self.w.pools))

        def borrowing():
            w, l, p = self.w, self.w.listings[k], self.w.pools[j]
            room = collateral_price(l) // PRICE_ONE * l.initial // BPS
            return "borrow", (owner, 0, j, min(p.cash, room * BPS // p.weight * PRICE_ONE // debt_price(p) * 98 // 100))

        def crash():
            self.true_l[k] = max(1, self.true_l[k] // 4)
            return self.fresh_listing(k)

        def return_():
            w = self.w
            burden = sum(ceil_div(cost * p.weight, BPS) for p, cost in costs(w, w.portfolios[owner]))
            self.true_l[k] = max(1, burden * PRICE_ONE * BPS // w.listings[k].maintenance * 99 // 100)
            return self.fresh_listing(k)

        return [
            lambda: ("open_portfolio", ()), lambda: self.fresh_pool(j), lambda: ("deposit", (owner, 0, k, 1)),
            borrowing, crash, lambda: ("mark", (owner, True)), return_,
            lambda: ("liquidate", (owner, 0, 0, U64_MAX, 1)),
        ]

    def wipe_out(self) -> list:
        """One portfolio borrows (almost) all of pool 1 and a little of pool 0, its collateral
        collapses, and a liquidator takes it for the debt to pool 0.  Pool 1 loses everything, of which its reserve
        pays a part if time has passed."""
        r = self.rng
        left = r.choice((0, 0, 1, 5))
        owner = len(self.w.portfolios)
        k = r.randrange(len(self.w.listings))

        def collapse():
            self.true_l[k] = 1 + self.true_l[k] // 10 ** r.randint(9, 15)
            return self.fresh_listing(k)

        def enough():
            need = 100 * sum(self.w.pools[i].debt_cap * self.true_p[i] for i in (0, 1))
            return "deposit", (owner, 0, k, min(U64_MAX, need // min(self.true_l[k], self.w.listings[k].max_price)))

        def most_shares(over):
            """The least supply that makes too many shares, or one atom less"""
            pool = accrue(self.w.pools[1], self.w.now)
            worth = ceil_div(entry_value(pool), ONE)
            room = MAX_SHARES + 1 - pool.shares
            return "supply", (lender, max(1, min(U64_MAX, ceil_div(room * worth, max(1, pool.shares)) - 1 + over)), 0)

        lender = next(i for i, s in enumerate(self.w.stakes) if s.pool == 1)
        return [
            lambda: ("open_portfolio", ()), enough,
            lambda: ("borrow", (owner, 0, 0, max(self.w.pools[0].min_debt, self.w.pools[0].cash // 9))),
            lambda: ("borrow", (owner, 1, 1, self.w.pools[1].cash - left)),
            *([lambda: ("tick", (r.randint(1, 10**7),)), lambda: self.fresh_pool(0)] if r.random() < 0.5 else []),
            collapse,
            lambda: ("liquidate", (owner, 0, 0, U64_MAX, 1)),
            lambda: ("supply", (lender, r.randint(1, 1 << 50), 0)),
            lambda: ("supply", (lender, 1 << r.randint(50, 61), 0)),
            lambda: ("supply", (lender, r.randint(1, 1 << 50), 0)),
            lambda: most_shares(1), lambda: most_shares(0),
            lambda: ("redeem", (lender, max(1, self.w.stakes[lender].shares // 2), 0)),
        ]

    # Quotes.
    def quote(self, at: int, max_age: int, expiry: int, kind: str) -> Quote:
        r, now = self.rng, self.w.now
        spread = r.choice((0, 0, r.randint(0, 200), r.randint(0, 2_000)))
        low = max(1, at * (BPS - spread) // BPS)
        high = min(PRICE_LIMIT - 1, at * (BPS + spread) // BPS + r.randint(0, 1))
        high = max(low, high)
        time = now - r.randint(0, max_age // 4)
        if kind == "stale":
            time = now - r.randint(max_age + 1, expiry)
        elif kind == "expired":
            time = now - expiry - r.randint(1, 1_000)
        elif kind == "future":
            time = now + r.randint(1, 100)
        elif kind == "malformed":
            return r.choice((Quote(False, low, high, time), Quote(True, 0, high, time),
                             Quote(True, low, low - 1, time), Quote(True, low, PRICE_LIMIT, time)))
        return Quote(True, low, high, time, kind != "jumped")

    def quote_kind(self) -> str:
        return self.rng.choices(("fresh", "stale", "expired", "future", "malformed", "jumped"), (85, 5, 3, 2, 2, 3))[0]

    def fresh_listing(self, k: int, kind: str = "fresh"):
        l = self.w.listings[k]
        self.events["quote " + kind] += 1
        return "quote_listing", (k, self.quote(self.true_l[k], l.max_age, l.expiry, kind))

    def fresh_pool(self, k: int, kind: str = "fresh"):
        p = self.w.pools[k]
        self.events["quote " + kind] += 1
        return "quote_pool", (k, self.quote(self.true_p[k], p.max_age, p.expiry, kind))

    def pick_quote(self):
        r, w = self.rng, self.w
        assets = [(True, k) for k in range(len(w.listings))] + [(False, k) for k in range(len(w.pools))]
        doubtful = [(c, k) for c, k in assets
                    if price_state((w.listings if c else w.pools)[k], w.now) != FRESH]
        is_listing, k = r.choice(doubtful if doubtful and r.random() < 0.8 else assets)
        true = self.true_l if is_listing else self.true_p
        true[k] = min(PRICE_LIMIT // 4, max(1, true[k] * r.randint(9_700, 10_300) // BPS))
        return (self.fresh_listing if is_listing else self.fresh_pool)(k, self.quote_kind())

    def refresh_all(self) -> None:
        for k in range(len(self.w.listings)):
            if self.rng.random() < 0.93:
                self.queue.append(lambda k=k: self.fresh_listing(k))
        for k in range(len(self.w.pools)):
            if self.rng.random() < 0.93:
                self.queue.append(lambda k=k: self.fresh_pool(k))

    def pick_shock(self):
        """A crash or a recovery of a collateral, or a jump of a borrowed asset."""
        r = self.rng
        kind = r.choice(("crash", "crash", "recovery", "jump"))
        self.events[kind] += 1
        for _ in range(r.randint(1, 6)):
            self.queue.append(r.choice((self.pick_liquidate, self.pick_liquidate, self.pick_mark)))
        if kind == "jump":
            k = r.randrange(len(self.true_p))
            self.true_p[k] = min(PRICE_LIMIT // 4, self.true_p[k] * r.randint(105, 250) // 100)
            return self.fresh_pool(k)
        used = [k for k, l in enumerate(self.w.listings) if l.total] or range(len(self.true_l))
        k = r.choice(list(used))
        if kind == "crash":
            self.true_l[k] = max(1, self.true_l[k] * r.choice((r.randint(1, 40), r.randint(40, 95))) // 100)
        else:
            self.true_l[k] = self.start_l[k]
            j = r.randrange(len(self.true_p))
            self.true_p[j] = self.start_p[j]
            self.queue.insert(0, lambda: self.fresh_pool(j))
        return self.fresh_listing(k)

    def pick_crisis(self):
        """Every price of one borrower turns against it, by just enough or by a lot."""
        r, w = self.rng, self.w
        owe = [k for k, pf in enumerate(w.portfolios) if live(pf.debts)]
        if not owe:
            return self.pick_borrow()
        number = r.choice(owe)
        pf = accrue_pools(w, pools_owed(w.portfolios[number])).portfolios[number]
        room = sum(v * l.maintenance // BPS for l, v in values(w, pf, LAST_KNOWN))
        burden = sum(ceil_div(cost * p.weight, BPS) for p, cost in costs(w, pf))
        left = min(1, Fraction(burden, max(1, room))) * r.choice((99, 97, 90, 75, 50, 10)) / 100
        for e in live(pf.held):
            self.true_l[e.asset] = max(1, floor(self.true_l[e.asset] * left))
            self.queue.append(lambda k=e.asset: self.fresh_listing(k))
        self.queue += [lambda k=k: self.fresh_pool(k) for k in sorted(pools_owed(pf))]
        self.events["crisis"] += 1
        for _ in range(r.randint(1, 5)):
            self.queue.append(r.choice((lambda: self.liquidation_of(number), lambda: self.liquidation_of(number),
                                        lambda: ("mark", (number, True)), lambda: ("mark", (number, False)))))
        if r.random() < 0.3:
            for e in live(pf.held):
                self.queue.append(lambda k=e.asset: self.recovery(k))
            self.queue += [lambda: self.liquidation_of(number), lambda: ("mark", (number, False))]
        return self.queue.pop(0)()

    def recovery(self, k: int):
        self.true_l[k] = self.start_l[k]
        return self.fresh_listing(k)

    def pick_probe(self):
        """Steps that turn on one rule: a pool that is closed by what it lost, or a doubtful price."""
        r, w = self.rng, self.w
        shut = [k for k, p in enumerate(w.pools) if p.lost > p.loss_limit and p.cash > p.min_debt]
        if shut and r.random() < 0.7:
            k, number = r.choice(shut), r.randrange(len(w.portfolios))
            pf = w.portfolios[number]
            room = [j for j, l in enumerate(w.listings) if l.total < l.cap]
            if not pf.flag and not live(pf.held) and room:
                j = r.choice(room)
                self.queue += [lambda: self.fresh_listing(j),
                               lambda: ("deposit", (number, 0, j, self.w.listings[j].cap - self.w.listings[j].total)),
                               lambda: self.fresh_pool(k), lambda: ("borrow", (number, 0, k, self.w.pools[k].min_debt))]
                return self.queue.pop(0)()
        owe = [k for k, pf in enumerate(w.portfolios) if live(pf.debts)]
        if not owe:
            return self.pick_borrow()
        number = r.choice(owe)
        pf = w.portfolios[number]
        slot, debt = self.used_slot(pf.held) % HELD_ENTRIES, r.choice(live(pf.debts))
        kind = r.choice(("future", "future", "stale", "expired", "malformed", "jumped", "jumped"))
        if r.random() < 0.5:
            doubt, clear = (lambda: self.fresh_pool(debt.asset, kind)), (lambda: self.fresh_pool(debt.asset))
        else:
            asset = pf.held[slot].asset
            doubt, clear = (lambda: self.fresh_listing(asset, kind)), (lambda: self.fresh_listing(asset))
        self.queue += [r.choice((lambda: ("withdraw", (number, slot, 1)), lambda: self.liquidation_of(number),
                                 lambda: ("mark", (number, True)), lambda: ("mark", (number, False)))) for _ in range(3)]
        self.queue.append(clear)
        return doubt()

    def pick_tick(self):
        r = self.rng
        if self.flows.random() < 0.1:  # to about where a window starts
            window = self.flows.choice(self.w.pools).window
            return "tick", (max(1, window - self.w.now % window + self.flows.choice((-1, 0, 0, 1))),)
        roll = r.random()
        if roll < 0.03:  # centuries, so that some index reaches its maximum
            self.refresh_all()
            return "tick", (r.randint(10**8, 10**11),)
        if roll < 0.13:
            self.refresh_all()
            return "tick", (r.randint(5_000, 5_000_000),)
        return "tick", (r.randint(1, r.choice((3, 50, 600))),)

    # Operations.
    def some(self, whole: int) -> int:
        r = self.rng
        return r.choice((whole, whole + 1, 1, whole // 2, r.randint(0, max(1, whole)),
                         whole * r.randint(0, 100) // 100, whole * r.randint(0, 100) // 100))

    def big_supply(self, k: int):
        stake = next(i for i, s in enumerate(self.w.stakes) if s.pool == k)
        most = self.w.pools[k].debt_cap
        return "supply", (stake, 1_001 + most * self.rng.randint(20, 150) // 100, 0)

    def pick_supply(self):
        r = self.rng
        stake = r.randrange(len(self.w.stakes))
        p = self.w.pools[self.w.stakes[stake].pool]
        if not p.shares and r.random() < 0.3:
            return "supply", (stake, r.randint(1, NOBODYS_SHARES), 0)
        a = r.choice((1, r.randint(0, 2_000), p.debt_cap * r.randint(0, 100) // 100, p.debt_cap // 1_000 + 1))
        if r.random() < 0.03:
            a = MAX_BOOK + r.randint(-1, 1)
        return "supply", (stake, a, r.choice((0, 0, 0, a // 2, a)))

    def pick_redeem(self):
        r = self.rng
        stake = r.randrange(len(self.w.stakes))
        s = self.some(self.w.stakes[stake].shares)
        if r.random() < 0.1:  # Shares for exactly the pool's cash, if it has lent the rest
            p = accrue(self.w.pools[self.w.stakes[stake].pool], self.w.now)
            s = max(1, ceil_div(p.cash * p.shares, max(1, exit_value(p) // ONE)))
        if self.flows.random() < 0.1:  # or for exactly what may still go, or a share more
            p = accrue(self.w.pools[self.w.stakes[stake].pool], self.w.now)
            s = min(self.w.stakes[stake].shares, p.room * p.shares // max(1, exit_value(p) // ONE) + self.flows.randint(0, 1))
        return "redeem", (stake, s, r.choice((0, 0, 0, s // 2, s)))

    def entry_for(self, entries: tuple[Entry, ...], asset: int) -> int:
        r = self.rng
        if r.random() < 0.06:
            return r.randrange(len(entries) + 1)
        for i, e in enumerate(entries):
            if e.amount and e.asset == asset:
                return i
        free = [i for i, e in enumerate(entries) if not e.amount]
        return r.choice(free) if free else r.randrange(len(entries))

    def pick_deposit(self):
        r, w = self.rng, self.w
        number, k = r.randrange(len(w.portfolios)), r.randrange(len(w.listings))
        a = self.some(w.listings[k].cap // r.choice((1, 5, 5, 20, 20)))
        if self.profile == "wipe":
            a //= 10 ** r.randint(0, 6)
        return "deposit", (number, self.entry_for(w.portfolios[number].held, k), k, a)

    def used_slot(self, entries: tuple[Entry, ...]) -> int:
        used = [i for i, e in enumerate(entries) if e.amount]
        if not used or self.rng.random() < 0.05:
            return self.rng.randrange(len(entries) + 1)
        return self.rng.choice(used)

    def pick_withdraw(self):
        number = self.rng.randrange(len(self.w.portfolios))
        pf = self.w.portfolios[number]
        slot = self.used_slot(pf.held)
        return "withdraw", (number, slot, self.some(pf.held[slot].amount if slot < HELD_ENTRIES else 1))

    def pick_borrow(self):
        r, w = self.rng, self.w
        number, k = r.randrange(len(w.portfolios)), r.randrange(len(w.pools))
        pf = w.portfolios[number]
        now = accrue_pools(w, pools_owed(pf) | {k})
        p = now.pools[k]
        # About what the portfolio's health still allows.
        room = sum(v * l.initial // BPS for l, v in values(now, pf, ONLY_FRESH))
        room -= sum(ceil_div(cost * q.weight, BPS) for q, cost in costs(now, pf))
        most = max(0, room) * BPS * PRICE_ONE // (p.weight * max(1, p.price.high))
        if r.random() < 0.75:
            most = min(most, p.cash, max(0, p.debt_cap - p.lost - owed_total(p)))
        a = r.choice((most, most * r.randint(50, 99) // 100, max(0, most - r.randint(0, 3)), most + r.randint(1, 3),
                      most * r.randint(1, 100) // 100, p.min_debt, p.min_debt - 1, p.cash, p.cash + 1))
        if self.flows.random() < 0.1 and p.room <= a:
            a = p.room + self.flows.randint(0, 1)
        return "borrow", (number, self.entry_for(pf.debts, k), k, a)

    def owing(self, slot_of_debt: Entry) -> int:
        p = accrue(self.w.pools[slot_of_debt.asset], self.w.now)
        return owed(slot_of_debt.amount, p.index)

    def a_limit(self, debt: Entry) -> int:
        r, whole = self.rng, self.owing(debt)
        return r.choice((U64_MAX, whole, max(0, whole - 1), self.some(whole), self.some(whole),
                         self.some(whole), r.randint(0, 130)))

    def pick_repay(self):
        r, w = self.rng, self.w
        owe = [k for k, pf in enumerate(w.portfolios) if live(pf.debts)]
        number = r.choice(owe) if owe and r.random() < 0.95 else r.randrange(len(w.portfolios))
        debts = w.portfolios[number].debts
        slot = self.used_slot(debts)
        return "repay", (number, slot, self.a_limit(debts[slot]) if slot < DEBT_ENTRIES else 1)

    def pick_liquidate(self):
        r, w = self.rng, self.w
        ready = [k for k, pf in enumerate(w.portfolios) if may_liquidate(accrue_pools(w, pools_owed(pf)), pf)]
        owe = [k for k, pf in enumerate(w.portfolios) if live(pf.debts)] or range(len(w.portfolios))
        return self.liquidation_of(r.choice(ready if ready and r.random() < 0.95 else owe))

    def liquidation_of(self, number: int):
        r, pf = self.rng, self.w.portfolios[number]
        i, j = self.used_slot(pf.debts), self.used_slot(pf.held)
        limit = self.a_limit(pf.debts[i]) if i < DEBT_ENTRIES else 1
        least = pf.held[j].amount if j < HELD_ENTRIES and r.random() < 0.05 else r.randint(0, 1)
        return "liquidate", (number, i, j, limit, least)

    def pick_mark(self):
        r, w = self.rng, self.w
        wrong = [k for k, pf in enumerate(w.portfolios)
                 if (covered if pf.flag else short)(accrue_pools(w, pools_owed(pf)), pf)]
        if wrong and r.random() < 0.7:
            number = r.choice(wrong)
            return "mark", (number, not w.portfolios[number].flag)
        return "mark", (r.randrange(len(w.portfolios)), r.random() < 0.5)

    def pick_other(self):
        r, w = self.rng, self.w
        choice = r.randrange(4)
        if choice == 0:
            return "donate_listing", (r.randrange(len(w.listings) + 1), r.randint(0, 10**6))
        if choice == 1:
            return "donate_pool", (r.randrange(len(w.pools) + 1), r.randint(0, 10**6))
        if choice == 2 and len(w.portfolios) < 8:
            return "open_portfolio", ()
        return "open_stake", (r.randrange(len(w.pools) + 1) if len(w.stakes) < 12 else len(w.pools),)

    def pick_reset(self):
        """New settings, mostly valid: tighter, looser, or at a bound"""
        r, w = self.resets, self.w
        near = lambda x, low, high: r.choice((x, x, low, high, max(low, min(high, x * r.randint(50, 200) // 100))))
        x = r.choice((*w.listings, *w.pools))
        max_age = near(x.max_age, 1, 604_800)
        new = dict(max_price=near(x.max_price, 1, PRICE_LIMIT - 1), max_age=max_age, expiry=near(x.expiry, max_age + 600, 2_592_000))
        if isinstance(x, Listing):
            bonus = near(x.bonus, 0, 2_000)
            maintenance = near(x.maintenance, 2, min(9_500, BPS * BPS // (BPS + bonus)))
            new |= dict(bonus=bonus, least_bonus=near(min(x.least_bonus, bonus), 0, bonus), maintenance=maintenance, initial=min(maintenance - r.choice((0, 1, 1, 1)), near(x.initial, 1, maintenance - 1)),
                        cap=r.choice((x.total, max(0, x.total - 1), x.cap, near(x.cap, x.total, U64_MAX))))
            return "reset_listing", (w.listings.index(x), replace(x, **new))
        debt = x.performing + x.flagged
        base, slope_1 = near(x.base, 0, 5_000), near(x.slope_1, 0, 20_000)
        debt_cap = r.choice((max(1, debt), debt - 1, x.debt_cap, near(x.debt_cap, max(1, debt), 1 << 56)))
        new |= dict(weight=near(x.weight, BPS, 50_000), base=base, slope_1=slope_1, slope_2=near(x.slope_2, 0, MAX_RATE - base - slope_1),
                    kink=near(x.kink, 1, BPS - 1), debt_cap=debt_cap, loss_limit=min(debt_cap, near(x.loss_limit, 0, max(0, debt_cap))),
                    min_debt=max(1, min(debt_cap, x.min_debt)), cut=near(x.cut, 0, 5_000),
                    outflow=near(x.outflow, 1, U64_MAX), window=near(x.window, 1, 10**6))
        return "reset_pool", (w.pools.index(x), replace(x, **new))

    def pick(self):
        if self.resets and self.resets.random() < 0.03:
            return self.pick_reset()
        if self.queue:
            return self.queue.pop(0)()
        return self.rng.choices(
            (self.pick_tick, self.pick_quote, self.pick_shock, self.pick_supply, self.pick_redeem, self.pick_deposit,
             self.pick_withdraw, self.pick_borrow, self.pick_repay, self.pick_liquidate, self.pick_mark,
             self.pick_other, self.pick_crisis, self.pick_probe), (9, 15, 4, 7, 7, 13, 9, 20, 7, 4, 4, 2, 5, 4))[0]()

    # Steps.
    def tested(self, what, *args):
        """Run a check.  A failure is recorded with its first example, not raised."""
        try:
            return what(*args)
        except PropertyFailed as failure:
            key = str(failure).split(":")[0]
            self.failures.setdefault(key, [0, str(failure), None])[0] += 1
            return failure

    def step(self) -> None:
        name, args = self.pick()
        old = self.w
        try:
            new = self.OPERATIONS[name](old, *args)
        except Refused as refusal:
            assert refusal.reason in (*self.REASONS, SETTINGS)
            self.outcomes[name, refusal.reason] += 1
            self.events["refused: " + refusal.reason] += 1
            return
        self.outcomes[name, "ok"] += 1
        self.w = new
        for failure in (self.tested(check, new), self.tested(self.check_step, old, name, args, new),
                        self.tested(check_health, new)):
            if isinstance(failure, PropertyFailed):
                record = self.failures[str(failure).split(":")[0]]
                record[2] = record[2] or (old, name, args)
        opened = self.tested(check_bad, old, name, args, new, self.bad)
        if isinstance(opened, PropertyFailed):
            record = self.failures[str(opened).split(":")[0]]
            record[2] = record[2] or (old, name, args, self.bad)
        else:
            self.events["an open pool has more at stake"] += opened
        fell = self.tested(self.windows.check, name, args, new)
        if isinstance(fell, PropertyFailed):
            record = self.failures[str(fell).split(":")[0]]
            record[2] = record[2] or (old, name, args)
        else:
            self.events["a pool has less than its window began with"] += fell
        self.note(old, name, args, new)

    def note(self, old: World, name: str, args: tuple, new: World) -> None:
        events = self.events
        if name == "liquidate":
            pf, before = new.portfolios[args[0]], old.portfolios[args[0]]
            if any(a.lost != b.lost for a, b in zip(old.pools, new.pools)):
                end = "a write-off"
            elif pf.flag:
                end = "a flag" if not before.flag else "the flag kept"
            else:
                end = "the flag cleared" if before.flag else "neither"
            events["liquidation ends in " + end] += 1
            events["the last debt buys the one atom"] += buys_one_atom(old, args, new)
            limited = enough_for(accrue_pools(old, pools_owed(before)), args[0], args[1], args[2])
            events["a liquidation is limited"] += limited is not None and limited < args[3]
            events["a limited liquidation ends in health"] += limited is not None and limited < args[3] and is_healthy(new, pf)
            events["the reserve pays a loss"] += any(b.reserve < a.reserve for a, b in zip(old.pools, new.pools))
            events["the reserve pays all of a loss"] += any(b.lost > a.lost and b.reserve for a, b in zip(old.pools, new.pools))
            events["liquidation clears the debt"] += not pf.debts[args[1]].amount
        for a, b in zip(old.pools, new.pools):
            if a is not b:
                events["pool closes"] += closed(b) and not closed(a)
                events["pool opens again"] += closed(a) and not closed(b)
                events["pool dies"] += bool(b.shares and not entry_value(b) and entry_value(a))
                events["index reaches MAX_INDEX"] += b.index == MAX_INDEX > a.index
                if a.index == MAX_INDEX and not name.startswith(("quote", "donate")):
                    events["operation on a pool at MAX_INDEX"] += 1
        if name in ("tick", "quote_listing", "quote_pool"):
            number = self.rng.randrange(len(new.portfolios))
            tried = self.tested(check_payable, new, number)
            if isinstance(tried, PropertyFailed):
                record = self.failures[str(tried).split(":")[0]]
                record[2] = record[2] or (new, "check_payable", (number,))
            else:
                events["full liquidations tried"] += tried
            stake = self.flows.randrange(len(new.stakes))
            left = self.tested(check_exit, new, stake)
            if isinstance(left, PropertyFailed):
                record = self.failures[str(left).split(":")[0]]
                record[2] = record[2] or (new, "check_exit", (stake,))
            else:
                events["an exit: " + left] += 1
        for number in range(len(new.portfolios)) if name in ("mark", "tick", "quote_listing", "quote_pool") else ():
            tried = self.tested(check_flag_can_end, new, number)
            if isinstance(tried, PropertyFailed):
                record = self.failures[str(tried).split(":")[0]]
                record[2] = record[2] or (new, "check_flag_can_end", (number,))
            else:
                events["ends of a flag tried"] += tried

    WANTED = (
        "liquidation ends in a write-off", "liquidation ends in a flag", "liquidation ends in neither",
        "liquidation ends in the flag cleared", "pool closes", "pool dies", "index reaches MAX_INDEX",
        "operation on a pool at MAX_INDEX", "crash", "recovery", "quote stale", "quote expired", "quote future",
        "quote malformed", "full liquidations tried", "ends of a flag tried",
        "the last debt buys the one atom", "an open pool has more at stake", "a liquidation is limited",
        "a limited liquidation ends in health", "the reserve pays a loss", "the reserve pays all of a loss", "quote jumped", "settled quotes",
        "a pool has less than its window began with", "an exit: paid", "an exit: " + OVER_OUTFLOW)

    def missing(self) -> list[str]:
        wanted = [name for name in self.OPERATIONS if self.resets or name not in RESETS]
        never = [f"{name}: ok" for name in wanted if not self.outcomes[name, "ok"]]
        never += [f"refused: {reason}" for reason in (*self.REASONS, *([SETTINGS] if self.resets else [])) if not self.events["refused: " + reason]]
        return never + [event for event in self.WANTED if not self.events[event]]

    def run(self, steps: int) -> None:
        for i in range(steps):
            if i % self.EPISODE == 0:
                self.new_world()
            self.step()


def main(tested=SelfTest) -> int:
    parser = argparse.ArgumentParser(description="Random self-test of the cross-margin reference ledger.")
    parser.add_argument("--steps", type=int, default=20_000)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--resets", action="store_true", help="also change settings")
    options = parser.parse_args()
    test = tested(options.seed, resets=options.resets)
    test.run(options.steps)
    print(f"steps {options.steps}, seed {options.seed}")
    for name in tested.OPERATIONS:
        counts = {reason: n for (op, reason), n in test.outcomes.items() if op == name}
        ok = counts.pop("ok", 0)
        refused = ", ".join(f"{reason} {n}" for reason, n in sorted(counts.items(), key=lambda x: -x[1]))
        print(f"{name}: ok {ok}" + (f"; refused: {refused}" if refused else ""))
    print("events: " + ", ".join(f"{e} {n}" for e, n in sorted(test.events.items()) if not e.startswith("refused")))
    never = test.missing()
    print("never reached: " + (", ".join(never) or "nothing"))
    for key, (count, first, example) in sorted(test.failures.items()):
        print(f"PROPERTY {key} FAILED {count} times, first: {first}\n  {example}")
    if not test.failures:
        print("no property failed")
    return 1 if test.failures or (never and options.steps >= 20_000) else 0


if __name__ == "__main__":
    sys.exit(main())
