//! A market in memory around the kernel, that plays the steps of the reference ledger and has to agree on each: on
//! whether it is refused, and on every number afterwards. Where several reasons to refuse apply, either may come first. It does what docs/building.md asks of any program.
//!
//! `steps.txt` is a short run, made by tests/crate_steps.py. LEDGER_STEPS names another file, as check.sh does.

use kernel::codes;
use kernel::ledger::*;

type Answer<T> = Result<T, u64>;

struct Market {
    listings: Vec<(Listing, Option<Quote>)>,
    pools: Vec<(Pool, Option<Quote>)>,
    portfolios: Vec<Portfolio>,
    /// The pool and the shares of each stake
    stakes: Vec<(usize, u64)>,
    now: u64,
}

impl Market {
    /// The one place where a pool is read: always with interest until now
    fn pool(&self, k: usize) -> Answer<Pool> {
        self.pools[k].0.accrue(self.now)
    }

    fn loan(&self, k: usize) -> Answer<Loan> {
        Ok(Loan { pool: self.pool(k)?, price: self.pools[k].0.limits.price(self.pools[k].1, self.now) })
    }

    /// All that the kernel has to know of a portfolio: every collateral and every debt, each with its own asset
    fn standing(&self, i: usize) -> Answer<Standing> {
        let portfolio = self.portfolios[i];
        let mut standing = Standing { portfolio, collateral: [NO_COLLATERAL; HELD], loans: [NO_LOAN; DEBTS] };
        for (place, entry) in portfolio.held.iter().enumerate().filter(|(_, e)| e.amount > 0) {
            let (listing, quote) = self.listings[entry.asset as usize];
            standing.collateral[place] =
                Collateral { weights: listing.weights, price: listing.limits.price(quote, self.now) };
        }
        for (place, entry) in portfolio.debts.iter().enumerate().filter(|(_, e)| e.amount > 0) {
            standing.loans[place] = self.loan(entry.asset as usize)?;
        }
        Ok(standing)
    }

    /// Stores the portfolio, and the pool of each of `debts`.
    fn store(&mut self, i: usize, debts: [Entry; DEBTS], standing: Standing) {
        self.portfolios[i] = standing.portfolio;
        for (entry, loan) in debts.iter().zip(standing.loans).filter(|(e, _)| e.amount > 0) {
            self.pools[entry.asset as usize].0 = loan.pool;
        }
    }

    fn listing_of(&self, i: usize, place: usize) -> Answer<usize> {
        let entry = *self.portfolios[i].held.get(place).ok_or(codes::NO_SUCH_ENTRY)?;
        if entry.amount > 0 { Ok(entry.asset as usize) } else { Err(codes::NOT_THERE) }
    }

    fn supply(&mut self, stake: usize, amount: u64, least: u64) -> Answer<()> {
        let (k, shares) = self.stakes[stake];
        let (pool, minted) = self.pool(k)?.supply(amount, least)?;
        self.pools[k].0 = pool;
        self.stakes[stake].1 = shares.checked_add(minted).ok_or(codes::OVERFLOW)?;
        Ok(())
    }

    fn redeem(&mut self, stake: usize, shares: u64, least: u64) -> Answer<()> {
        let (k, staked) = self.stakes[stake];
        let (pool, _atoms) = self.pool(k)?.redeem(staked, shares, least)?;
        self.pools[k].0 = pool;
        self.stakes[stake].1 = staked - shares;
        Ok(())
    }

    fn deposit(&mut self, i: usize, place: usize, k: usize, amount: u64) -> Answer<()> {
        let mut portfolio = self.portfolios[i];
        let listing = portfolio.deposit(self.listings[k].0, place, k as u16, amount)?;
        self.listings[k].0 = listing;
        self.portfolios[i] = portfolio;
        Ok(())
    }

    fn withdraw(&mut self, i: usize, place: usize, amount: u64) -> Answer<()> {
        let k = self.listing_of(i, place)?;
        let mut standing = self.standing(i)?;
        let listing = standing.withdraw(self.listings[k].0, place, amount)?;
        self.store(i, self.portfolios[i].debts, standing);
        self.listings[k].0 = listing;
        Ok(())
    }

    fn borrow(&mut self, i: usize, place: usize, k: usize, amount: u64) -> Answer<()> {
        let mut standing = self.standing(i)?;
        let entry = *standing.portfolio.debts.get(place).ok_or(codes::NO_SUCH_ENTRY)?;
        if entry.amount == 0 {
            standing.loans[place] = self.loan(k)?;
        }
        standing.borrow(place, k as u16, amount)?;
        self.store(i, standing.portfolio.debts, standing);
        Ok(())
    }

    fn repay(&mut self, i: usize, place: usize, limit: u64) -> Answer<()> {
        let mut portfolio = self.portfolios[i];
        let entry = *portfolio.debts.get(place).ok_or(codes::NO_SUCH_ENTRY)?;
        if entry.amount == 0 {
            return Err(codes::NOTHING_OWED);
        }
        let k = entry.asset as usize;
        let (pool, _cost) = portfolio.repay(self.pool(k)?, place, limit)?;
        self.pools[k].0 = pool;
        self.portfolios[i] = portfolio;
        Ok(())
    }

