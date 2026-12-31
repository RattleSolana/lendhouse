// Made by tools/to_rust.py from the proved kernel/src/ledger.rt. Change that one.
//! What each operation does to the pools, listings, portfolios and stakes that it is about. What the
//! program around it stores them in, and how it moves what they count, is not known here.
//!
//! No arithmetic here can overflow, whatever the state is: what the types and `sound` don't bound is
//! checked.

use crate::codes;

pub const BPS: u128 = 10_000;
/// The debt index at creation, and where interest stops
pub const ONE: u64 = 0x1_0000_0000_0000;
pub const MAX_INDEX: u64 = 0x80_0000_0000_0000;
/// Prices are quote units for one atom, times this.
pub const PRICE_ONE: u128 = 0x100_0000;
pub const PRICE_BOUND: u64 = 0x100_0000_0000_0000;
/// How many times its `max_price` a price may count where a loss is counted
const LOSS: u64 = 4;
const RATE_ONE: u128 = 1_000_000_000_000;
/// The shares of the first supply that nobody owns
pub const DEAD_SHARES: u64 = 1000;
/// The most atoms that a pool may have and be owed after a supply, and the most shares
const MAX_BOOK: u128 = 0x4000_0000_0000_0000;
const MAX_SHARES: u64 = 0x8000_0000_0000_0000;
/// The most that a reserve may be, far above what any live pool's can be
const MAX_RESERVE: u128 = 1 << 122;
const U64_MAX: u128 = 0xffff_ffff_ffff_ffff;
/// A portfolio that lacks this much health may pay any part of its debts. No live one does.
const WIDE: u128 = 1 << 100;

pub const HELD: usize = 8;
pub const DEBTS: usize = 4;

pub fn check(condition: bool, code: u64) -> Result<(), u64> {
    if condition { Ok(()) } else { Err(code) }
}

fn narrow(value: u128) -> Result<u64, u64> {
    if value <= U64_MAX { Ok(value as u64) } else { Err(codes::OVERFLOW) }
}

fn plus(a: u64, b: u64) -> Result<u64, u64> {
    match a.checked_add(b) {
        Some(sum) => Ok(sum),
        None => Err(codes::OVERFLOW),
    }
}

fn minus(a: u64, b: u64, code: u64) -> Result<u64, u64> {
    if b <= a { Ok(a - b) } else { Err(code) }
}

fn min(a: u64, b: u64) -> u64 {
    if a < b { a } else { b }
}

/// What may go once `amount` has come in: as much more
fn roomier(room: u64, amount: u64) -> u64 {
    match room.checked_add(amount) {
        Some(more) => more,
        None => U64_MAX as u64,
    }
}

/// `a - b`, or 0
fn less(a: u128, b: u128) -> u128 {
    if b <= a { a - b } else { 0 }
}

/// `a / b` rounded up, for `b > 0`
fn ceil_div(a: u128, b: u128) -> u128 {
    let floor = a / b;
    if a % b == 0 { floor } else { floor + 1 }
}

// Prices

/// What a price record says. One that is malformed, so not `0 < low <= high < PRICE_BOUND`, or of the future, is no price.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Quote {
    pub low: u64,
    pub high: u64,
    pub time: u64,
    /// Whether the price has held since its last jump
    pub settled: bool,
}

/// A price record. A price that is more than `band` away from the reference is a jump, and
/// counts as settled again once one is near that was observed `steady` seconds later.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Track {
    pub low: u64,
    pub high: u64,
    pub time: u64,
    pub settled: bool,
    pub ref_low: u64,
    pub ref_high: u64,
    pub ref_time: u64,
    /// In basis points
    pub band: u32,
    /// In seconds
    pub steady: u32,
}

/// What a price record may be opened with
pub fn valid_policy(band: u32, steady: u32) -> bool {
    100 <= band && band <= 10_000 && steady <= 600
}

/// Whether one of the prices is more than `band` above the other
fn apart(band: u32, a: u64, b: u64) -> bool {
    let scale = BPS + band as u128;
    a as u128 * scale < b as u128 * BPS || b as u128 * scale < a as u128 * BPS
}

