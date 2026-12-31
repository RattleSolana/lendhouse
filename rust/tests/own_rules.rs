//! What a program can do on its own with the kernel as it is: rates of its own, higher limits for some portfolios,
//! prices that are told once a day, and settings that change. docs/building.md explains each. Then where prices and
//! settings end, and flags, limits and losses in cases that random steps rarely hit.

use kernel::codes;
use kernel::ledger::*;

const NOW: u64 = 10_000_000;
const YEAR: u64 = 365 * 86_400;
const DOLLAR: Quote = Quote { low: PRICE_ONE as u64, high: PRICE_ONE as u64, time: NOW, settled: true };
const LIMITS: Limits = Limits { max_price: 2 * PRICE_ONE as u64, max_age: 60, expiry: 660 };

/// So many percent a year, as the kernel counts rates: in 10^-12 for each second
fn percent(yearly: u64) -> u32 {
    (yearly * 10_000_000_000 / YEAR) as u32
}

fn terms(base: u32) -> Terms {
    // A flat rate, however much is lent
    let curve = Curve { base, kink: 8_000, slope_1: 0, slope_2: 0 };
    Terms { weight: 10_000, curve, debt_cap: 1 << 40, loss_limit: 1 << 30, min_debt: 1, cut: 0, outflow: u64::MAX, window: 86_400 }
}

fn pool(base: u32) -> Pool {
    let (terms, limits) = (terms(base), LIMITS);
    let empty = Pool {
        terms, limits, cash: 0, performing: 0, flagged: 0, lost: 0, reserve: 0, index: ONE, shares: 0, last_time: NOW,
        room: terms.outflow,
    };
    assert!(empty.valid());
    empty.supply(1_000_000, 0).unwrap().0
}

fn listing(initial: u16) -> Listing {
    let weights = Weights { initial, maintenance: initial + 200, bonus: 200, least_bonus: 0 };
    let listing = Listing { weights, limits: LIMITS, cap: 1 << 40, total: 0 };
    assert!(listing.valid());
    listing
}

/// Someone deposits `held` under `listing` and borrows `amount` from `pool`.
fn borrow(listing: Listing, pool: Pool, held: u64, amount: u64) -> Result<Standing, u64> {
    let mut portfolio = EMPTY;
    let listing = portfolio.deposit(listing, 0, 0, held)?;
    let mut standing = Standing { portfolio, collateral: [NO_COLLATERAL; HELD], loans: [NO_LOAN; DEBTS] };
    standing.collateral[0] = Collateral { weights: listing.weights, price: listing.limits.price(Some(DOLLAR), NOW) };
    standing.loans[0] = Loan { pool, price: pool.limits.price(Some(DOLLAR), NOW) };
    standing.borrow(0, 0, amount)?;
    Ok(standing)
}

/// The program decides on a rate, by whatever rule it likes, and sets it as a flat curve. The old one counts until then.
#[test]
fn a_rate_of_its_own() {
    let lent = borrow(listing(8_000), pool(percent(10)), 1_000_000, 500_000).unwrap().loans[0].pool;
    let half = lent.reset(NOW + YEAR / 2, terms(percent(20)), LIMITS).unwrap();
    let year = half.accrue(NOW + YEAR).unwrap();
    // Half a year at 10 %, and then half a year at 20 % on all of it
    assert_eq!(year.index as u128 * 1_000 / ONE as u128, 1_154);
    // A rate that is set twice at once, or not at all, changes nothing that is owed.
    assert_eq!(half.reset(half.last_time, terms(5), LIMITS).unwrap().index, half.index);
    // The highest is about 315 % a year.
    assert!(lent.reset(NOW, terms(100_000), LIMITS).is_ok() && percent(315) < 100_000 && percent(316) > 100_000);
    assert_eq!(lent.reset(NOW, terms(100_001), LIMITS).err(), Some(codes::SETTINGS));
}

