#!/usr/bin/env python3
"""Tests the lending circle's ELF, a program around the kernel, against the reference ledger.

    test_circle.py --elf CIRCLE.so --runner litesvm [--steps N] [--seed N] [--token-program p-token|spl-token]
    test_circle.py --elf CIRCLE.so --runner validator --rpc http://127.0.0.1:PORT [--steps N] [--seed N]

First come scenes: what a creation refuses, who may do what, and other accounts than the right ones. Then random steps
in random circles, many of them just at a limit or one atom beyond it. The circle has to accept exactly what the ledger
accepts, and then every byte of its account and every balance has to be what the ledger says. A sample of the accepted
transactions is sent before with one thing wrong each, and all of those have to be refused.

Local tests of an experimental program, and no evidence that it is safe for real funds.
"""
import argparse
import collections
import hashlib
import pathlib
import random
import sys
from dataclasses import replace

sys.path[:0] = [str(pathlib.Path(__file__).resolve().parents[3] / folder) for folder in ("tests",)]
import cross_margin_reference as ref  # noqa: E402
from chain import Chain, Mismatch, Validator, b58, u  # noqa: E402

SIZE, SEATS, U64 = 1384, 16, ref.U64_MAX
CREATE, RESET, PRICE, JOIN, SUPPLY, REDEEM, DEPOSIT, WITHDRAW, BORROW, REPAY, LIQUIDATE, FLAG, UNFLAG = range(13)
NAMES = ("create", "reset", "price", "join", "supply", "redeem", "deposit", "withdraw", "borrow", "repay", "liquidate",
         "flag", "unflag")
CASH, COLLATERAL = "cash", "collateral"
# Which tokens move, and whether they come in
MOVES = {SUPPLY: (CASH, True), REDEEM: (CASH, False), DEPOSIT: (COLLATERAL, True), WITHDRAW: (COLLATERAL, False),
         BORROW: (CASH, False), REPAY: (CASH, True), LIQUIDATE: (CASH, True)}
NOT_SIGNED, NO_CIRCLE, NOT_EMPTY, NOT_OWNER, NO_SEAT, FULL, WRONG_VAULT, UNSAFE_VAULT, WRONG_PROGRAM = 3, 4, 5, 6, 7, 8, 9, 10, 11
SETTINGS, SENSELESS = 21, 12
# Why the circle refuses what is wrong with a transaction, where it is the circle that has to
WHY = {"without a signature": NOT_SIGNED, "a seat that isn't there": NO_SEAT, "a seat far away": NO_SEAT,
       "another's seat": NO_SEAT, "the circle's owner on a member's seat": NO_SEAT, "the other vault": WRONG_VAULT, "its own account as the vault": WRONG_VAULT,
       "someone's account as the vault": WRONG_VAULT, "another circle's vault": WRONG_VAULT, "another token program": WRONG_PROGRAM,
       "no token program": 2, "oneself": NO_SEAT, "nobody": NO_SEAT, "a kind that isn't there": 1, "too long": 1, "too short": 1, "one account": 2}
NEEDED = {name: 100 for name in NAMES[1:]} | {
    "refused reset": 30, "refused borrow": 100, "refused withdraw": 30, "refused liquidate": 30, "refused flag": 30, "refused unflag": 30, "unflag": 30, "written off": 10,
    "flagged": 5, "flag cleared": 30, "paid by a reserve": 3, "refused by a settings change": 5, "at the limit": 200,
    "one beyond the limit": 200, "an atom more than a liquidation gives": 30}


def settings(l, p):
    """The 104 bytes of a listing's and a pool's settings. The least bonus is 0, and nothing limits what leaves the pool."""
    return (u(l.initial, 2) + u(l.maintenance, 2) + u(l.bonus, 2) + u(p.weight, 2) + u(p.kink, 2) + u(p.cut, 2)
            + u(p.base, 4) + u(p.slope_1, 4) + u(p.slope_2, 4) + u(l.max_price) + u(l.max_age) + u(l.expiry) + u(l.cap)
            + u(p.debt_cap) + u(p.loss_limit) + u(p.min_debt) + u(p.max_price) + u(p.max_age) + u(p.expiry))


