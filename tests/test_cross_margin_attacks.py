#!/usr/bin/env python3
"""Economic attacks on the cross-margin specification, run on its reference ledger.

Most of them worked against revisions 2 to 4 of the specification, beyond what it admitted. A quote
unit is worth 10^-6 dollars here, and an atom of each asset is worth one at par. Run it with
`python3 tests/test_cross_margin_attacks.py`.
"""
import unittest
from dataclasses import replace

from cross_margin_reference import (
    BPS, PRICE_ONE, Listing, Pool, Quote, Refused, World, accrue_pools, bad_settings, borrow, check, closed, deposit,
    insolvent, liquidatable, liquidate, mark, open_portfolio, open_stake, owed, quote_listing,
    quote_pool, redeem, repay, supply, tick, withdraw)

D = 10**6
PAR = PRICE_ONE
ALL = 2**64 - 1


def listing(cap, initial=8_000, maintenance=8_500, max_price=PAR):
    return Listing(initial, maintenance, 500, 500, max_price, 150, 9_000, cap, quote(PAR))


def pool(loss_limit, debt_cap=5 * 10**6 * D, max_price=PAR, price=PAR, rate=0):
    return Pool(BPS, max_price, 150, 9_000, rate, 8_000, 0, 0, debt_cap, loss_limit, D, 0, price=quote(price))


def quote(price, time=0):
    return Quote(True, price, price, time)


def world(listings, pools, supplied):
    w = World(tuple(listings), tuple(pools))
    assert not bad_settings(w), bad_settings(w)
    for k, a in enumerate(supplied):
        w = supply(open_stake(w, k), k, a, 0)
    return w


def last(w):
    return len(w.portfolios) - 1


def most(works, high):
    """The largest n up to `high` for which `works(n)` isn't refused."""
    low = 0
    while low < high:
        n = (low + high + 1) // 2
        try:
            works(n)
            low = n
        except Refused:
            high = n - 1
    return low


