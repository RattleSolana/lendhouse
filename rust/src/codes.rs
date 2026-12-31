// Made by tools/to_rust.py from the proved kernel/src/codes.rt. Change that one.
//! Why the rules refuse something. A program may give these numbers on, and has the others below 100 and from 150
//! on for itself.

/// Settings out of bounds, or below what is there already
pub const SETTINGS: u64 = 21;
/// A stored number that no operation writes
pub const STORED_STATE: u64 = 22;
pub const ZERO_AMOUNT: u64 = 100;
pub const NO_SUCH_ENTRY: u64 = 101;
pub const ENTRY_TAKEN: u64 = 102;
/// The asset is in another entry.
pub const ELSEWHERE: u64 = 103;
pub const OVER_CAP: u64 = 104;
pub const NOT_THERE: u64 = 105;
pub const FLAGGED: u64 = 106;
pub const CLOSED: u64 = 107;
pub const DEBT_PRICE: u64 = 108;
pub const ABOVE_LIMIT: u64 = 109;
pub const UNHEALTHY: u64 = 110;
pub const NO_CASH: u64 = 111;
pub const BELOW_MIN_DEBT: u64 = 112;
pub const OVER_DEBT_CAP: u64 = 113;
pub const NOTHING_OWED: u64 = 114;
pub const CLEARS_NOTHING: u64 = 115;
pub const NOT_LIQUIDATABLE: u64 = 116;
/// The price of the debt or of the collateral that a liquidation names isn't fresh.
pub const NAMED_PRICE: u64 = 117;
pub const BUYS_NOTHING: u64 = 118;
pub const BELOW_LEAST: u64 = 119;
pub const DEAD_POOL: u64 = 120;
pub const SMALL_FIRST: u64 = 121;
pub const OVER_BOOK: u64 = 122;
pub const OVER_SHARES: u64 = 123;
pub const MINTS_NOTHING: u64 = 124;
pub const PAYS_NOTHING: u64 = 125;
pub const OVER_STAKE: u64 = 126;
pub const NOT_INSOLVENT: u64 = 127;
pub const NOT_COVERED: u64 = 128;
pub const SAME_FLAG: u64 = 129;
pub const OVERFLOW: u64 = 130;
/// More than a pool's settings let go in one window
pub const OVER_OUTFLOW: u64 = 131;