impl Track {
    /// The record after a new observation. Its own time counts, and not when somebody publishes it.
    pub fn publish(self, low: u64, high: u64, time: u64) -> Track {
        let since = if self.ref_time <= time { time - self.ref_time } else { 0 };
        if apart(self.band, low, self.ref_low) || apart(self.band, high, self.ref_high) {
            let settled = self.steady == 0;
            Track { low, high, time, settled, ref_low: low, ref_high: high, ref_time: time, ..self }
        } else if self.steady as u64 <= since {
            Track { low, high, time, settled: true, ref_low: low, ref_high: high, ref_time: time, ..self }
        } else {
            Track { low, high, time, ..self }
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Limits {
    pub max_price: u64,
    pub max_age: u64,
    pub expiry: u64,
}

/// What one atom of an asset counts for now. All but the last two are 0 or `false` once the quote has expired.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Price {
    pub fresh: bool,
    /// As collateral and as debt: at most the asset's `max_price`
    pub low: u64,
    pub high: u64,
    /// Whether a debt counts for all that it costs
    pub within_limit: bool,
    /// The whole price that collateral is sold for
    pub sale: u64,
    /// The price of a debt where a loss is counted, however old, up to `LOSS` times the limit. By this one a portfolio is
    /// short of what it owes, or isn't.
    pub last: u64,
    /// And that of collateral, likewise
    pub last_low: u64,
}

pub const NO_PRICE: Price = Price { fresh: false, low: 0, high: 0, within_limit: false, sale: 0, last: 0, last_low: 0 };

impl Limits {
    pub fn valid(self) -> bool {
        0 < self.max_price
            && self.max_price < PRICE_BOUND
            && 0 < self.max_age
            && self.max_age <= 604_800
            && self.max_age + 600 <= self.expiry
            && self.expiry <= 2_592_000
    }

    /// What `price` counts for where a loss is counted. One far above its limit counts for no more than that.
    fn loss_price(self, price: u64) -> u64 {
        match self.max_price.checked_mul(LOSS) {
            Some(most) => min(price, most),
            None => price,
        }
    }

    pub fn price(self, quote: Option<Quote>, now: u64) -> Price {
        match quote {
            Some(quote) => {
                // A price of 0 would lend for nothing.
                if !(0 < quote.low && quote.low <= quote.high && quote.high < PRICE_BOUND) {
                    return NO_PRICE;
                }
                let last = self.loss_price(quote.high);
                let last_low = self.loss_price(quote.low);
                let expired = Price { last, last_low, ..NO_PRICE };
                let age = if quote.time <= now { now - quote.time } else { return expired };
                if self.expiry < age {
                    return expired;
                }
                Price {
                    fresh: age <= self.max_age && quote.settled,
                    low: min(quote.low, self.max_price),
                    high: min(quote.high, self.max_price),
                    within_limit: quote.high <= self.max_price,
                    sale: quote.low,
                    last,
                    last_low,
                }
            }
            None => NO_PRICE,
        }
    }
}

// Listings

/// In basis points
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Weights {
    pub initial: u16,
    pub maintenance: u16,
    pub bonus: u16,
    /// What is left of `bonus` where a portfolio couldn't pay all that it owes with a larger one
    pub least_bonus: u16,
}

impl Weights {
    /// The bonus for a portfolio that owes `costs` and could pay `proceeds` with the least one: what is there beyond the
    /// debts, so that lenders don't pay it.
    fn spare_bonus(self, proceeds: u128, costs: u128) -> u16 {
        let whole = BPS + self.least_bonus as u128;
        let spare = self.least_bonus as u128 + less(whole * proceeds / costs, whole);
        if spare < self.bonus as u128 { spare as u16 } else { self.bonus }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Listing {
    pub weights: Weights,
    pub limits: Limits,
    pub cap: u64,
    /// The sum of what portfolios hold
    pub total: u64,
}

impl Listing {
    pub fn valid(self) -> bool {
        let Weights { initial, maintenance, bonus, least_bonus } = self.weights;
        self.limits.valid()
            && 0 < initial
            && initial < maintenance
            && maintenance <= 9_500
            && bonus <= 2_000
            && least_bonus <= bonus
            && maintenance as u128 * (BPS + bonus as u128) <= BPS * BPS
    }

    /// New settings for a listing in use. `cap` can't go below what is there: one that is just as high lets no more in.
    pub fn reset(self, weights: Weights, limits: Limits, cap: u64) -> Result<Listing, u64> {
        let new = Listing { weights, limits, cap, total: self.total };
        check(new.valid() && self.total <= cap, codes::SETTINGS)?;
        Ok(new)
    }

    fn take(self, amount: u64) -> Result<Listing, u64> {
        Ok(Listing { total: minus(self.total, amount, codes::STORED_STATE)?, ..self })
    }
}

// Pools

/// The interest for each second, in units of 10^-12, by utilization
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Curve {
    pub base: u32,
    pub kink: u16,
    pub slope_1: u32,
    pub slope_2: u32,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Terms {
    pub weight: u16,
    pub curve: Curve,
    pub debt_cap: u64,
    pub loss_limit: u64,
    pub min_debt: u64,
    /// The part of the interest that the reserve gets, in basis points
    pub cut: u16,
    /// The most atoms that loans and exits may take, beyond what comes in, from the pool's cash in one window
    pub outflow: u64,
    /// The length of a window, in seconds. One starts at each multiple of it.
    pub window: u64,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Pool {
    pub terms: Terms,
    pub limits: Limits,
    pub cash: u64,
    /// The debt shares of portfolios without a flag, and of those with one
    pub performing: u64,
    pub flagged: u64,
    /// Atoms ever written off
    pub lost: u64,
    /// What is kept back from the lenders for losses, in atoms times `ONE`: a part of the pool's cash and debts
    pub reserve: u128,
    pub index: u64,
    pub shares: u64,
    pub last_time: u64,
    /// The atoms that may still go in the window of `last_time`
    pub room: u64,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Payment {
    pub cleared: u64,
    pub cost: u64,
}

impl Pool {
    pub fn valid(self) -> bool {
        let Terms { weight, curve, debt_cap, loss_limit, min_debt, cut: _, outflow, window: _ } = self.terms;
        self.limits.valid()
            && self.sound()
            && 10_000 <= weight
            && weight <= 50_000
            && curve.base as u64 + curve.slope_1 as u64 + curve.slope_2 as u64 <= 100_000
            && debt_cap <= 0x100_0000_0000_0000
            && loss_limit <= debt_cap
            && 0 < min_debt
            && min_debt <= debt_cap
            && 0 < outflow
    }

    /// What the arithmetic below relies on
    pub fn sound(self) -> bool {
        0 < self.terms.curve.kink
            && self.terms.curve.kink < 10_000
            && self.terms.cut <= 5_000
            && 0 < self.terms.window
            && ONE <= self.index
            && self.index <= MAX_INDEX
            && self.reserve <= MAX_RESERVE
    }

    /// Atoms that settle so many debt shares
    pub fn owed(self, shares: u64) -> u128 {
        ceil_div(shares as u128 * self.index as u128, ONE as u128)
    }

    fn debt(self) -> Result<u64, u64> {
        plus(self.performing, self.flagged)
    }

    fn rate(self, debt: u64) -> u64 {
        let owed = self.owed(debt);
        let book = self.cash as u128 + owed;
        let utilization = if book == 0 { 0 } else { (BPS * owed / book) as u64 };
        let curve = self.terms.curve;
        let kink = curve.kink as u64;
        if utilization <= kink {
            curve.base as u64 + curve.slope_1 as u64 * utilization / kink
        } else {
            curve.base as u64
                + curve.slope_1 as u64
                + curve.slope_2 as u64 * (utilization - kink) / (10_000 - kink)
        }
    }

    pub fn accrue(self, now: u64) -> Result<Pool, u64> {
        let seconds = minus(now, self.last_time, codes::STORED_STATE)?;
        if seconds == 0 {
            return Ok(self);
        }
        let rate = self.rate(self.debt()?);
        // A product that doesn't fit is far above what makes the index the largest one.
        let index = match (self.index as u128 * rate as u128).checked_mul(seconds as u128) {
            Some(interest) => {
                let index = self.index as u128 + interest / RATE_ONE;
                if index <= MAX_INDEX as u128 { index as u64 } else { MAX_INDEX }
            }
            None => MAX_INDEX,
        };
        Ok(Pool { index, reserve: self.saved_at(index), last_time: now, room: self.room_at(now), ..self })
    }

    /// How much may still go: all of it again once a new window has started
    fn room_at(self, now: u64) -> u64 {
        let window = self.terms.window;
        if now / window == self.last_time / window { self.room } else { self.terms.outflow }
    }

    /// New settings for a pool in use, which first charges the interest until `now` at the old rate. The new debt cap
    /// can't go below the debt shares that there are: one that is just as high allows no new loan. A lower limit on what
    /// leaves holds at once, and a higher one from the next window on.
    pub fn reset(self, now: u64, terms: Terms, limits: Limits) -> Result<Pool, u64> {
        let debt = self.debt()?;
        let pool = self.accrue(now)?;
        let new = Pool { terms, limits, room: min(pool.room, terms.outflow), ..pool };
        check(new.valid() && debt <= terms.debt_cap, codes::SETTINGS)?;
        Ok(new)
    }

    /// The reserve once the index is `index`: it gets its part of what the debts without a flag cost more.
    fn saved_at(self, index: u64) -> u128 {
        let interest = self.performing as u128 * (index - self.index) as u128;
        let reserve = self.reserve + interest / BPS * self.terms.cut as u128;
        if reserve <= MAX_RESERVE { reserve } else { MAX_RESERVE }
    }

    /// All that the pool has and is owed, in atoms times `ONE`
    fn gross(self) -> u128 {
        self.cash as u128 * ONE as u128 + (self.performing as u128 + self.flagged as u128) * self.index as u128
    }

    /// The atoms that a pool is worth to those who enter, rounded up
    pub fn entry_value(self) -> u128 {
        ceil_div(less(self.gross(), self.reserve), ONE as u128)
    }

    /// And to those who leave, rounded down: debts with a flag count for nothing, and use up the reserve first.
    pub fn exit_value(self) -> u128 {
        let sure = self.cash as u128 * ONE as u128 + self.performing as u128 * self.index as u128;
        let entry = less(self.gross(), self.reserve);
        (if sure <= entry { sure } else { entry }) / ONE as u128
    }

    pub fn closed(self) -> bool {
        (self.terms.loss_limit as u128) < self.lost as u128 + self.owed(self.flagged)
    }

    /// What `limit` pays of so many debt shares
    fn payment(self, shares: u64, limit: u64) -> Result<Payment, u64> {
        check(0 < limit, codes::ZERO_AMOUNT)?;
        let owed = self.owed(shares);
        if owed <= limit as u128 {
            return Ok(Payment { cleared: shares, cost: owed as u64 });
        }
        let cleared = narrow(limit as u128 * ONE as u128 / self.index as u128)?;
        check(0 < cleared, codes::CLEARS_NOTHING)?;
        Ok(Payment { cleared, cost: narrow(self.owed(cleared))? })
    }

    fn drop_debt(self, flag: bool, shares: u64) -> Result<Pool, u64> {
        if flag {
            Ok(Pool { flagged: minus(self.flagged, shares, codes::STORED_STATE)?, ..self })
        } else {
            Ok(Pool { performing: minus(self.performing, shares, codes::STORED_STATE)?, ..self })
        }
    }

    fn add_debt(self, flag: bool, shares: u64) -> Result<Pool, u64> {
        if flag {
            Ok(Pool { flagged: plus(self.flagged, shares)?, ..self })
        } else {
            Ok(Pool { performing: plus(self.performing, shares)?, ..self })
        }
    }

    /// Writes off so many shares, at the reserve's cost as far as it goes.
    fn write_down(self, flag: bool, shares: u64) -> Result<Pool, u64> {
        let lost = self.lost as u128 + self.owed(shares);
        let reserve = less(self.reserve, shares as u128 * self.index as u128);
        let pool = self.drop_debt(flag, shares)?;
        Ok(Pool { lost: if lost <= U64_MAX { lost as u64 } else { U64_MAX as u64 }, reserve, ..pool })
    }

    fn collect(self, flag: bool, payment: Payment) -> Result<Pool, u64> {
        let pool = self.drop_debt(flag, payment.cleared)?;
        Ok(Pool { cash: plus(pool.cash, payment.cost)?, room: roomier(pool.room, payment.cost), ..pool })
    }

    /// Whether a debt of so many shares is none at all, or large enough
    fn enough_left(self, shares: u64) -> bool {
        shares == 0 || self.terms.min_debt as u128 <= self.owed(shares)
    }

    /// The shares that `amount` atoms make, and those of them that the lender gets
    fn mint(self, amount: u64) -> Result<(u64, u64), u64> {
        if self.shares == 0 {
            check(DEAD_SHARES < amount, codes::SMALL_FIRST)?;
            return Ok((amount, amount - DEAD_SHARES));
        }
        let value = self.entry_value();
        check(0 < value, codes::DEAD_POOL)?;
        let minted = narrow(amount as u128 * self.shares as u128 / value)?;
        Ok((minted, minted))
    }

    /// `amount` atoms into this pool, which has accrued: the shares that the lender gets
    pub fn supply(self, amount: u64, least: u64) -> Result<(Pool, u64), u64> {
        check(0 < amount, codes::ZERO_AMOUNT)?;
        check(!self.closed(), codes::CLOSED)?;
        let (minted, credited) = self.mint(amount)?;
        check(0 < credited, codes::MINTS_NOTHING)?;
        check(least <= credited, codes::BELOW_LEAST)?;
        let pool = Pool { cash: plus(self.cash, amount)?, shares: plus(self.shares, minted)?, room: roomier(self.room, amount), ..self };
        check(ceil_div(pool.gross(), ONE as u128) <= MAX_BOOK, codes::OVER_BOOK)?;
        check(pool.shares <= MAX_SHARES, codes::OVER_SHARES)?;
        Ok((pool, credited))
    }

    /// `shares` of a stake that has `staked`, for cash of this pool, which has accrued: the atoms
    pub fn redeem(self, staked: u64, shares: u64, least: u64) -> Result<(Pool, u64), u64> {
        check(0 < shares, codes::ZERO_AMOUNT)?;
        check(shares <= staked, codes::OVER_STAKE)?;
        let left = minus(self.shares, shares, codes::STORED_STATE)?;
        // It always fits: a pool has at most 2^63 shares, and is worth less than 2^65 atoms.
        let out = match (shares as u128).checked_mul(self.exit_value()) {
            Some(product) => narrow(product / self.shares as u128)?,
            None => return Err(codes::OVERFLOW),
        };
        check(0 < out, codes::PAYS_NOTHING)?;
        check(least <= out, codes::BELOW_LEAST)?;
        let cash = minus(self.cash, out, codes::NO_CASH)?;
        let room = minus(self.room, out, codes::OVER_OUTFLOW)?;
        Ok((Pool { cash, shares: left, room, ..self }, out))
    }
}

// Portfolios

/// An amount of a listing's collateral, or debt shares of a pool. The listing or the pool is given by
/// its number in the market, and the entry is free if the amount is 0.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Entry {
    pub asset: u16,
    pub amount: u64,
}

pub const FREE: Entry = Entry { asset: 0, amount: 0 };

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Portfolio {
    pub held: [Entry; HELD],
    pub debts: [Entry; DEBTS],
    pub flag: bool,
}

pub const EMPTY: Portfolio = Portfolio { held: [FREE; HELD], debts: [FREE; DEBTS], flag: false };

/// `entries` with `amount` more of `asset` at `place`, if it is free or has that asset, and no other has
fn put(entries: &mut [Entry], place: usize, asset: u16, amount: u64) -> Result<(), u64> {
    check(place < entries.len(), codes::NO_SUCH_ENTRY)?;
    let old = entries[place];
    check(old.amount == 0 || old.asset == asset, codes::ENTRY_TAKEN)?;
    let mut i = 0;
    while i < entries.len() {
        check(i == place || entries[i].amount == 0 || entries[i].asset != asset, codes::ELSEWHERE)?;
        i += 1;
    }
    entries[place] = Entry { asset, amount: plus(old.amount, amount)? };
    Ok(())
}

fn is_empty(entries: &[Entry]) -> bool {
    let mut i = 0;
    while i < entries.len() {
        if entries[i].amount != 0 {
            return false;
        }
        i += 1;
    }
    true
}

impl Portfolio {
    pub fn owes(&self) -> bool {
        !is_empty(&self.debts)
    }

    /// Whether there is a flag and no debt, as when the last one has just been paid
    fn flag_alone(&self) -> bool {
        self.flag && is_empty(&self.debts)
    }

    /// `amount` of the collateral `asset` from its owner
    pub fn deposit(&mut self, listing: Listing, place: usize, asset: u16, amount: u64) -> Result<Listing, u64> {
        check(0 < amount, codes::ZERO_AMOUNT)?;
        put(&mut self.held, place, asset, amount)?;
        let total = plus(listing.total, amount)?;
        check(total <= listing.cap, codes::OVER_CAP)?;
        Ok(Listing { total, ..listing })
    }

    /// Pays at most `limit` for the debt at `place`, whose pool has accrued.
    pub fn repay(&mut self, pool: Pool, place: usize, limit: u64) -> Result<(Pool, u64), u64> {
        check(place < DEBTS, codes::NO_SUCH_ENTRY)?;
        let debt = self.debts[place];
        check(0 < debt.amount, codes::NOTHING_OWED)?;
        let payment = pool.payment(debt.amount, limit)?;
        let left = minus(debt.amount, payment.cleared, codes::STORED_STATE)?;
        check(pool.enough_left(left), codes::BELOW_MIN_DEBT)?;
        let pool = pool.collect(self.flag, payment)?;
        self.debts[place] = Entry { asset: debt.asset, amount: left };
        self.flag = self.flag && self.owes();
        Ok((pool, payment.cost))
    }
}

/// A portfolio with what its health depends on. `collateral` and `loans` belong to the entries at the
/// same places, and say nothing where an entry is free.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Standing {
    pub portfolio: Portfolio,
    pub collateral: [Collateral; HELD],
    /// Accrued, all of them
    pub loans: [Loan; DEBTS],
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Collateral {
    pub weights: Weights,
    pub price: Price,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Loan {
    pub pool: Pool,
    pub price: Price,
}

pub const NO_COLLATERAL: Collateral =
    Collateral { weights: Weights { initial: 0, maintenance: 0, bonus: 0, least_bonus: 0 }, price: NO_PRICE };

pub const NO_LOAN: Loan = Loan {
    pool: Pool {
        terms: Terms {
            weight: 0,
            curve: Curve { base: 0, kink: 1, slope_1: 0, slope_2: 0 },
            debt_cap: 0,
            loss_limit: 0,
            min_debt: 0,
            cut: 0,
            outflow: 0,
            window: 1,
        },
        limits: Limits { max_price: 0, max_age: 0, expiry: 0 },
        cash: 0,
        performing: 0,
        flagged: 0,
        lost: 0,
        reserve: 0,
        index: ONE,
        shares: 0,
        last_time: 0,
        room: 0,
    },
    price: NO_PRICE,
};

/// What a liquidation moves: the liquidator pays `cost` and gets `seized`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Trade {
    pub cost: u64,
    pub seized: u64,
    pub listing: Listing,
}

/// What a payment into a debt counts for: its limit, and the bonus on it
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct Deal {
    most: u64,
    bonus: u16,
}

impl Collateral {
    fn value(self, amount: u64) -> u128 {
        amount as u128 * self.price.low as u128 / PRICE_ONE
    }

    /// What it counts for where a loss has to be shown. `live` says that some debt has a fresh price.
    fn loss_value(self, amount: u64, live: bool) -> u128 {
        let price = if live && !self.price.fresh { self.price.low } else { self.price.last_low };
        amount as u128 * price as u128 / PRICE_ONE
    }

    /// By fresh prices alone
    fn sure_value(self, amount: u64) -> u128 {
        if self.price.fresh { self.value(amount) } else { 0 }
    }

    /// What a payment of `cost` atoms at the price `price` buys, of `amount` that are there. For the `last`
    /// debt it is at least an atom, however little that debt is worth.
    fn bought(self, cost: u64, price: u64, bonus: u16, last: bool, amount: u64) -> u64 {
        let paid = cost as u128 * price as u128 / PRICE_ONE;
        let worth = paid * (BPS + bonus as u128) / BPS;
        let bought = worth * PRICE_ONE / self.price.sale as u128;
        let bought = if last && bought == 0 { 1 } else { bought };
        if bought < amount as u128 { bought as u64 } else { amount }
    }

    /// How much of `limit` counts for a portfolio that lacks `missing`, if it pays into the debt `shares` of
    /// `loan` and gives of `amount`: what is enough, unless that would leave a speck, or buy nothing or all.
    fn most(self, loan: Loan, missing: u128, shares: u64, amount: u64, limit: u64) -> u64 {
        let Weights { initial, bonus, .. } = self.weights;
        // The collateral is sold at `sale` and counts for `low`.
        let counted = initial as u128 * (BPS + bonus as u128) * self.price.low as u128;
        let (gain, loss) = (loan.pool.terms.weight as u128 * BPS, ceil_div(counted, self.price.sale as u128));
        if WIDE <= missing || gain <= loss {
            return limit;
        }
        let worth = ceil_div(missing * (BPS * BPS), gain - loss);
        let owed = loan.pool.owed(shares);
        if cost(owed, loan.price.high) <= worth {
            return limit;
        }
        let enough = ceil_div(worth * PRICE_ONE, loan.price.high as u128);
        if owed < enough + loan.pool.terms.min_debt as u128 || limit as u128 <= enough {
            return limit;
        }
        let cost = loan.pool.owed((enough * ONE as u128 / loan.pool.index as u128) as u64);
        let bought = self.bought(cost as u64, loan.price.high, bonus, false, amount);
        if bought == 0 || bought == amount { limit } else { enough as u64 }
    }
}

/// What `owed` atoms of debt cost at `price`. A sound pool's debt is at most 2^71 atoms, with one to spare.
fn cost(owed: u128, price: u64) -> u128 {
    ceil_div(owed * price as u128, PRICE_ONE)
}

impl Loan {
    fn weighted(self, cost: u128) -> u128 {
        ceil_div(cost * self.pool.terms.weight as u128, BPS)
    }
}

impl Standing {
    /// The burden of the debts, or by their `whole` last prices, and with `spare` that of one atom more in each
    fn burden(&self, spare: u128, whole: bool) -> u128 {
        let mut sum = 0;
        let mut i = 0;
        while i < DEBTS {
            let (shares, loan) = (self.portfolio.debts[i].amount, self.loans[i]);
            if shares != 0 {
                let price = if whole { loan.price.last } else { loan.price.high };
                sum += loan.weighted(cost(loan.pool.owed(shares) + spare, price));
            }
            i += 1;
        }
        sum
    }

    fn all_fresh(&self) -> bool {
        let mut i = 0;
        while i < DEBTS {
            if self.portfolio.debts[i].amount != 0 && !self.loans[i].price.fresh {
                return false;
            }
            i += 1;
        }
        true
    }

    /// Whether some debt has a fresh price
    fn any_fresh(&self) -> bool {
        let mut i = 0;
        while i < DEBTS {
            if self.portfolio.debts[i].amount != 0 && self.loans[i].price.fresh {
                return true;
            }
            i += 1;
        }
        false
    }

    fn require_healthy(&self) -> Result<(), u64> {
        check(self.all_fresh(), codes::DEBT_PRICE)?;
        let mut i = 0;
        while i < DEBTS {
            check(
                self.portfolio.debts[i].amount == 0 || self.loans[i].price.within_limit,
                codes::ABOVE_LIMIT,
            )?;
            i += 1;
        }
        check(self.burden(1, false) < self.credit(true, true), codes::UNHEALTHY)
    }

    /// The credit at the initial or the maintenance weights, by fresh prices alone or by the last quotes
    fn credit(&self, initial: bool, sure: bool) -> u128 {
        let mut credit = 0;
        let mut i = 0;
        while i < HELD {
            let (amount, held) = (self.portfolio.held[i].amount, self.collateral[i]);
            let value = if sure { held.sure_value(amount) } else { held.value(amount) };
            let weight = if initial { held.weights.initial } else { held.weights.maintenance };
            credit += value * weight as u128 / BPS;
            i += 1;
        }
        credit
    }

    /// Whether the collateral covers the debts by `maintenance`, at fresh prices and with the debts at their whole ones. Then a flag may go.
    pub fn covered(&self) -> bool {
        self.all_fresh() && self.burden(0, true) <= self.credit(false, true)
    }

    /// Whether the collateral no longer covers the debts, by the last quotes. Then anyone may pay them for collateral. A
    /// portfolio with a flag that isn't `covered` may be liquidated too, without a bonus.
    pub fn liquidatable(&self) -> bool {
        self.credit(false, false) < self.burden(0, false)
    }

    /// Whether the portfolio is liquidatable. If it isn't, only a flag that may not go lets anyone pay.
    fn due(&self) -> Result<bool, u64> {
        let due = self.liquidatable();
        check(due || self.portfolio.flag && !self.covered(), codes::NOT_LIQUIDATABLE)?;
        Ok(due)
    }

    /// What `limit` counts for, for the debt `shares` of `loan` and `amount` of `collateral`
    fn deal(&self, due: bool, loan: Loan, collateral: Collateral, shares: u64, amount: u64, limit: u64) -> Deal {
        if !due {
            return Deal { most: limit, bonus: 0 };
        }
        let bonus = collateral.weights.bonus;
        let costs = self.costs();
        if self.proceeds(false) < costs {
            return Deal { most: limit, bonus: collateral.weights.spare_bonus(self.proceeds(true), costs) };
        }
        let (burden, credit) = (self.burden(0, false), self.credit(true, false));
        let missing = if credit < burden { burden - credit } else { 0 };
        Deal { most: collateral.most(loan, missing, shares, amount, limit), bonus }
    }

    /// Whether liquidators wouldn't pay for all of the debt
    pub fn insolvent(&self) -> bool {
        self.proceeds(false) < self.costs()
    }

    /// What liquidators would pay for all of the collateral, by the last quotes, if each got the bonus of its listing, or
    /// the `least` one
    fn proceeds(&self, least: bool) -> u128 {
        let mut proceeds = 0;
        let mut i = 0;
        while i < HELD {
            let held = self.collateral[i];
            let bonus = if least { held.weights.least_bonus } else { held.weights.bonus };
            proceeds += held.value(self.portfolio.held[i].amount) * BPS / (BPS + bonus as u128);
            i += 1;
        }
        proceeds
    }

    /// Whether anyone may set a flag: liquidators wouldn't pay for all of the debt even if the collateral counted like the
    /// debts, for up to `LOSS` times its limit. Where some debt has a fresh price, collateral without one counts as it does
    /// elsewhere.
    pub fn short(&self) -> bool {
        self.last_proceeds(self.any_fresh()) < self.costs()
    }

    /// `proceeds` where a loss has to be shown, with the bonus of each listing
    fn last_proceeds(&self, live: bool) -> u128 {
        let mut proceeds = 0;
        let mut i = 0;
        while i < HELD {
            let held = self.collateral[i];
            proceeds += held.loss_value(self.portfolio.held[i].amount, live) * BPS / (BPS + held.weights.bonus as u128);
            i += 1;
        }
        proceeds
    }

    /// What the debts cost, by their whole last prices
    fn costs(&self) -> u128 {
        let mut costs = 0;
        let mut i = 0;
        while i < DEBTS {
            let (shares, loan) = (self.portfolio.debts[i].amount, self.loans[i]);
            if shares != 0 {
                costs += cost(loan.pool.owed(shares), loan.price.last);
            }
            i += 1;
        }
        costs
    }

    /// What has to hold after the owner took something out
    fn may_leave(&self) -> Result<(), u64> {
        if !self.portfolio.owes() {
            return Ok(());
        }
        check(!self.portfolio.flag, codes::FLAGGED)?;
        let mut i = 0;
        while i < DEBTS {
            check(self.portfolio.debts[i].amount == 0 || !self.loans[i].pool.closed(), codes::CLOSED)?;
            i += 1;
        }
        self.require_healthy()
    }

    fn set_flag(&mut self, flag: bool) -> Result<(), u64> {
        if flag == self.portfolio.flag {
            return Ok(());
        }
        let mut i = 0;
        while i < DEBTS {
            let shares = self.portfolio.debts[i].amount;
            if shares != 0 {
                let pool = self.loans[i].pool.drop_debt(self.portfolio.flag, shares)?;
                self.loans[i].pool = pool.add_debt(flag, shares)?;
            }
            i += 1;
        }
        self.portfolio.flag = flag;
        Ok(())
    }

    fn write_off(&mut self) -> Result<(), u64> {
        let mut i = 0;
        while i < DEBTS {
            let Entry { asset, amount } = self.portfolio.debts[i];
            if amount != 0 {
                self.loans[i].pool = self.loans[i].pool.write_down(self.portfolio.flag, amount)?;
                self.portfolio.debts[i] = Entry { asset, amount: 0 };
            }
            i += 1;
        }
        self.portfolio.flag = false;
        Ok(())
    }

    /// `amount` of the collateral at `place`, whose listing is `listing`, to the owner
    pub fn withdraw(&mut self, listing: Listing, place: usize, amount: u64) -> Result<Listing, u64> {
        check(0 < amount, codes::ZERO_AMOUNT)?;
        check(place < HELD, codes::NO_SUCH_ENTRY)?;
        let held = self.portfolio.held[place];
        let left = minus(held.amount, amount, codes::NOT_THERE)?;
        self.portfolio.held[place] = Entry { asset: held.asset, amount: left };
        self.may_leave()?;
        listing.take(amount)
    }

    /// Lends `amount` atoms of the pool `asset`, which stands at `place` in `loans` already.
    pub fn borrow(&mut self, place: usize, asset: u16, amount: u64) -> Result<(), u64> {
        check(0 < amount, codes::ZERO_AMOUNT)?;
        check(place < DEBTS, codes::NO_SUCH_ENTRY)?;
        let pool = self.loans[place].pool;
        let shares = narrow(ceil_div(amount as u128 * ONE as u128, pool.index as u128))?;
        put(&mut self.portfolio.debts, place, asset, shares)?;
        let cash = minus(pool.cash, amount, codes::NO_CASH)?;
        let room = minus(pool.room, amount, codes::OVER_OUTFLOW)?;
        let pool = Pool { cash, room, ..pool }.add_debt(false, shares)?;
        check(pool.enough_left(self.portfolio.debts[place].amount), codes::BELOW_MIN_DEBT)?;
        check(pool.owed(pool.debt()?) + pool.lost as u128 <= pool.terms.debt_cap as u128, codes::OVER_DEBT_CAP)?;
        self.loans[place].pool = pool;
        self.may_leave()
    }

    /// Takes at most `limit` for the debt at `owed`, and no more than what is enough. Gives collateral at `held` for
    /// it, whose listing is `listing`, and settles what is left.
    pub fn liquidate(
        &mut self,
        listing: Listing,
        owed: usize,
        held: usize,
        limit: u64,
        least: u64,
    ) -> Result<Trade, u64> {
        check(owed < DEBTS && held < HELD, codes::NO_SUCH_ENTRY)?;
        let (debt, from) = (self.portfolio.debts[owed], self.portfolio.held[held]);
        let (loan, collateral) = (self.loans[owed], self.collateral[held]);
        check(0 < debt.amount, codes::NOTHING_OWED)?;
        check(0 < from.amount, codes::NOT_THERE)?;
        let due = self.due()?;
        // A fresh price isn't 0.
        check(loan.price.fresh && collateral.price.fresh && 0 < collateral.price.sale, codes::NAMED_PRICE)?;

        let deal = self.deal(due, loan, collateral, debt.amount, from.amount, limit);
        let payment = loan.pool.payment(debt.amount, deal.most)?;
        let left = minus(debt.amount, payment.cleared, codes::STORED_STATE)?;
        self.portfolio.debts[owed] = Entry { asset: debt.asset, amount: left };
        // Nobody else is owed anything after the last debt, and without it the flag can go.
        let last = self.portfolio.flag_alone();
        let seized = collateral.bought(payment.cost, loan.price.high, deal.bonus, last, from.amount);
        check(0 < seized, codes::BUYS_NOTHING)?;
        check(least as u128 * payment.cost as u128 <= seized as u128 * limit as u128, codes::BELOW_LEAST)?;
        check(seized == from.amount || loan.pool.enough_left(left), codes::BELOW_MIN_DEBT)?;

        self.loans[owed].pool = loan.pool.collect(self.portfolio.flag, payment)?;
        self.portfolio.held[held] = Entry { asset: from.asset, amount: from.amount - seized };
        self.settle()?;
        Ok(Trade { cost: payment.cost, seized, listing: listing.take(seized)? })
    }

    /// Writes the debts off if no collateral is left, and otherwise sets the flag anew. One that is set
    /// stays until the portfolio is covered.
    fn settle(&mut self) -> Result<(), u64> {
        if is_empty(&self.portfolio.held) {
            return self.write_off();
        }
        let flag = self.portfolio.owes() && (self.insolvent() || self.portfolio.flag && !self.covered());
        self.set_flag(flag)
    }

    pub fn flag(&mut self) -> Result<(), u64> {
        check(!self.portfolio.flag, codes::SAME_FLAG)?;
        check(self.short(), codes::NOT_INSOLVENT)?;
        self.set_flag(true)
    }

    pub fn unflag(&mut self) -> Result<(), u64> {
        check(self.portfolio.flag, codes::SAME_FLAG)?;
        check(self.covered(), codes::NOT_COVERED)?;
        self.set_flag(false)
    }
}