    fn liquidate(&mut self, i: usize, owed: usize, held: usize, limit: u64, least: u64) -> Answer<()> {
        if owed >= DEBTS || held >= HELD {
            return Err(codes::NO_SUCH_ENTRY);
        }
        if self.portfolios[i].debts[owed].amount == 0 {
            return Err(codes::NOTHING_OWED);
        }
        let k = self.listing_of(i, held)?;
        let mut standing = self.standing(i)?;
        let trade = standing.liquidate(self.listings[k].0, owed, held, limit, least)?;
        self.store(i, self.portfolios[i].debts, standing);
        self.listings[k].0 = trade.listing;
        Ok(())
    }

    fn mark(&mut self, i: usize, flag: bool) -> Answer<()> {
        let mut standing = self.standing(i)?;
        if flag { standing.flag()? } else { standing.unflag()? }
        self.store(i, self.portfolios[i].debts, standing);
        Ok(())
    }

    /// Every number of the market but quotes, and of a free entry nothing
    fn numbers(&self) -> Vec<u128> {
        let mut all = vec![self.now as u128];
        for (l, _) in &self.listings {
            all.extend([l.weights.initial, l.weights.maintenance, l.weights.bonus, l.weights.least_bonus].map(u128::from));
            all.extend([l.limits.max_price, l.limits.max_age, l.limits.expiry, l.cap, l.total].map(u128::from));
        }
        for (p, _) in &self.pools {
            let (t, c) = (p.terms, p.terms.curve);
            all.extend([t.weight, c.kink, t.cut].map(u128::from));
            all.extend([c.base, c.slope_1, c.slope_2].map(u128::from));
            all.extend([t.debt_cap, t.loss_limit, t.min_debt, t.outflow, t.window].map(u128::from));
            all.extend([p.limits.max_price, p.limits.max_age, p.limits.expiry].map(u128::from));
            all.extend([p.cash, p.performing, p.flagged, p.lost, p.index, p.shares, p.last_time, p.room].map(u128::from));
            all.push(p.reserve);
        }
        for portfolio in &self.portfolios {
            for entry in portfolio.held.iter().chain(&portfolio.debts) {
                all.extend(if entry.amount > 0 { [entry.asset as u128, entry.amount as u128] } else { [0, 0] });
            }
            all.push(portfolio.flag as u128);
        }
        all.extend(self.stakes.iter().flat_map(|(k, shares)| [*k as u128, *shares as u128]));
        all
    }
}

/// The numbers of a line, one after another
struct Words<'a>(std::str::SplitWhitespace<'a>);

impl Words<'_> {
    fn next<T: std::str::FromStr>(&mut self) -> T {
        self.0.next().and_then(|word| word.parse().ok()).expect("a number")
    }

    fn quote(&mut self) -> Option<Quote> {
        let (formed, low, high) = (self.next::<u8>() == 1, self.next::<u64>(), self.next::<u64>());
        let quote = Quote { low, high, time: self.next(), settled: self.next::<u8>() == 1 };
        (formed && 0 < low && low <= high && high < PRICE_BOUND).then_some(quote)
    }

    fn limits(&mut self) -> Limits {
        Limits { max_price: self.next(), max_age: self.next(), expiry: self.next() }
    }

    fn weights(&mut self) -> Weights {
        Weights { initial: self.next(), maintenance: self.next(), bonus: self.next(), least_bonus: self.next() }
    }

    fn terms(&mut self) -> Terms {
        Terms {
            weight: self.next(),
            curve: Curve { base: self.next(), kink: self.next(), slope_1: self.next(), slope_2: self.next() },
            debt_cap: self.next(),
            loss_limit: self.next(),
            min_debt: self.next(),
            cut: self.next(),
            outflow: self.next(),
            window: self.next(),
        }
    }
}

/// What is played of a price record: `track BAND STEADY`, and then `publish LOW HIGH TIME = SETTLED REFERENCE..`
fn publish(record: &mut Track, w: &mut Words, expected: &str) -> bool {
    let (low, high, time) = (w.next(), w.next(), w.next());
    *record = record.publish(low, high, time);
    let got = [record.settled as u64, record.ref_low, record.ref_high, record.ref_time];
    (record.low, record.high, record.time) == (low, high, time) && expected == got.map(|n| n.to_string()).join(" ")
}