class Circle:
    """A circle on the chain, and the ledger's world with one listing, one pool, and a portfolio and a stake a seat"""

    def __init__(self, chain, name, listing, pool, now=10**7):
        self.chain, self.name, self.members = chain, name, []
        self.owner, self.book = f"{name}.owner", f"{name}.book"
        self.w = chain.advance(ref.World((listing,), (pool,), now=now), 0)
        chain.put(self.book, "@program", bytes(SIZE))
        authority, self.bump = chain.authority(self.book)
        for kind in (COLLATERAL, CASH):
            chain.token(f"{name}.{kind}.vault", f"{name}.{kind}", authority, 0)

    def make(self):
        reply = self.chain.send(*self.creation())
        if not reply["ok"]:
            raise Mismatch(f"no circle: {reply['err']} {reply['logs'][-4:]}")
        self.w = self.chain.landed(self.w, reply)
        self.w = replace(self.w, pools=(replace(self.w.pools[0], last_time=self.w.now),))
        self.compare()
        return self

    def creation(self, l=None, p=None, bump=None, **other):
        l, p = l or self.w.listings[0], p or self.w.pools[0]
        names = {"book": (self.book, True, True), "owner": (self.owner, True, False),
                 COLLATERAL: (f"{self.name}.collateral.vault", False, False), CASH: (f"{self.name}.cash.vault", False, False)}
        return u(CREATE, 1) + settings(l, p) + u(self.bump if bump is None else bump, 1), list((names | other).values())

    def purse(self, who, kind):
        return f"{self.name}.{who}.{kind}"

    def transaction(self, code, *args):
        """The data and the accounts of an instruction. The first of `args` is the seat of whoever asks, if it has one."""
        if code == RESET:
            return u(code, 1) + settings(*args), [(self.book, False, True), (self.owner, True, False)]
        if code == PRICE:
            return u(code, 1) + b"".join(u(x) for x in args), [(self.book, False, True), (self.owner, True, False)]
        if code == JOIN:
            return u(code, 1) + self.chain.key(args[0]), [(self.book, False, True), (self.owner, True, False)]
        if code in (FLAG, UNFLAG):  # Anybody at all may ask. What it has no use for may be anything.
            return u(code, 1) + u(args[0], 1) + bytes((args[0] * 31 + 7 * i) % 256 for i in range(17)), [(self.book, False, True), (args[1], True, False)]
        seat, other, amount, least = args
        who, (kind, _) = self.members[seat], MOVES[code]
        # What an instruction has no use for may be anything.
        other = other if code == LIQUIDATE else (seat * 31 + 7) % 256
        least = least if code in (SUPPLY, REDEEM, LIQUIDATE) else U64 - amount
        return u(code, 1) + u(seat, 1) + u(other, 1) + u(amount) + u(least), [
            (self.book, False, True), (who, True, False), (self.purse(who, kind), False, True),
            (f"{self.name}.{kind}.vault", False, True), (self.book + ".authority", False, False), ("@token", False, False)]

    def after(self, w, code, *args):
        """What the ledger makes of it"""
        if code == RESET:
            w = ref.reset_pool(ref.reset_listing(w, 0, args[0]), 0, args[1])
        elif code == PRICE:
            a, b, c, d = args
            w = ref.quote_pool(ref.quote_listing(w, 0, ref.Quote(True, a, b, w.now)), 0, ref.Quote(True, c, d, w.now))
        elif code == JOIN:
            w = ref.open_stake(ref.open_portfolio(w), 0)
        elif code in (FLAG, UNFLAG):
            w = ref.mark(w, args[0], code == FLAG)
        else:
            seat, other, amount, least = args
            if code == SUPPLY:
                w = ref.supply(w, seat, amount, least)
            elif code == REDEEM:
                w = ref.redeem(w, seat, amount, least)
            elif code == DEPOSIT:
                w = ref.deposit(w, seat, 0, 0, amount)
            elif code == WITHDRAW:
                w = ref.withdraw(w, seat, 0, amount)
            elif code == BORROW:
                w = ref.borrow(w, seat, 0, 0, amount)
            elif code == REPAY:
                w = ref.repay(w, seat, 0, amount)
            else:
                had = w.portfolios[other].held[0].amount
                w = ref.liquidate(w, other, 0, 0, amount, least)
                w = ref.deposit(w, seat, 0, 0, had - w.portfolios[other].held[0].amount)
        return w

    def outcome(self, w, code, *args):
        try:
            return self.after(w, code, *args), None
        except ref.Refused as refusal:
            return w, refusal.reason

    def expected(self):
        key, (l,), (p,) = self.chain.key, self.w.listings, self.w.pools
        quote = lambda q: u(q.low) + u(q.high) + u(q.time)
        out = (b"circle\0\0" + key(self.owner) + key(f"{self.name}.collateral.vault") + key(f"{self.name}.cash.vault")
               + u(self.bump) + u(len(self.members)) + settings(l, p) + u(l.total) + u(p.cash) + u(p.performing)
               + u(p.flagged) + u(p.lost) + u(p.index) + u(p.shares) + u(p.last_time) + u(p.reserve, 16)
               + quote(l.price) + quote(p.price))
        for who, pf, stake in zip(self.members, self.w.portfolios, self.w.stakes):
            out += key(who) + u(pf.held[0].amount) + u(pf.debts[0].amount) + u(stake.shares) + u(int(pf.flag))
        return out + bytes(SIZE - 8 - len(out)) + u(p.room)

    def compare(self):
        vaults = [f"{self.name}.{kind}.vault" for kind in (COLLATERAL, CASH)]
        accounts = self.chain.call("get", names=[self.book, *vaults])
        data, want = bytes.fromhex(accounts[self.book]["data"]), self.expected()
        if data != want:
            at = next(i for i, (a, b) in enumerate(zip(data, want)) if a != b)
            raise Mismatch(f"the circle's byte {at} isn't as in the ledger: {data[at // 8 * 8:][:8].hex()} {want[at // 8 * 8:][:8].hex()}")
        for vault, x in zip(vaults, (self.w.listings[0], self.w.pools[0])):
            held = int.from_bytes(bytes.fromhex(accounts[vault]["data"])[64:72], "little")
            if held != x.vault:
                raise Mismatch(f"{vault} has {held} atoms, and not {x.vault}")
        ref.check(self.w)


