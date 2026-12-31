//! Runs the lending circle on Solana, built by Rust's compiler, as a second opinion on the proved program. Nothing proves
//! the unsafe code here, in `paying` and in `runtime`.

#![no_std]

mod paying;
mod runtime;

use minimal::layout::SIZE;
use minimal::program::run;
use paying::{transfer, view, NAME, WRONG_ACCOUNT};

/// One more than an instruction may name: `read` leaves out any further ones.
const MAX_ACCOUNTS: usize = 7;
/// Where the token program stands
const TOKENS: usize = 5;

unsafe fn process(input: *mut u8) -> Result<(), u64> {
    let mut raw = [runtime::nothing(); MAX_ACCOUNTS];
    let (count, data, program) = runtime::read(input, &mut raw);
    if count == 0 {
        return Err(WRONG_ACCOUNT);
    }
    let raw = &raw[..count];
    let now = runtime::clock()?.seconds.try_into().map_err(|_| runtime::UNSUPPORTED_SYSVAR)?;
    let authority = if data.len() == 106 && data[0] == 0 { runtime::derive(NAME, raw[0].key(), data[105], program) } else { None };
    let mut seen = [view(raw[0]); MAX_ACCOUNTS];
    for (place, account) in seen.iter_mut().zip(raw) {
        *place = view(*account);
    }
    let new = &mut *(runtime::heap() as *mut [u8; SIZE]);
    new.fill(0);
    let moved = run(program, authority, now, &seen[..count], data, new)?;
    if let Some(moved) = moved {
        transfer(raw, raw[TOKENS], moved)?;
    }
    raw[0].bytes_mut().copy_from_slice(new);
    Ok(())
}

/// # Safety
///
/// Only the runtime may call this, with its buffer of accounts.
#[no_mangle]
pub unsafe extern "C" fn entrypoint(input: *mut u8) -> u64 {
    runtime::answer(process(input), WRONG_ACCOUNT)
}