/// Two listings of one token, of which the second is for portfolios that may only borrow what moves along with it.
/// The kernel never sees that they are the same token. Whom it lets use which is the program's to check.
#[test]
fn higher_limits_for_some() {
    let (all, alike) = (listing(6_000), listing(9_300));
    assert_eq!(borrow(all, pool(0), 1_000_000, 900_000).err(), Some(codes::UNHEALTHY));
    assert!(borrow(alike, pool(0), 1_000_000, 900_000).is_ok());
}

/// All that an expired price still says: whether a debt is worth more than its collateral
const EXPIRED: Price = Price { last: DOLLAR.high, last_low: DOLLAR.low, ..NO_PRICE };

/// A price may count as fresh for a week, and for a month at most.
#[test]
fn a_price_once_a_day() {
    let daily = Limits { max_age: 90_000, expiry: 200_000, ..LIMITS };
    assert!(daily.valid() && daily.price(Some(DOLLAR), NOW + 86_400).fresh);
    let late = daily.price(Some(DOLLAR), NOW + 100_000);
    assert!(!late.fresh && late.low > 0);
    assert_eq!(daily.price(Some(DOLLAR), NOW + 200_001), EXPIRED);
    assert!(!Limits { max_age: 604_801, expiry: 2_592_000, ..LIMITS }.valid());
}

/// New weights can make a loan liquidatable that was healthy, so a program should announce them first.
#[test]
fn new_settings_can_cost_a_borrower() {
    let mut safe = borrow(listing(8_000), pool(0), 1_000_000, 700_000).unwrap();
    let open = Listing { total: 1_000_000, ..listing(8_000) };
    let tighter = Weights { initial: 5_000, maintenance: 6_000, bonus: 200, least_bonus: 0 };
    assert_eq!(safe.liquidate(open, 0, 0, 1_000, 0).err(), Some(codes::NOT_LIQUIDATABLE));
    let new = open.reset(tighter, LIMITS, open.cap).unwrap();
    safe.collateral[0].weights = new.weights;
    assert!(safe.liquidate(new, 0, 0, 1_000, 0).is_ok());
    // A cap can't go below what is there, so it can only stop newcomers.
    assert!(open.reset(tighter, LIMITS, 1_000_000).is_ok());
    assert_eq!(open.reset(tighter, LIMITS, 999_999).err(), Some(codes::SETTINGS));
}

/// A lower `max_price` can make a sound loan liquidatable at a price that is true. But collateral is sold for the whole
/// price, so that costs the lenders nothing.
#[test]
fn a_lower_max_price_costs_no_lender() {
    const LENT: u64 = 1_000_000_000;
    let quarter = Limits { max_price: PRICE_ONE as u64 / 4, ..LIMITS };
    let weights = Weights { initial: 8_000, maintenance: 8_500, bonus: 500, least_bonus: 0 };
    let open = Listing { weights, total: 100_000_000, ..listing(8_000) };
    let funded = Pool { cash: LENT, shares: LENT, ..pool(0) };
    let mut loan = borrow(Listing { total: 0, ..open }, funded, open.total, 70_000_000).unwrap();
    assert_eq!(loan.liquidate(open, 0, 0, u64::MAX, 0).err(), Some(codes::NOT_LIQUIDATABLE));
    let new = open.reset(weights, quarter, open.cap).unwrap();
    loan.collateral[0].price = new.limits.price(Some(DOLLAR), NOW);
    let trade = loan.liquidate(new, 0, 0, u64::MAX, 0).unwrap();
    let pool = loan.loans[0].pool;
    assert_eq!((pool.lost, pool.cash), (0, LENT - 70_000_000 + trade.cost));
    // All of the debt is paid, and the borrower keeps the rest of the collateral. By what it counts for, it couldn't pay
    // all of the debt, so the liquidator gets no more than the least bonus, which is none here.
    assert_eq!((trade.cost, trade.seized, loan.portfolio.debts), (70_000_000, 70_000_000, EMPTY.debts));
}