/// Any other line is `new COUNT COUNT TIME SETTINGS..`, or `OPERATION ARGUMENTS.. = REASON|NUMBERS..`, all in decimal.
/// Gives how many steps it played, how many were refused, and how many of those for the same reason.
fn play(steps: &str) -> [usize; 3] {
    let mut market = Market { listings: vec![], pools: vec![], portfolios: vec![], stakes: vec![], now: 0 };
    let mut record = Track { low: 0, high: 0, time: 0, settled: false, ref_low: 0, ref_high: 0, ref_time: 0, band: 0, steady: 0 };
    let mut played = [0; 3];
    for (number, line) in steps.lines().enumerate() {
        let (asked, expected) = line.split_once(" = ").unwrap_or((line, ""));
        let (name, rest) = asked.split_once(' ').unwrap_or((asked, ""));
        let mut w = Words(rest.split_whitespace());
        match name {
            "track" => {
                record = Track { band: w.next(), steady: w.next(), low: 0, high: 0, time: 0, settled: false, ref_low: 0, ref_high: 0, ref_time: 0 };
                assert!(valid_policy(record.band, record.steady));
                continue;
            }
            "publish" => {
                assert!(publish(&mut record, &mut w, expected), "line {}: {line}", number + 1);
                continue;
            }
            _ => (),
        }
        let before = market.numbers();
        let answer = match name {
            "new" => {
                let (listings, pools, now): (usize, usize, u64) = (w.next(), w.next(), w.next());
                let listing = |w: &mut Words| Listing { weights: w.weights(), limits: w.limits(), cap: w.next(), total: 0 };
                market.listings = (0..listings).map(|_| (listing(&mut w), None)).collect();
                market.pools = (0..pools)
                    .map(|_| {
                        let (terms, limits) = (w.terms(), w.limits());
                        let pool = Pool {
                            terms,
                            limits,
                            cash: 0,
                            performing: 0,
                            flagged: 0,
                            lost: 0,
                            reserve: 0,
                            index: ONE,
                            shares: 0,
                            last_time: now,
                            room: terms.outflow,
                        };
                        (pool, None)
                    })
                    .collect();
                assert!(market.listings.iter().all(|(l, _)| l.valid()) && market.pools.iter().all(|(p, _)| p.valid()));
                (market.portfolios, market.stakes, market.now) = (vec![], vec![], now);
                continue;
            }
            "open_portfolio" => Ok(market.portfolios.push(EMPTY)),
            "open_stake" => Ok(market.stakes.push((w.next(), 0))),
            "tick" => Ok(market.now += w.next::<u64>()),
            "quote_listing" => {
                let k: usize = w.next();
                Ok(market.listings[k].1 = w.quote())
            }
            "quote_pool" => {
                let k: usize = w.next();
                Ok(market.pools[k].1 = w.quote())
            }
            "supply" => market.supply(w.next(), w.next(), w.next()),
            "redeem" => market.redeem(w.next(), w.next(), w.next()),
            "deposit" => market.deposit(w.next(), w.next(), w.next(), w.next()),
            "withdraw" => market.withdraw(w.next(), w.next(), w.next()),
            "borrow" => market.borrow(w.next(), w.next(), w.next(), w.next()),
            "repay" => market.repay(w.next(), w.next(), w.next()),
            "liquidate" => market.liquidate(w.next(), w.next(), w.next(), w.next(), w.next()),
            "mark" => market.mark(w.next(), w.next::<u8>() == 1),
            "reset_listing" => {
                let k: usize = w.next();
                let listing = market.listings[k].0.reset(w.weights(), w.limits(), w.next());
                listing.map(|listing| market.listings[k].0 = listing)
            }
            "reset_pool" => {
                let k: usize = w.next();
                let pool = market.pools[k].0.reset(market.now, w.terms(), w.limits());
                pool.map(|pool| market.pools[k].0 = pool)
            }
            _ => panic!("line {}: what is {name}?", number + 1),
        };
        let mut wanted = expected.split_whitespace();
        let refused = expected.starts_with('!').then(|| wanted.next().unwrap()[1..].parse::<u64>().unwrap());
        assert_eq!(answer.is_err(), refused.is_some(), "line {}: {asked}: {answer:?}, not {refused:?}", number + 1);
        let numbers = if refused.is_some() { before } else { wanted.map(|n| n.parse().unwrap()).collect() };
        assert_eq!(market.numbers(), numbers, "line {}: {asked}", number + 1);
        for (count, more) in played.iter_mut().zip([true, answer.is_err(), answer.is_err() && answer.err() == refused]) {
            *count += more as usize;
        }
    }
    played
}

#[test]
fn agrees_with_the_reference_ledger() {
    let steps = match std::env::var("LEDGER_STEPS") {
        Ok(path) => std::fs::read_to_string(path).expect("the file that LEDGER_STEPS names"),
        Err(_) => include_str!("steps.txt").into(),
    };
    let [played, refused, alike] = play(&steps);
    println!("{played} steps agree, {refused} of them refused, {alike} for the same reason");
    assert!(refused * 8 <= alike * 10, "too many refusals for another reason");
}

#[test]
#[should_panic(expected = "line")]
fn another_answer_is_noticed() {
    let steps = include_str!("steps.txt");
    let (at, line) = steps.lines().enumerate().filter(|(_, line)| line.starts_with("borrow") && !line.contains('!')).last().unwrap();
    let changed = format!("{}1", line);
    play(&steps.lines().enumerate().map(|(k, l)| if k == at { &changed[..] } else { l }).collect::<Vec<_>>().join("\n"));
}