class Attacks(unittest.TestCase):
    def liar(self, others=0):
        """Rounds with worthless collateral: borrow at par, take most of it back at nearly 0 for nearly
        nothing, and clear the flag at par again. Gives the world and the thief's gain."""
        cap = 10**6 * D
        w = world([listing(cap, 1_000, 2_000)] * (1 + others), [pool(50_000 * D)], [3 * 10**6 * D])
        gain = 0
        for _ in range(1_000):
            try:
                w = open_portfolio(quote_listing(w, 0, quote(PAR)))
                i, a = last(w), min(400_000 * D, cap - w.listings[0].total)
                debt = a // 10 - 10
                w = borrow(deposit(w, i, 0, 0, a), i, 0, 0, debt)
                if others:
                    w = deposit(w, i, 1, 1, debt * 107 // 100)
                w = quote_listing(w, 0, quote(1))
                paid = max(1, (a - 1) // PAR * BPS // 10_500)
                gain += debt
                w = liquidate(w, i, 0, 0, paid, 0)
                gain -= paid
                self.assertNotEqual(w.portfolios[i].flag, bool(others))
                w = quote_listing(w, 0, quote(PAR))
                top_up = debt * 106 // 100
                if not others and top_up <= cap - w.listings[0].total:
                    w = deposit(w, i, 0, 0, top_up)
                    with self.assertRaises(Refused):
                        mark(w, i, False)
            except Refused:
                break
            check(w)
        return w, gain

    def test_lying_listing_closes_the_pool(self):
        w, gain = self.liar()
        self.assertTrue(closed(w.pools[0]))
        self.assertLessEqual(gain, 50_000 * D + 10**6 * D * 1_000 // BPS)

    def test_two_lying_listings_stay_within_their_exposure(self):
        w, gain = self.liar(others=1)
        self.assertGreater(gain, 2 * 10**6 * D * 1_000 // BPS)  # so `initial` doesn't bound it
        self.assertLessEqual(gain, 50_000 * D + 2 * 10**6 * D)

    def test_a_stale_price_opens_no_exit(self):
        w = world([listing(10**7 * D)], [pool(10**5 * D)], [1_500_000 * D])
        w = supply(open_stake(w, 0), 1, 500_000 * D, 0)
        for a, b in ((2_000_000, 600_000), (1_200_000, 900_000)):
            w = open_portfolio(w)
            w = borrow(deposit(w, last(w), 0, 0, a * D), last(w), 0, 0, b * D)
        w = liquidate(quote_listing(w, 0, quote(1)), 1, 0, 0, D // 100, 0)
        self.assertTrue(w.portfolios[1].flag)
        shares = w.stakes[1].shares
        before = w.pools[0].cash - redeem(w, 1, shares, 0).pools[0].cash
        w = tick(w, 151)
        with self.assertRaises(Refused):
            mark(w, 1, False)
        after = w.pools[0].cash - redeem(w, 1, shares, 0).pools[0].cash
        self.assertEqual(before, after)

    def test_no_loan_above_max_price(self):
        """The pool's asset trades at 3 and its limit is 2, so the debt would count for too little."""
        w = world([listing(10**7 * D)], [pool(50_000 * D, max_price=2 * PAR, price=3 * PAR)], [3 * 10**6 * D])
        w = deposit(open_portfolio(w), 0, 0, 0, 10**6 * D)
        with self.assertRaises(Refused):
            borrow(w, 0, 0, 0, D)
        w = quote_pool(w, 0, quote(2 * PAR))
        self.assertGreater(most(lambda n: borrow(w, 0, 0, 0, n), 10**6 * D), 399_000 * D)

    def test_a_stale_listing_hides_no_loss(self):
        """Listing 1 is honest and stale, and could be worth twice as much as it was quoted. Beside
        it, listing 0 lies."""
        cap, limit = 10**6 * D, 50_000 * D
        w = world([listing(cap, 1_000, 2_000), listing(10**7 * D, max_price=2 * PAR)], [pool(limit)], [4 * 10**6 * D])
        w = tick(w, 200)
        w, rounds = quote_pool(w, 0, quote(PAR, 200)), 0
        w = quote_listing(w, 1, quote(PAR, 200))
        while True:
            try:
                w = open_portfolio(quote_listing(w, 0, quote(PAR, w.now)))
                i, a = last(w), cap - w.listings[0].total
                debt = a // 10 - 10
                w = borrow(deposit(w, i, 0, 0, a), i, 0, 0, debt)
                w = deposit(w, i, 1, 1, debt * 53 // 100)
                w = quote_listing(w, 0, quote(1, w.now))
                self.assertTrue(insolvent(w, w.portfolios[i]))
                late = quote_pool(quote_listing(tick(w, 151), 0, quote(1, w.now + 151)), 0, quote(PAR, w.now + 151))
                self.assertTrue(insolvent(late, late.portfolios[i]))
                w = liquidate(w, i, 0, 0, max(1, (a - 1) // PAR * BPS // 10_500), 0)
            except Refused:
                break
            rounds += 1
        self.assertEqual(rounds, 1)
        self.assertTrue(closed(w.pools[0]))

    def test_a_stale_debt_hides_no_loss(self):
        """The debt of an insolvent portfolio goes stale, and its price expires. Up to revision 11 that hid the loss."""
        w = world([listing(10**7 * D)], [pool(10**5 * D)], [10**6 * D])
        w = borrow(deposit(open_portfolio(w), 0, 0, 0, 10**6 * D), 0, 0, 0, 700_000 * D)
        w = tick(w, 151)
        w = quote_listing(w, 0, quote(PAR // 2, 151))
        self.assertTrue(mark(w, 0, True).portfolios[0].flag)
        late = tick(w, 9_000)
        self.assertTrue(mark(quote_listing(late, 0, quote(PAR // 2, late.now)), 0, True).portfolios[0].flag)

    def test_a_price_above_the_limit_hides_no_loss(self):
        """What is owed trades at three times its pool's limit. Up to revision 11 the loss didn't show."""
        w = world([listing(10**7 * D)], [pool(10**5 * D)], [10**6 * D])
        w = borrow(deposit(open_portfolio(w), 0, 0, 0, 10**6 * D), 0, 0, 0, 700_000 * D)
        w = quote_pool(w, 0, quote(3 * PAR))
        self.assertTrue(mark(w, 0, True).portfolios[0].flag)

    def test_a_dust_debt_flags_no_sound_loan(self):
        """A token whose price lies without end, of which a sound borrower owes a dollar's worth. Its loss counts for four
        times the pool's limit at most, so there is no flag, and the big pool stays open."""
        w = world([listing(10**7 * D)], [pool(10**5 * D), pool(D, debt_cap=10**4 * D)], [10**6 * D, 10**4 * D])
        w = deposit(open_portfolio(w), 0, 0, 0, 10**6 * D)
        w = borrow(borrow(w, 0, 0, 0, 790_000 * D), 0, 1, 1, D)
        w = quote_pool(w, 1, quote((1 << 56) - 1))
        self.assertFalse(insolvent(w, w.portfolios[0]))
        with self.assertRaises(Refused):
            mark(w, 0, True)
        with self.assertRaises(Refused):
            liquidate(w, 0, 0, 0, ALL, 0)

    def test_lenders_pay_no_more_than_the_least_bonus(self):
        """Collateral and debt are both 900, the bonus is 5% and the least one 1%."""
        lost = []
        for least in (100, 500):
            w = world([replace(listing(10**7 * D, max_price=2 * PAR), least_bonus=least)], [pool(10**5 * D)], [10**6 * D])
            w = borrow(deposit(open_portfolio(quote_listing(w, 0, quote(2 * PAR))), 0, 0, 0, 900 * D), 0, 0, 0, 900 * D)
            w = liquidate(quote_listing(w, 0, quote(PAR)), 0, 0, 0, 900 * D * BPS // (BPS + least) + 1, 0)
            lost.append(w.pools[0].lost / D)
        self.assertAlmostEqual(lost[0], 8.9, 1)
        self.assertAlmostEqual(lost[1], 42.9, 1)

    def test_a_window_bounds_a_theft(self):
        """The collateral's price lies, and the thief lends too. An hour lets go no more than the pool's outflow."""
        limit = 50_000 * D
        w = world([listing(10**9 * D)], [replace(pool(10**5 * D), outflow=limit, room=limit, window=3_600)], [10**6 * D])
        w = tick(w, 3_600)
        w = quote_pool(quote_listing(w, 0, quote(PAR, w.now)), 0, quote(PAR, w.now))
        w = supply(open_stake(w, 0), 1, 10**5 * D, 0)
        w = deposit(open_portfolio(w), 0, 0, 0, 10**9 * D)
        full = w.pools[0].cash
        w = borrow(w, 0, 0, 0, 90_000 * D)
        w = redeem(w, 1, most(lambda n: redeem(w, 1, n, 0), w.stakes[1].shares), 0)
        for go in (lambda: borrow(w, 0, 0, 0, D), lambda: redeem(w, 1, 1, 0)):
            with self.assertRaises(Refused):
                go()
        out = full - w.pools[0].cash
        self.assertEqual(out, 10**5 * D + limit)  # What the thief had brought, and the outflow

    def test_interest_raises_what_a_lying_pool_can_take(self):
        """Accepted in section 10: at the highest rate the debt grows until the index stops at 128."""
        small = 10_000 * D
        w = world([listing(10**7 * D)], [pool(10**5 * D), pool(small, debt_cap=small, rate=10**5)], [3 * 10**6 * D, small])
        w = borrow(deposit(open_portfolio(w), 0, 0, 0, 2_500_000 * D), 0, 1, 1, small)
        for _ in range(100):
            w = accrue_pools(tick(w, 5 * 10**5), [1])
        w = quote_listing(w, 0, quote(PAR, w.now))
        w = quote_pool(quote_pool(w, 0, quote(PAR, w.now)), 1, quote(1, w.now))
        w = quote_pool(borrow(w, 0, 0, 0, 1_999_000 * D), 1, quote(PAR, w.now))
        before = w.listings[0].total
        taken = before - liquidate(w, 0, 1, 0, ALL, 0).listings[0].total
        self.assertGreater(taken, 127 * small)
        self.assertLessEqual(taken, 128 * small * 105 // 100 + 200)

    def test_a_flag_goes_when_maintenance_is_back(self):
        """A price that dips for one second can't keep a pool closed."""
        w = world([listing(10**7 * D)], [pool(10**5 * D)], [10**6 * D])
        w = borrow(deposit(open_portfolio(w), 0, 0, 0, 760_000 * D), 0, 0, 0, 607_900 * D)
        w = mark(quote_listing(w, 0, quote(PAR // 2)), 0, True)
        self.assertTrue(closed(w.pools[0]))
        w = mark(quote_listing(w, 0, quote(PAR * 998 // 1_000)), 0, False)
        self.assertFalse(closed(w.pools[0]))

    def test_lying_pool_costs_another_its_loss_limit(self):
        """Pool 1's token is worthless. It is quoted low to borrow it, and high to repay it."""
        limit, small = 100_000 * D, 10_000 * D
        w = world([listing(10**7 * D)], [pool(limit), pool(small, debt_cap=small)], [3 * 10**6 * D, 2 * small])
        rounds = 0
        while True:
            try:
                w = open_portfolio(quote_pool(w, 1, quote(1)))
                i, held = last(w), small * 105 // 100
                w = borrow(deposit(w, i, 0, 0, held), i, 1, 1, small)
                w = borrow(w, i, 0, 0, held * 8 // 10 - 3_000)
                w = liquidate(quote_pool(w, 1, quote(PAR)), i, 1, 0, ALL, 0)
            except Refused:
                break
            check(w)
            rounds += 1
        self.assertGreater(rounds, 5)
        self.assertTrue(closed(w.pools[0]))
        self.assertLessEqual(w.pools[0].lost, limit + small * 12 // 10)

    def test_one_atom_of_collateral_can_be_too_much(self):
        """Accepted in section 13: a token without decimals, whose atom is worth 100 dollars."""
        dear = 100 * D * PAR
        w = world([Listing(4_500, 5_000, 500, 500, 2 * dear, 150, 9_000, 100, quote(dear))], [pool(10**6 * D)], [10**9])
        w = borrow(deposit(open_portfolio(w), 0, 0, 0, 1), 0, 0, 0, 44 * D)
        w = quote_listing(w, 0, quote(dear * 80 // 100))
        self.assertTrue(liquidatable(w, w.portfolios[0]))
        self.assertFalse(insolvent(w, w.portfolios[0]))
        with self.assertRaises(Refused):
            liquidate(w, 0, 0, 0, ALL, 0)
        w = quote_listing(w, 0, quote(dear * 46 // 100))
        w = liquidate(w, 0, 0, 0, ALL, 0)
        self.assertEqual(w.pools[0].lost, 0)

    def test_a_newcomer_gains_nothing_from_a_flag(self):
        """Supply while a debt is flagged, let it be repaid, and leave."""
        w = world([listing(10**7 * D)], [pool(10**6 * D)], [10**6 * D])
        w = borrow(deposit(open_portfolio(w), 0, 0, 0, 10**6 * D), 0, 0, 0, 700_000 * D)
        w = mark(quote_listing(w, 0, quote(PAR // 2)), 0, True)
        w = supply(open_stake(w, 0), 1, 500_000 * D, 0)
        w = mark(quote_listing(w, 0, quote(PAR)), 0, False)
        out = w.pools[0].cash - redeem(w, 1, w.stakes[1].shares, 0).pools[0].cash
        self.assertLessEqual(out, 500_000 * D)

    def test_no_supply_to_a_closed_pool(self):
        """A newcomer would pay the whole price for a pool with a loss that is known."""
        w = world([listing(10**7 * D)], [pool(10**5 * D)], [10**6 * D])
        w = borrow(deposit(open_portfolio(w), 0, 0, 0, 10**6 * D), 0, 0, 0, 700_000 * D)
        w = open_stake(mark(quote_listing(w, 0, quote(PAR // 2)), 0, True), 0)
        with self.assertRaises(Refused):
            supply(w, 1, 100_000 * D, 0)

    def test_a_flag_is_never_stuck(self):
        """A debt of a pool whose price lies puts a flag on an honest and covered portfolio, and then its
        price stops. Up to revision 4 nobody could take the flag away or liquidate."""
        w = world([listing(10**7 * D, 9_000, 9_400)], [pool(50_000 * D), pool(10_000 * D, 10_000 * D)],
                  [300_000 * D, 10_000 * D])
        w = deposit(open_portfolio(quote_pool(w, 1, quote(1))), 0, 0, 0, 190_000 * D)
        w = borrow(borrow(w, 0, 0, 1, 10_000 * D), 0, 1, 0, 170_990 * D)
        w = mark(quote_pool(w, 1, quote(PAR)), 0, True)
        w = quote_pool(w, 1, Quote(False, 0, 0, 0))
        self.assertTrue(closed(w.pools[0]))
        with self.assertRaises(Refused):
            mark(w, 0, False)
        w = liquidate(w, 0, 1, 0, ALL, 0)
        self.assertFalse(closed(w.pools[0]))
        self.assertEqual((w.pools[0].cash, w.pools[0].lost), (300_000 * D, 0))

    def test_a_jump_opens_no_loan(self):
        """A price that has just jumped gives no loan, no collateral back and no liquidation. Anyone may repay."""
        w = world([listing(10**7 * D, max_price=4 * PAR)], [pool(10**5 * D)], [10**6 * D])
        w = deposit(open_portfolio(w), 0, 0, 0, 10**5 * D)
        jumped = quote_listing(w, 0, Quote(True, 3 * PAR, 3 * PAR, 0, False))
        with self.assertRaises(Refused):
            borrow(jumped, 0, 0, 0, D)
        w = borrow(w, 0, 0, 0, 79_000 * D)
        with self.assertRaises(Refused):
            withdraw(quote_listing(w, 0, Quote(True, 3 * PAR, 3 * PAR, 0, False)), 0, 0, D)
        repay(quote_listing(w, 0, Quote(True, PAR, PAR, 0, False)), 0, 0, D)
        for settled in (False, True):
            crash = quote_listing(w, 0, Quote(True, PAR // 2, PAR // 2, 0, settled))
            if settled:
                liquidate(crash, 0, 0, 0, D, 0)
            else:
                with self.assertRaises(Refused):
                    liquidate(crash, 0, 0, 0, D, 0)

    def test_a_loss_takes_the_reserve_first(self):
        """The reserve pays all of a loss that it covers, and the lenders' shares are worth what they were."""
        w = world([listing(10**8 * D)], [Pool(BPS, PAR, 150, 9_000, 1_000, 8_000, 0, 0, 5 * 10**6 * D, 10**6 * D, D, 0, 5_000,
                                             price=quote(PAR))], [10**6 * D])
        w = borrow(deposit(open_portfolio(w), 0, 0, 0, 10**7 * D), 0, 0, 0, 5 * 10**5 * D)
        w = tick(w, 10**7)
        w = quote_pool(quote_listing(accrue_pools(w, [0]), 0, quote(PAR, w.now)), 0, quote(PAR, w.now))
        self.assertGreater(w.pools[0].reserve, 2_000 * D << 48)
        w = borrow(deposit(open_portfolio(w), 1, 0, 0, 2_000 * D), 1, 0, 0, 1_000 * D)
        paid = lambda w: w.pools[0].cash - redeem(w, 0, w.stakes[0].shares // 4, 0).pools[0].cash
        worth = paid(w)
        w = liquidate(quote_listing(w, 0, quote(1, w.now)), 1, 0, 0, 200, 0)
        self.assertGreater(w.pools[0].lost, 999 * D)
        self.assertGreater(w.pools[0].reserve, 0)
        self.assertGreaterEqual(paid(w), worth)


if __name__ == "__main__":
    unittest.main()