/// What isn't a price counts as none. At a price of 0, a loan would need no collateral.
#[test]
fn a_malformed_quote_is_no_price() {
    let one = DOLLAR.low;
    let most = Limits { max_price: PRICE_BOUND - 1, ..LIMITS };
    let quote = |low, high| most.price(Some(Quote { low, high, ..DOLLAR }), NOW);
    for (low, high) in [(0, 0), (0, one), (one + 1, one), (one, PRICE_BOUND), (one, u64::MAX)] {
        assert_eq!(quote(low, high), NO_PRICE);
    }
    assert!(quote(1, 1).fresh && quote(one, PRICE_BOUND - 1).high == PRICE_BOUND - 1);
    assert_eq!(LIMITS.price(None, NOW), NO_PRICE);
    // One of the future counts for as little as an expired one.
    assert_eq!(LIMITS.price(Some(DOLLAR), NOW - 1), EXPIRED);
    let mut standing = borrow(listing(8_000), pool(0), 1_000_000, 500_000).unwrap();
    standing.loans[0].price = quote(0, 0);
    assert_eq!(standing.borrow(0, 0, 1).err(), Some(codes::DEBT_PRICE));
}

/// The last second of each limit still counts, and the next doesn't.
#[test]
fn where_a_price_ends() {
    let price = |age| LIMITS.price(Some(DOLLAR), NOW + age);
    assert!(price(60).fresh && !price(61).fresh && price(660).low > 0 && price(661) == EXPIRED);
    let limits = |max_age, expiry| Limits { max_age, expiry, ..LIMITS }.valid();
    assert!(limits(1, 601) && !limits(1, 600) && !limits(0, 601));
    assert!(limits(604_800, 2_592_000) && !limits(604_800, 2_592_001));
    assert!(!limits(604_801, 2_592_000));
    // A flat curve needs a `kink` inside the range as well, though it says nothing there.
    let flat = |kink| Pool { terms: Terms { curve: Curve { kink, ..terms(0).curve }, ..terms(0) }, ..pool(0) }.valid();
    assert!(flat(1) && flat(9_999) && !flat(0) && !flat(10_000));
}

/// The circuit breaker: a price that jumped counts again after it has held for `steady` seconds.
#[test]
fn a_price_that_jumps() {
    assert!(valid_policy(100, 0) && valid_policy(10_000, 600));
    assert!(!valid_policy(99, 0) && !valid_policy(10_001, 0) && !valid_policy(100, 601));
    // 10 %, and a minute
    let new = Track { band: 1_000, steady: 60, low: 0, high: 0, time: 0, settled: false, ref_low: 0, ref_high: 0, ref_time: 0 };
    let first = new.publish(1_000, 1_000, NOW);
    assert!(!first.settled && first.ref_time == NOW);
    assert!(!first.publish(1_000, 1_000, NOW + 59).settled);
    let held = first.publish(1_100, 1_100, NOW + 60);
    assert!(held.settled && (held.ref_low, held.ref_time) == (1_100, NOW + 60));
    // Exactly the band is near, and one more is a jump, up and down, and for each end of the interval.
    assert!(held.publish(1_210, 1_210, NOW + 61).settled && held.publish(1_000, 1_000, NOW + 61).settled);
    for (low, high) in [(1_211, 1_211), (999, 999), (999, 1_100), (1_100, 1_211)] {
        let jumped = held.publish(low, high, NOW + 61);
        assert!(!jumped.settled && (jumped.ref_low, jumped.ref_high, jumped.ref_time) == (low, high, NOW + 61));
    }
    // Near ones between two references don't move the reference.
    assert_eq!(held.publish(1_210, 1_210, NOW + 61).ref_low, 1_100);
    // With no time to hold, a jump counts at once.
    assert!(Track { steady: 0, ..held }.publish(5_000, 5_000, NOW + 61).settled);
}