class Run:
    def __init__(self, options, chain):
        self.chain, self.rng = chain, random.Random(options.seed)
        self.seen, self.codes, self.units = collections.Counter(), collections.Counter(), {}
        self.every, self.circles = options.wrong_every, 0

    # ---- One instruction

    def refused(self, what, data, accounts, code=None):
        reply = self.chain.send(data, accounts)
        if reply["ok"]:
            raise Mismatch(f"accepted: {what}")
        if code is not None and reply.get("custom") != code:
            raise Mismatch(f"{what} is refused with {reply['err']}, and not {code} {reply['logs'][-4:]}")
        self.seen["wrong"] += 1

    def wrong_ones(self, c, code, data, accounts, other, changes):
        """This transaction, which is a good one, with one thing wrong"""
        def with_(i, *account):
            return data, accounts[:i] + [account] + accounts[i + 1:]

        thief = f"{c.name}.thief"
        self.chain.key(thief)
        yield "without a signature", *with_(1, accounts[1][0], False, False)
        if code not in (FLAG, UNFLAG):
            yield "by someone else", *with_(1, thief, True, False)
        yield "too long", data + b"\0", accounts
        yield "too short", data[:-1], accounts
        yield "one account", data, accounts[:1]
        yield "a kind that isn't there", u(13, 1) + data[1:], accounts
        if changes:
            yield "an account that can't be written", *with_(0, accounts[0][0], False, False)
        if other and code not in (FLAG, UNFLAG):  # which may be fine there too
            yield "another circle", *with_(0, other.book, False, True)
        if code >= SUPPLY:
            yield "a seat that isn't there", data[:1] + u(len(c.members), 1) + data[2:], accounts
            yield "a seat far away", data[:1] + u(255, 1) + data[2:], accounts
        if code in MOVES:
            kind, comes = MOVES[code]
            otherwise = COLLATERAL if kind == CASH else CASH
            who, second = accounts[1][0], (data[1] + 1) % len(c.members)
            if c.members[second] != who:
                yield "another's seat", data[:1] + u(second, 1) + data[2:], accounts
            if who != c.owner:
                yield "the circle's owner on a member's seat", *with_(1, c.owner, True, False)
            yield "the other vault", *with_(3, f"{c.name}.{otherwise}.vault", False, True)
            self.chain.token(f"{thief}.{kind}", f"{c.name}.{kind}", thief, 1 << 40)
            yield "someone's account as the vault", *with_(3, f"{thief}.{kind}", False, True)
            yield "its own account as the vault", *with_(3, *accounts[2])
            yield "another token program", *with_(5, "@system", False, False)
            yield "no token program", data, accounts[:5]
            yield "one account more", data, accounts + [(thief, False, False)]
            if other:
                yield "another circle's vault", *with_(3, f"{other.name}.{kind}.vault", False, True)
                if not comes:
                    yield "another circle's authority", *with_(4, other.book + ".authority", False, False)
            if code == LIQUIDATE:
                yield "oneself", data[:2] + data[1:2] + data[3:], accounts
                yield "nobody", data[:2] + u(len(c.members), 1) + data[3:], accounts

    def do(self, c, code, *args, other=None):
        name = NAMES[code]
        c.w = self.chain.advance(c.w, 0)
        data, accounts = c.transaction(code, *args)
        new, reason = c.outcome(c.w, code, *args)
        kind, comes = MOVES.get(code, (None, False))
        side = lambda w: 0 if kind is None else (w.listings if kind == COLLATERAL else w.pools)[0].vault
        had = 0
        if kind:
            who = c.members[args[0]]
            had = self.chain.tokens(c.purse(who, kind), f"{c.name}.{kind}", who, max(0, side(new) - side(c.w)) if reason is None else 1 << 55)
            if had is None:
                return None
        if reason is None and self.every and self.seen[name] % self.every == 0:
            for what, *wrong in self.wrong_ones(c, code, data, accounts, other, new != c.w):
                self.refused(f"{name} with {what}", *wrong, WHY.get(what))
            c.compare()
        reply = self.chain.send(data, accounts)
        old = self.chain.landed(c.w, reply)
        new, reason = c.outcome(old, code, *args)
        if reply["ok"] != (reason is None):
            raise Mismatch(f"{name} {args}: the ledger says {reason or 'ok'}, the circle {reply.get('err', 'ok')} {reply['logs'][-4:]}")
        self.seen[name if reason is None else f"refused {name}"] += 1
        if reason is None:
            self.units[name] = max(self.units.get(name, 0), reply["cu"])
            if code == JOIN:
                c.members.append(args[0])
            if kind:
                left = int.from_bytes(bytes.fromhex(self.chain.call("get", names=[accounts[2][0]])[accounts[2][0]]["data"])[64:72], "little")
                if left != had + side(old) - side(new):
                    raise Mismatch(f"{name} {args}: the member has {left} atoms afterwards")
            if code == LIQUIDATE:
                was, now = old.portfolios[args[1]], new.portfolios[args[1]]
                self.seen["written off"] += old.pools[0].lost != new.pools[0].lost
                self.seen["paid by a reserve"] += new.pools[0].reserve < old.pools[0].reserve
                self.seen["flagged"] += now.flag and not was.flag
                self.seen["flag cleared"] += was.flag and not now.flag
        else:
            want = ref.kernel_code(reason)
            if reply.get("custom") != want:
                self.codes[f"{name}: {reason} / {reply.get('custom')}"] += 1
                if not 100 <= reply.get("custom", 0) <= 131:
                    raise Mismatch(f"{name} {args}: the ledger says {reason}, the circle {reply['err']} {reply['logs'][-4:]}")
            self.seen["refused by a settings change"] += code == RESET
        c.w = new
        c.compare()
        return reason is None

    # ---- Scenes

    def scenes(self):
        chain = self.chain
        c = Circle(chain, "scene", *GOOD)
        thief = "scene.thief"
        chain.key(thief)
        litesvm = isinstance(chain, Chain) and not isinstance(chain, Validator)

        # Another book has other addresses, and where the bump gives none, Solana stops the program itself.
        def no(what, code, *args, **other):
            self.refused(what, *c.creation(*args, **other), code)

        l, p = GOOD
        no("a circle that doesn't sign", NOT_SIGNED, book=(c.book, False, True))
        no("an owner that doesn't sign", NOT_SIGNED, owner=(c.owner, False, False))
        no("one vault for both", WRONG_VAULT, **{CASH: (f"scene.{COLLATERAL}.vault", False, False)})
        no("the token program as a vault", WRONG_VAULT, **{CASH: ("@token", False, False)})
        chain.token("scene.thief.cash", "scene.cash", thief, 0)
        no("a vault of someone else", UNSAFE_VAULT, **{CASH: ("scene.thief.cash", False, False)})
        no("a book of another program", None, book=("scene.thief.cash", True, True))
        for what, a, b in ((what, replace(l, **x), p) for what, x in (
                ("no weight", dict(initial=0)), ("a loan as large as the maintenance", dict(initial=l.maintenance)),
                ("a bonus above the maintenance", dict(maintenance=9_500, bonus=2_000)), ("no age", dict(max_age=0)),
                ("too large a price", dict(max_price=1 << 56)))):
            no(what, SETTINGS, a, b)
        for what, x in (("a rate above the most", dict(slope_2=ref.MAX_RATE)), ("no least debt", dict(min_debt=0)),
                        ("too large a cut", dict(cut=5_001)), ("a kink at the end", dict(kink=10_000)),
                        ("a loss above the debts", dict(loss_limit=p.debt_cap + 1))):
            no(what, SETTINGS, l, replace(p, **x))
        data, accounts = c.creation()
        self.refused("three accounts", data, accounts[:3], 2)
        self.refused("nothing at all", b"", accounts)
        self.refused("no accounts", data, [])
        if litesvm:
            mint, owner = chain.key("scene.cash"), chain.key(c.book + ".authority")
            token = lambda state=1, delegate=0, closer=0: (
                mint + owner + u(0) + u(delegate, 4) + chain.key(thief) + bytes([state]) + bytes(20) + u(closer, 4) + chain.key(thief))
            for what, data in (("a vault with a delegate", token(delegate=1)), ("a frozen vault", token(state=2)),
                               ("a vault that someone may close", token(closer=1))):
                chain.put("scene.odd", "@token", data)
                for kind in (COLLATERAL, CASH):
                    no(what, UNSAFE_VAULT, **{kind: ("scene.odd", False, False)})
            # A mint has 82 bytes, and an account of several signers 355. Here all else about them is right.
            for size in (82, 164, 166, 355):
                chain.put("scene.odd", "@token", (token() + bytes(355))[:size])
                for kind in (COLLATERAL, CASH):
                    no(f"a vault of {size} bytes", WRONG_VAULT, **{kind: ("scene.odd", False, False)})
            chain.put("scene.odd", thief, token())
            for kind in (COLLATERAL, CASH):
                no("a vault of another program", WRONG_VAULT, **{kind: ("scene.odd", False, False)})
            for size in (0, SIZE - 1, SIZE + 1):
                chain.put("scene.short", "@program", bytes(size))
                no(f"a book of {size} bytes", None, book=("scene.short", True, True))
            authority, bump = chain.authority("scene.other")
            chain.put("scene.other", "@program", bytes(SIZE))
            no("vaults that are for another book", UNSAFE_VAULT, bump=bump, book=("scene.other", True, True))
        wrong = c.creation(bump=(c.bump - 1) % 256)
        self.refused("another bump", *wrong)
        c.make()
        self.refused("a circle that is there already", *c.creation(), NOT_EMPTY)

        if litesvm:
            # The same bytes elsewhere are no circle, and a blank account of the program isn't one yet.
            price = c.transaction(PRICE, *[ref.PRICE_ONE] * 4)
            chain.put("scene.copy", thief, c.expected())
            self.refused("a price in another program's account", price[0], [("scene.copy", False, True), price[1][1]], NO_CIRCLE)
            chain.put("scene.blank", "@program", bytes(SIZE))
            self.refused("a price in a blank account", price[0], [("scene.blank", False, True), price[1][1]], NO_CIRCLE)

        # Who may do what
        a, b = "scene.a", "scene.b"
        for who in (a, b):
            assert self.do(c, JOIN, who)
        first = c.transaction(PRICE, *[ref.PRICE_ONE] * 4)
        self.refused("a price by a member", first[0], [first[1][0], (a, True, False)], NOT_OWNER)
        new = c.transaction(RESET, l, p)
        self.refused("settings by a member", new[0], [new[1][0], (a, True, False)], NOT_OWNER)
        joins = c.transaction(JOIN, thief)
        self.refused("a seat that someone gives themselves", joins[0], [joins[1][0], (thief, True, False)], NOT_OWNER)
        for prices in ((0, 1, 1, 1), (2, 1, 1, 1), (1, 1, 1, 1 << 56), (1, 1, 0, 0)):
            self.refused(f"the prices {prices}", *c.transaction(PRICE, *prices), SENSELESS)
        assert self.do(c, SUPPLY, 0, 0, 10**9, 10**9 - ref.NOBODYS_SHARES)
        assert self.do(c, DEPOSIT, 1, 0, 10**9, 0)
        assert self.do(c, BORROW, 1, 0, 10**6, 0) is False  # Nobody has said a price yet.
        assert self.do(c, PRICE, *[ref.PRICE_ONE] * 4)
        most = 10**9 * l.initial // ref.BPS
        if litesvm:
            assert self.do(c, BORROW, 1, 0, most + 1, 0) is False
        assert self.do(c, BORROW, 1, 0, most * 99 // 100, 0)
        if litesvm:  # Whoever owes is charged for the hour before anything is taken out.
            c.w = self.chain.advance(c.w, 3_600)
            assert self.do(c, PRICE, *[ref.PRICE_ONE] * 4)
            c.w = self.chain.advance(c.w, 60)
            assert self.do(c, WITHDRAW, 1, 0, 1, 0)
        assert self.do(c, LIQUIDATE, 0, 1, 10**9, 0) is False
        assert self.do(c, FLAG, 1, thief) is False
        # The loan stays under stricter settings, and counts by them: now it can be liquidated.
        stricter = replace(l, initial=l.initial // 2, maintenance=l.maintenance // 2), p
        assert self.do(c, RESET, *stricter)
        assert self.do(c, WITHDRAW, 1, 0, 1, 0) is False
        assert self.do(c, LIQUIDATE, 0, 1, 10**8, 0)
        assert self.do(c, RESET, replace(l, cap=1), p) is False  # below what is there
        assert self.do(c, REPAY, 1, 0, U64, 0)
        assert self.do(c, WITHDRAW, 1, 0, c.w.portfolios[1].held[0].amount, 0)
        assert self.do(c, REDEEM, 0, 0, c.w.stakes[0].shares, 0)
        # The owner gets a seat as well, and one member the last seat besides the first.
        for i in range(2, SEATS):
            assert self.do(c, JOIN, {SEATS - 2: c.owner, SEATS - 1: a}.get(i, f"scene.m{i}"))
        self.refused("a seat too many", *c.transaction(JOIN, thief), FULL)
        owners, last = SEATS - 2, SEATS - 1
        assert self.do(c, SUPPLY, owners, 0, 10**9, 0)
        assert self.do(c, RESET, l, p)
        assert self.do(c, DEPOSIT, last, 0, 10**9, 0)
        assert self.do(c, BORROW, last, 0, most * 99 // 100, 0)
        for seat in (owners, last):  # neither the owner's seat nor another of one's own gives a right to this one
            data, accounts = c.transaction(WITHDRAW, 1, 0, 1, 0)
            self.refused("a member's seat", data, [accounts[0], (c.members[seat], True, False)] + accounts[2:], NO_SEAT)
        assert self.do(c, RESET, *stricter)
        assert self.do(c, LIQUIDATE, 0, last, 10**8, 0)  # one's own other seat
        assert self.do(c, REPAY, last, 0, U64, 0)
        assert self.do(c, WITHDRAW, last, 0, c.w.portfolios[last].held[0].amount, 0)
        assert self.do(c, WITHDRAW, 0, 0, c.w.portfolios[0].held[0].amount, 0)
        assert self.do(c, REDEEM, owners, 0, c.w.stakes[owners].shares, 0)
        # The price of the collateral falls and comes back. A stranger flags the loan, and takes the flag off again.
        assert self.do(c, RESET, l, p)
        assert self.do(c, DEPOSIT, 1, 0, 10**9, 0) and self.do(c, SUPPLY, 0, 0, 10**9, 0) and self.do(c, BORROW, 1, 0, 10**8, 0)
        assert self.do(c, UNFLAG, 1, thief) is False
        assert self.do(c, PRICE, *[ref.PRICE_ONE // 20] * 2, *[ref.PRICE_ONE] * 2)
        assert self.do(c, FLAG, 1, thief)
        assert self.do(c, FLAG, 1, thief) is False
        assert self.do(c, UNFLAG, 1, thief) is False
        assert self.do(c, PRICE, *[ref.PRICE_ONE] * 4)
        assert self.do(c, WITHDRAW, 1, 0, 1, 0) is False
        assert self.do(c, UNFLAG, 1, thief)
        assert self.do(c, WITHDRAW, 1, 0, 1, 0)
        self.other = c

    # ---- Random steps

    def new_circle(self):
        r = self.rng
        self.circles += 1
        at = lambda: max(1000, r.randint(1, 999) * 10 ** r.randint(0, 5) * ref.PRICE_ONE // 1000)
        self.true = [at(), at()]
        self.size = r.randint(10**9, 10**14)  # about what a circle has, in units of the prices
        listing, pool = self.settings()
        c = Circle(self.chain, f"c{self.circles}", listing, pool).make()
        for i in range(r.choice([r.randint(2, 5)] * 3 + [SEATS])):
            self.do(c, JOIN, self.newcomer(c))
        self.price(c)
        self.do(c, SUPPLY, 0, 0, self.atoms(1, 3), 0)
        for i in range(1, len(c.members)):
            self.do(c, DEPOSIT, i, 0, self.atoms(0, 2), 0)
        return c

    def newcomer(self, c):
        """Now and then somebody who has a seat, or the owner"""
        return self.rng.choice([f"{c.name}.m{len(c.members)}"] * 6 + [c.owner] + c.members[:1])

    def settings(self):
        r = self.rng
        bonus = r.choice((0, 500, r.randint(0, 2_000)))
        maintenance = r.randint(3_000, min(9_500, ref.BPS * ref.BPS // (ref.BPS + bonus)))
        cap = self.atoms(1, r.randint(3, 40))
        age = lambda: (lambda n: dict(max_age=n, expiry=r.randint(n + 600, 2_592_000)))(r.choice((60, 3_600, 604_800)))
        base, slope = r.randint(0, 5_000), r.randint(0, 20_000)
        limit = lambda at: min(ref.PRICE_LIMIT - 1, at * r.randint(100, 400) // 100)
        return (
            ref.Listing(initial=r.randint(maintenance * 3 // 4, maintenance - 1), maintenance=maintenance, bonus=bonus, least_bonus=0,
                        max_price=limit(self.true[0]), cap=self.atoms(0, r.randint(3, 40)), **age()),
            ref.Pool(weight=r.choice((ref.BPS, r.randint(ref.BPS, 20_000))), max_price=limit(self.true[1]), base=base,
                     kink=r.randint(1, 9_999), slope_1=slope, slope_2=r.randint(0, ref.MAX_RATE - base - slope), debt_cap=cap,
                     loss_limit=cap * r.choice((0, 5, 100)) // 100, min_debt=max(1, cap // r.choice((50, 10_000, 1 << 50))),
                     last_time=0, cut=r.choice((0, 1_000, 5_000)), window=1, **age()))

    def atoms(self, side, factor):
        return max(2_000, min(1 << 55, self.size * factor * ref.PRICE_ONE // self.true[side]))

    def price(self, c):
        spread = self.rng.choice((0, 0, 50, 500))
        sides = []
        for at in self.true:
            sides += [max(1, at * (10_000 - spread) // 10_000), min(ref.PRICE_LIMIT - 1, at * (10_000 + spread) // 10_000 + 1)]
        return self.do(c, PRICE, *sides)

    def step(self, c):
        r, w = self.rng, c.w
        seat = r.randrange(len(c.members))
        pf, p = w.portfolios[seat], w.pools[0]
        kind = r.choices(("tick", "move", "price", RESET, JOIN, SUPPLY, REDEEM, DEPOSIT, WITHDRAW, BORROW, REPAY, LIQUIDATE, "donate", "crash", UNFLAG),
                         (8, 6, 10, 4, 2, 8, 8, 8, 10, 18, 8, 22, 1, 4, 4))[0]
        if kind == "tick":
            c.w = self.chain.advance(w, r.choice((1, 60, 3_600, 86_400, r.randint(1, 10**6))))
        elif kind == "move":
            side = r.choice((0, 0, 0, 1))
            self.true[side] = max(1, min(ref.PRICE_LIMIT // 8, self.true[side] * r.choice((1, 30, 60, 70, 80, 90, 95, 105, 110, 130, 300)) // 100))
            self.price(c)
        elif kind == "price":
            self.price(c)
        elif kind == RESET:
            l, q = self.settings()
            if r.random() < 0.5:  # not much else than before
                l, q = replace(w.listings[0], cap=l.cap), replace(p, slope_2=q.slope_2 // 2, loss_limit=q.loss_limit, debt_cap=q.debt_cap,
                                                                 min_debt=min(q.min_debt, p.min_debt))
                q = replace(q, base=min(q.base, 5_000), slope_1=min(q.slope_1, 20_000))
                if ref.bad_settings(ref.World((l,), (q,))):
                    return
            self.do(c, RESET, l, q)
        elif kind == JOIN:
            if len(c.members) < SEATS:
                self.do(c, JOIN, self.newcomer(c))
        elif kind == "crash":  # A liquidation gets all of somebody's collateral, and doesn't pay all of the debt.
            owing = [i for i, x in enumerate(w.portfolios) if x.debts[0].amount]
            if owing:
                other, was = r.choice(owing), self.true[0]
                self.true[0] = max(1, was // 10 ** r.randint(1, 3))
                self.price(c)
                if r.random() < 0.8:
                    self.do(c, FLAG, other, r.choice(c.members + [f"{c.name}.passer"]), other=self.other)
                    if r.random() < 0.7:  # and the price comes back before anybody liquidates
                        self.true[0] = was
                        self.price(c)
                        if r.random() < 0.5:
                            self.do(c, UNFLAG, other, r.choice(c.members), other=self.other)
                        return
                l, q = c.w.listings[0], c.w.pools[0]  # Nobody pays more than what they get is worth.
                worth = c.w.portfolios[other].held[0].amount * ref.collateral_price(l) // max(1, ref.debt_price(q))
                self.do(c, LIQUIDATE, r.choice([i for i in range(len(c.members)) if i != other]), other, worth * r.choice((1, 1, 2)) + 1, 0,
                        other=self.other)
                self.true[0] = was
                self.price(c)
        elif kind == UNFLAG:
            flagged = [i for i, x in enumerate(w.portfolios) if x.flag]
            self.do(c, r.choice((FLAG, UNFLAG, UNFLAG, UNFLAG)), r.choice(flagged) if flagged and r.random() < 0.9 else seat, r.choice(c.members), other=self.other)
        elif kind == "donate":
            side = r.choice((COLLATERAL, CASH))
            place = "listings" if side == COLLATERAL else "pools"
            x = getattr(w, place)[0]
            c.w = replace(w, **{place: (replace(x, vault=x.vault + 7),)})
            self.chain.token(f"{c.name}.{side}.vault", f"{c.name}.{side}", c.book + ".authority", x.vault + 7)
            c.compare()
            self.seen["donated"] += 1
        else:
            other, least = 0, 0
            owing = [i for i, x in enumerate(w.portfolios) if x.debts[0].amount]
            if kind == REPAY and r.random() < 0.95:
                if not owing:
                    return
                seat = r.choice(owing)
                pf = w.portfolios[seat]
            if kind == LIQUIDATE:
                if r.random() < 0.9:  # mostly one that may be liquidated
                    ripe = ref.accrue_pools(w, [0])
                    owing = [i for i in owing if ref.may_liquidate(ripe, w.portfolios[i])]
                if not owing:
                    return
                other = r.choice(owing)
                seat = r.choice([i for i in range(len(c.members)) if i != other])
            debt = ref.owed(pf.debts[0].amount, p.index)
            most = {SUPPLY: self.atoms(1, 5), REDEEM: w.stakes[seat].shares, DEPOSIT: self.atoms(0, 5), WITHDRAW: pf.held[0].amount,
                    BORROW: p.cash, REPAY: debt * 2, LIQUIDATE: p.debt_cap}[kind]
            way = r.random()
            if way < (0.8 if kind == BORROW else 0.35) and kind in (REDEEM, DEPOSIT, WITHDRAW, BORROW, SUPPLY):
                low = p.min_debt if kind == BORROW else ref.NOBODYS_SHARES + 1 if kind == SUPPLY else 1
                if c.outcome(w, kind, seat, other, low, 0)[1] is None and low <= most:
                    ok = lambda n: c.outcome(w, kind, seat, other, n, 0)[1] is None
                    high = most
                    while low < high:
                        mid = (low + high + 1) // 2
                        low, high = (mid, high) if ok(mid) else (low, mid - 1)
                    beyond = r.random() < 0.3
                    self.seen["one beyond the limit" if beyond else "at the limit"] += 1
                    self.do(c, kind, seat, other, min(U64, low + beyond), 0, other=self.other)
                    return
            amount = r.choice((most, r.randint(0, most), r.randint(0, most), r.randint(0, min(most, 1_000)), U64 if kind in (REPAY, LIQUIDATE) else most))
            if r.random() < 0.1:
                least = r.randint(0, amount * 2) if amount < U64 // 2 else r.randint(0, 1 << 50)
            if kind == LIQUIDATE and r.random() < 0.6:  # just what the liquidator gets, or an atom more
                new, reason = c.outcome(w, kind, seat, other, amount, 0)
                more = r.choice((0, 1))
                least = 0 if reason else new.portfolios[seat].held[0].amount - w.portfolios[seat].held[0].amount + more
                self.seen["an atom more than a liquidation gives"] += more and not reason
            self.do(c, kind, seat, other, amount, least, other=self.other)

    def run(self, steps, each):
        c = None
        for i in range(steps):
            if i % each == 0:
                self.other, c = c or self.other, self.new_circle()
            self.step(c)


GOOD = (ref.Listing(7_500, 8_000, 500, 0, 4 * ref.PRICE_ONE, 3_600, 86_400, 10**15),
        ref.Pool(ref.BPS, 4 * ref.PRICE_ONE, 3_600, 86_400, 100, 8_000, 2_000, 30_000, 10**15, 10**14, 1_000, 0, 1_000, window=1))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--elf", required=True)
    parser.add_argument("--runner", required=True)
    parser.add_argument("--rpc")
    parser.add_argument("--steps", type=int, default=5000)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--each", type=int, default=200, help="steps in one circle")
    parser.add_argument("--wrong-every", type=int, default=20, help="tries wrong variants of one in so many")
    parser.add_argument("--token-program", default="p-token", choices=("p-token", "spl-token"))
    options = parser.parse_args()
    elf = hashlib.sha256(pathlib.Path(options.elf).read_bytes()).hexdigest()
    if options.rpc:
        chain = Validator(options.runner, options.rpc)
        chain.funds = 2**57  # 16 members of a circle share a mint.
        if chain.hello["program_info"].get("elf_sha256") != elf:
            sys.exit(f"the validator has another program: {chain.hello['program_info']}")
        print(f"{elf}, validator {chain.hello['validator_version']}")
    else:
        chain = Chain(options.runner, options.elf, options.token_program)
        print(f"{elf}, {chain.hello['token_program']}")
    run = Run(options, chain)
    try:
        run.scenes()
        run.run(options.steps, options.each)
    except Mismatch as e:
        sys.exit(f"MISMATCH in circle {run.circles} after {sum(run.seen.values())} steps: {e}")
    print(f"{options.steps} steps in {run.circles} circles: " + ", ".join(f"{k} {n}" for k, n in sorted(run.seen.items())))
    print("compute units at most: " + ", ".join(f"{k} {n}" for k, n in run.units.items()))
    if run.codes:
        print("refused for another reason: " + ", ".join(f"{k} {n}" for k, n in run.codes.most_common(8)))
    thin = {k: run.seen[k] for k, n in NEEDED.items() if run.seen[k] < n}
    if options.steps >= 20_000 and thin:
        sys.exit(f"too few of: {thin}")


if __name__ == "__main__":
    main()
