//! What adapters of programs that pay with tokens share: how an account looks to the proved code, and the
//! transfer of the token program, with a look at both balances after it.

use super::runtime::{self, Named, Raw};
use accounts::token::{token_amount, transfer_data, TOKEN_SIZE};
use accounts::transfer::{settled, Transfer};
use accounts::view::View;

/// The first seed of a vault's authority
pub const NAME: &[u8] = b"vault";
/// The code of an account that isn't what it should be
pub const WRONG_ACCOUNT: u64 = 251;

pub unsafe fn view<'a>(raw: Raw) -> View<'a> {
    View { key: raw.key(), owner: raw.owner(), signer: raw.signer(), writable: raw.writable(), lamports: raw.lamports(), data: raw.bytes() }
}

unsafe fn balance(account: Raw) -> Result<u64, u64> {
    let data = account.bytes();
    if data.len() == TOKEN_SIZE { Ok(token_amount(data)) } else { Err(WRONG_ACCOUNT) }
}

/// Has the token program do a `Transfer`, and checks both balances after it.
#[inline(never)]
pub unsafe fn transfer(accounts: &[Raw], tokens: Raw, transfer: Transfer) -> Result<(), u64> {
    let (from, to) = (accounts[transfer.from], accounts[transfer.to]);
    let before = (balance(from)?, balance(to)?);
    let named = [
        Named { account: from, writable: true, signer: false },
        Named { account: to, writable: true, signer: false },
        Named { account: accounts[transfer.authority], writable: false, signer: true },
    ];
    let (place, bump) = transfer.asset.unwrap_or((0, 0));
    let bump = [bump];
    let seeds = if transfer.asset.is_some() { Some([NAME, accounts[place].key(), &bump]) } else { None };
    runtime::invoke::<3, 4, 3>(named, tokens, &transfer_data(transfer.amount), seeds)?;
    settled(transfer, before, (balance(from)?, balance(to)?))
}