/// Whoever can no longer pay for all of the bonus gives less of it, so that the lenders don't pay it. A `least_bonus`
/// says how much of it they would rather pay than have no liquidator.
#[test]
fn lenders_pay_no_bonus_but_the_least() {
    let weights = |least_bonus| Weights { initial: 8_000, maintenance: 8_500, bonus: 1_000, least_bonus };
    let at = |cents: u64| LIMITS.price(Some(Quote { low: DOLLAR.low * cents / 100, high: DOLLAR.low * cents / 100, ..DOLLAR }), NOW);
    let liquidated = |least, cents, offer| {
        let open = Listing { weights: weights(least), ..listing(8_000) };
        let mut loan = borrow(open, pool(0), 1_000_000, 700_000).unwrap();
        loan.collateral[0].price = at(cents);
        let trade = loan.liquidate(Listing { total: 1_000_000, ..open }, 0, 0, offer, 0).unwrap();
        (trade.cost, trade.seized, loan.loans[0].pool.lost)
    };
    // The collateral is worth 73 now, and the debt is 70: what is left for the bonus is 4.28 % and not 10.
    let (cost, seized, lost) = liquidated(0, 73, u64::MAX);
    assert_eq!((cost, lost), (700_000, 0));
    assert!((999_900..=1_000_000).contains(&seized), "{seized}");
    // Worth 60, it goes for just that, and the lenders lose 10.
    assert_eq!(liquidated(0, 60, 600_000), (600_000, 1_000_000, 100_000));
    let (cost, seized, lost) = liquidated(0, 60, 588_300);
    assert!(cost == 588_300 && seized < 981_000 && lost == 0, "{seized} {lost}");
    // With a least bonus of 2 %, it goes for 58.8, and they lose 11.2.
    assert_eq!(liquidated(200, 60, 588_300), (588_300, 1_000_000, 111_700));
}

/// A thief, or a run on the pool, gets no more in one window than `outflow`, whoever asks and however.
#[test]
fn a_limit_on_what_leaves() {
    let daily = Terms { outflow: 100_000, ..terms(0) };
    let full = pool(0).reset(NOW, daily, LIMITS).unwrap();
    assert_eq!((full.cash, full.room), (1_000_000, 100_000));
    let stake = full.shares - DEAD_SHARES;
    assert_eq!(full.redeem(stake, 100_001, 0).err(), Some(codes::OVER_OUTFLOW));
    let (left, _) = full.redeem(stake, 60_000, 0).unwrap();
    // Loans count as well, and so does what comes in.
    assert_eq!(borrow(listing(8_000), left, 1_000_000, 40_001).err(), Some(codes::OVER_OUTFLOW));
    let lent = borrow(listing(8_000), left, 1_000_000, 40_000).unwrap().loans[0].pool;
    assert_eq!((lent.room, lent.supply(5_000, 0).unwrap().0.room), (0, 5_000));
    // Windows start at multiples of their length, for everyone at once.
    let next = (NOW / 86_400 + 1) * 86_400;
    assert_eq!((lent.accrue(next - 1).unwrap().room, lent.accrue(next).unwrap().room), (0, 100_000));
    // New settings let no more go in the window that has begun, whatever they say.
    assert_eq!(lent.reset(NOW, Terms { outflow: 500_000, window: 60, ..daily }, LIMITS).unwrap().room, 0);
    assert_eq!(full.reset(NOW, Terms { outflow: 10, ..daily }, LIMITS).unwrap().room, 10);
    for bad in [Terms { outflow: 0, ..daily }, Terms { window: 0, ..daily }] {
        assert_eq!(full.reset(NOW, bad, LIMITS).err(), Some(codes::SETTINGS));
    }
}

/// The price of something worth so many cents
fn cents(cents: u64) -> Price {
    LIMITS.price(Some(Quote { low: DOLLAR.low * cents / 100, high: DOLLAR.low * cents / 100, ..DOLLAR }), NOW)
}

/// Like `borrow`, for half of what the collateral is worth, with a flag from a price that fell. It is right again.
fn flagged() -> Standing {
    let mut loan = borrow(listing(8_000), pool(0), 1_000_000, 500_000).unwrap();
    loan.collateral[0].price = cents(40);
    loan.flag().unwrap();
    loan.collateral[0].price = cents(100);
    loan
}

/// A least bonus is one that a liquidator gets anyway, and the reserve takes half of the interest at most.
#[test]
fn where_settings_end() {
    let least = |least_bonus| Listing { weights: Weights { least_bonus, ..listing(8_000).weights }, ..listing(8_000) }.valid();
    assert!(least(200) && !least(201));
    let cut = |cut| Pool { terms: Terms { cut, ..terms(0) }, ..pool(0) }.valid();
    assert!(cut(5_000) && !cut(5_001));
}

