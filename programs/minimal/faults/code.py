"""Faults of the lending circle, one rule at a time. tools/proof_mutations.py has the prover refuse each, and
tests/rustc/mutations.py has the tests catch it.

Each is a name, the file, the old text and the new one. A file is one of the source, or `adapter`, the wrapper in Rust.
"""
from kernel_faults import FAULTS as SHARED

FOLDERS = ["programs/minimal"]
# The circle's tests have to catch the faults of the code that all programs for Solana share.
BESIDES, BESIDES_FOLDERS = [fault for fault in SHARED if fault[1] != "ledger.rt"], ["solana/accounts"]
FAULTS = [
    ("the owner acts for every member", "program.rt", "    check(holds_key(raw, seat_start(place), who), codes::NO_SEAT)?;\n", "    check(holds_key(raw, seat_start(place), who) || holds_key(raw, 8, who), codes::NO_SEAT)?;\n"),
    ("a longer account is a vault", "program.rt", "same_key(vault.owner, &TOKEN_PROGRAM) && vault.data.len() == TOKEN_SIZE", "same_key(vault.owner, &TOKEN_PROGRAM) && vault.data.len() >= TOKEN_SIZE"),
    ("the last seats are of no use", "program.rt", "check(place < 16 && (place as u64) < count", "check(place < 12 && (place as u64) < count"),
    ("nobody liquidates their own other seat", "program.rt", "    let theirs = seat(raw, other)?;\n", "    let theirs = seat(raw, other)?;\n    check(!holds_key(raw, seat_start(other), who), codes::NO_SEAT)?;\n"),
    ("an unused byte counts", "program.rt", "    let place = byte(data, 1);\n    let seat = own_seat(raw, place, who)?;\n    let (listing, pool) = read_book(raw)?;\n    let amount = read_u64(data, 3);\n    let mut portfolio", "    let place = byte(data, 1) + byte(data, 2);\n    let seat = own_seat(raw, place, who)?;\n    let (listing, pool) = read_book(raw)?;\n    let amount = read_u64(data, 3);\n    let mut portfolio"),
    ("anybody asks for a member", "program.rt", "check(asker.signer, codes::NOT_SIGNED)?;", ""),
    ("another program's account is a circle", "program.rt", "check(same_key(circle.owner, program) && circle.data.len() == SIZE, codes::NO_CIRCLE)?;", "check(circle.data.len() == SIZE, codes::NO_CIRCLE)?;"),
    ("a circle that was never created", "program.rt", "    check(read_u64(new, 0) == TAG, codes::NO_CIRCLE)?;\n", ""),
    ("a circle is made anew", "program.rt", "check(0 < circle.lamports && read_u64(raw, 0) == 0, codes::NOT_EMPTY)?;", "check(0 < circle.lamports, codes::NOT_EMPTY)?;"),
    ("a circle that doesn't agree", "program.rt", "    check(circle.signer, codes::NOT_SIGNED)?;\n", ""),
    ("a member's seat is anybody's", "program.rt", "    check(holds_key(raw, seat_start(place), who), codes::NO_SEAT)?;\n", ""),
    ("a seat that nobody has", "program.rt", "check(place < 16 && (place as u64) < count, codes::NO_SEAT)?;", "check(place < 16, codes::NO_SEAT)?;"),
    ("a 17th seat", "program.rt", "check(count < SEATS, codes::FULL)?;", "check(count <= SEATS, codes::FULL)?;"),
    ("one vault for both", "program.rt", "    check(!same_key(collateral.key, cash.key), codes::WRONG_VAULT)?;\n", ""),
    ("any vault of collateral", "program.rt", "    check_vault(collateral, &authority)?;\n", ""),
    ("any vault of cash", "program.rt", "    check_vault(cash, &authority)?;\n", ""),
    ("a vault that others can take from", "program.rt", "    check(safe_vault(vault.data, authority), codes::UNSAFE_VAULT)\n", "    Ok(())\n"),
    ("a vault of another program", "program.rt", "check(same_key(vault.owner, &TOKEN_PROGRAM) && vault.data.len()", "check(vault.data.len()"),
    ("a circle begins with any settings", "program.rt", "    check(listing.valid() && pool.sound() && pool.valid(), codes::SETTINGS)?;\n", ""),
    ("any vault pays and is paid", "program.rt", "    check(holds_key(book, if cash { CASH_VAULT } else { COLLATERAL_VAULT }, accounts[3].key), codes::WRONG_VAULT)?;\n", ""),
    ("the vaults are mistaken for each other", "program.rt", "if cash { CASH_VAULT } else { COLLATERAL_VAULT }", "if cash { COLLATERAL_VAULT } else { CASH_VAULT }"),
    ("any token program", "program.rt", "    check(same_key(accounts[5].key, &TOKEN_PROGRAM), codes::WRONG_TOKEN_PROGRAM)?;\n", ""),
    ("the owner needn't set prices", "program.rt", "    check(holds_key(raw, 8, who), codes::NOT_OWNER)?;\n    read_book(raw)?;\n    let (a, b, c, d)", "    read_book(raw)?;\n    let (a, b, c, d)"),
    ("the owner needn't change settings", "program.rt", "    check(holds_key(raw, 8, who), codes::NOT_OWNER)?;\n    let (listing, pool)", "    let (listing, pool)"),
    ("the owner needn't give seats", "program.rt", "    check(holds_key(raw, 8, who), codes::NOT_OWNER)?;\n    read_book(raw)?;\n    let count", "    read_book(raw)?;\n    let count"),
    ("a senseless price", "program.rt", "    check(sensible(a, b) && sensible(c, d), codes::SENSELESS_PRICE)?;\n", ""),
    ("new settings aren't asked of the kernel", "program.rt", "    let listing = listing.reset(new.weights, new.limits, new.cap)?;\n", ""),
    ("new settings without the interest until then", "program.rt", "let pool = pool.reset(now, terms.terms, terms.limits)?;", "let pool = pool.reset(pool.last_time, terms.terms, terms.limits)?;"),
    ("new settings aren't stored", "program.rt", "    write_settings(raw, data);\n    write_counts(raw, listing.total, &pool);", "    write_counts(raw, listing.total, &pool);"),
    ("a lender pays no interest on time", "program.rt", "until_now(pool, true, now)?.supply", "until_now(pool, false, now)?.supply"),
    ("a lender leaves without the interest", "program.rt", "until_now(pool, true, now)?.redeem", "until_now(pool, false, now)?.redeem"),
    ("a loan without the interest until then", "program.rt", "standing(raw, listing, until_now(pool, true, now)?, seat, now);", "standing(raw, listing, until_now(pool, false, now)?, seat, now);"),
    ("a debt is paid without its interest", "program.rt", "portfolio.repay(until_now(pool, true, now)?", "portfolio.repay(until_now(pool, false, now)?"),
    ("a withdrawal without the interest until then", "program.rt", "let pool = until_now(pool, 0 < seat.debt, now)?", "let pool = until_now(pool, false, now)?"),
    ("a liquidation without the interest until then", "program.rt", "standing(raw, listing, until_now(pool, true, now)?, theirs, now);", "standing(raw, listing, until_now(pool, false, now)?, theirs, now);"),
    ("the kernel doesn't hear of the debt", "program.rt", "    portfolio.debts[0].amount = seat.debt;\n", ""),
    ("the kernel doesn't hear of the flag", "program.rt", "    portfolio.flag = seat.flag;\n", ""),
    ("the kernel hears the cash's price for the collateral", "program.rt", "read_price(raw, COLLATERAL_QUOTE, listing.limits, now)", "read_price(raw, CASH_QUOTE, listing.limits, now)"),
    ("a liquidator needn't be a member", "program.rt", "    let mine = own_seat(raw, place, who)?;\n", "    let mine = seat(raw, place)?;\n"),
    ("one liquidates oneself", "program.rt", "    check(place != other, codes::NO_SEAT)?;\n", ""),
    ("the seized collateral stays counted", "program.rt", "portfolio.deposit(trade.listing, 0, 0, trade.seized)?", "portfolio.deposit(listing, 0, 0, trade.seized)?"),
    ("the liquidator gets nothing", "program.rt", "    write_seat(raw, place, changed(mine, &portfolio));\n", ""),
    ("the least collateral isn't asked for", "program.rt", "standing.liquidate(listing, 0, 0, limit, least)?", "standing.liquidate(listing, 0, 0, limit, 0)?"),
    ("the least shares aren't asked for", "program.rt", ".supply(amount, least)?", ".supply(amount, 0)?"),
    ("the least atoms aren't asked for", "program.rt", ".redeem(seat.shares, shares, least)?", ".redeem(seat.shares, shares, 0)?"),
    ("the pool isn't stored", "program.rt", "    standing.borrow(0, 0, amount)?;\n    save(raw, listing.total, &standing.loans[0].pool, place", "    standing.borrow(0, 0, amount)?;\n    save(raw, listing.total, &pool, place"),
    ("a flag leaves the pool as it was", "program.rt", "byte(data, 0) == 11)?;\n    save(raw, listing.total, &standing.loans[0].pool, place", "byte(data, 0) == 11)?;\n    save(raw, listing.total, &pool, place"),
    ("a loan for nothing", "program.rt", "    standing.borrow(0, 0, amount)?;\n", ""),
    ("a payment that costs nothing", "program.rt", "Ok(Flow::In(true, cost))", "Ok(Flow::In(true, 0))"),
    ("a liquidation that costs nothing", "program.rt", "Ok(Flow::In(true, trade.cost))", "Ok(Flow::In(true, 0))"),
    ("a deposit that nobody pays", "program.rt", "Ok(Flow::In(false, amount))", "Ok(Flow::Stays)"),
    ("collateral is paid in cash", "program.rt", "Ok(Flow::Out(false, amount))", "Ok(Flow::Out(true, amount))"),
    ("nobody takes a flag off", "program.rt", "        11 | 12 => mark(", "        11 => mark("),
    ("only the owner flags", "program.rt", "    let seat = seat(raw, place)?;\n    let (listing", "    check(holds_key(raw, 8, who), codes::NOT_OWNER)?;\n    let seat = seat(raw, place)?;\n    let (listing"),
    ("only the member flags", "program.rt", "    let seat = seat(raw, place)?;\n    let (listing", "    let seat = own_seat(raw, place, who)?;\n    let (listing"),
    ("a flag and its end are mistaken for each other", "program.rt", "byte(data, 0) == 11", "byte(data, 0) != 11"),
    ("any flag comes and goes", "program.rt", "    if to { standing.flag() } else { standing.unflag() }\n", "    standing.portfolio.flag = to;\n    Ok(())\n"),
    ("a flag before the interest", "program.rt", "let mut standing = standing(raw, listing, until_now(pool, 0 < seat.debt, now)?, seat, now);\n    set_flag", "let mut standing = standing(raw, listing, until_now(pool, false, now)?, seat, now);\n    set_flag"),
    ("a flag isn't stored", "layout.rt", "write_u64(raw, at + 56, if seat.flag { 1 } else { 0 });", "write_u64(raw, at + 56, 0);"),
    ("what a window lets go isn't stored", "layout.rt", "    write_u64(raw, ROOM, pool.room);\n", ""),
    ("old quotes look new", "program.rt", "write_quotes(raw, a, b, c, d, now);", "write_quotes(raw, a, b, c, d, now + 1);"),
]
TESTS = [["programs/minimal/tests/test_circle.py", "--elf", "{minimal}", "--steps", "8000", "--seed", "7", "--wrong-every", "10"]]
WIDE = True  # A trial of all of it takes minutes, so only the function with the fault is tried.
# The circle's contracts say that what it does is right, and nothing of what it refuses. So these pass the prover, as they
# have to: they refuse something that is fine. The tests have to catch them.
TOO_STRICT = ("the last seats are of no use", "nobody liquidates their own other seat", "nobody takes a flag off", "only the owner flags")