/// A flag goes with the reason for it, also while a pool is closed.
#[test]
fn a_flag_goes_from_a_closed_pool() {
    let mut loan = flagged();
    loan.loans[0].pool.lost = 1 << 40;
    assert!(loan.loans[0].pool.closed() && loan.unflag().is_ok() && !loan.portfolio.flag);
}

/// Debts without any collateral are a loss that anyone may show.
#[test]
fn a_flag_without_collateral() {
    let mut loan = borrow(listing(8_000), pool(0), 1_000_000, 500_000).unwrap();
    loan.portfolio.held = EMPTY.held;
    assert!(loan.flag().is_ok());
}

/// Who may be liquidated only for a flag, since a price is late, loses no bonus.
#[test]
fn a_flag_alone_costs_no_bonus() {
    let mut loan = flagged();
    loan.portfolio.held[1] = Entry { asset: 1, amount: 1_000_000 };
    loan.collateral[1] = Collateral { price: LIMITS.price(Some(DOLLAR), NOW + 61), ..loan.collateral[0] };
    loan.collateral[0].price = cents(50);
    assert!(!loan.liquidatable() && !loan.covered());
    let trade = loan.liquidate(Listing { total: 1_000_000, ..listing(8_000) }, 0, 0, 1_000, 0).unwrap();
    assert_eq!((trade.cost, trade.seized), (1_000, 2_000));
}

/// Collateral whose price has expired counts for nothing as soon as one debt has a fresh price, whatever the others have.
#[test]
fn a_dead_debt_hides_no_other() {
    let mut loan = borrow(listing(8_000), pool(0), 1_000_000, 500_000).unwrap();
    loan.portfolio.debts[1] = Entry { asset: 1, amount: 10 };
    loan.loans[1] = Loan { pool: Pool { cash: 0, performing: 1_000_000, ..pool(0) }, price: EXPIRED };
    loan.collateral[0].price = EXPIRED;
    let mut dead = loan;
    dead.loans[0].price = EXPIRED;
    assert_eq!(dead.flag().err(), Some(codes::NOT_INSOLVENT));
    assert!(loan.flag().is_ok());
}

/// A loss counts up to four times the limit of a price.
#[test]
fn how_far_a_loss_counts() {
    let last = |times: u64| {
        let price = LIMITS.price(Some(Quote { low: times * LIMITS.max_price, high: times * LIMITS.max_price, ..DOLLAR }), NOW);
        assert_eq!(price.last, price.last_low);
        price.last / LIMITS.max_price
    };
    assert_eq!([last(1), last(3), last(4), last(5)], [1, 3, 4, 4]);
}

/// A liquidation is limited to what is enough if at least `min_debt` is left then, and otherwise may take it all.
#[test]
fn a_limit_leaves_no_speck() {
    let pays = |min_debt| {
        let mut loan = borrow(listing(8_000), pool(0), 1_000_000, 700_000).unwrap();
        loan.loans[0].pool.terms.min_debt = min_debt;
        loan.collateral[0].price = cents(84);
        loan.liquidate(Listing { total: 1_000_000, ..listing(8_000) }, 0, 0, u64::MAX, 0).unwrap().cost
    };
    let enough = pays(1);
    assert!(150_000 < enough && enough < 155_000, "{enough}");
    assert_eq!((pays(700_000 - enough), pays(700_001 - enough)), (enough, 700_000));
}

/// The reserve is part of what a pool may hold.
#[test]
fn a_pool_is_full_with_its_reserve() {
    const MOST: u64 = 1 << 62;
    let full = Pool { cash: MOST - 1_000, shares: MOST - 1_000_000, reserve: 999_000 * ONE as u128, ..pool(0) };
    assert!(full.supply(1_000, 0).is_ok());
    assert_eq!(full.supply(1_001, 0).err(), Some(codes::OVER_BOOK));
}
