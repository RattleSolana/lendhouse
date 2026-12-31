//! Solana's side of the adapters: the runtime's buffer of accounts, its system calls, and calls of other
//! programs. All of the unsafe code is here and in the adapters.

#[cfg(target_os = "solana")]
use core::panic::PanicInfo;
use core::ptr;
use core::slice;

pub type Key = [u8; 32];

/// The bytes that the runtime leaves after an account's data, for it to grow
const SPARE: usize = 10 * 1024;
pub const UNSUPPORTED_SYSVAR: u64 = 0x11_0000_0000;

extern "C" {
    fn sol_create_program_address(seeds: *const Bytes, count: u64, program: *const Key, out: *mut Key) -> u64;
    fn sol_get_clock_sysvar(clock: *mut Clock) -> u64;
    fn sol_get_sysvar(id: *const Key, out: *mut u8, offset: u64, length: u64) -> u64;
    fn sol_invoke_signed_c(
        instruction: *const Instruction,
        accounts: *const AccountInfo,
        account_count: u64,
        signers: *const Signer,
        signer_count: u64,
    ) -> u64;
    fn sol_try_find_program_address(
        seeds: *const Bytes,
        count: u64,
        program: *const Key,
        out: *mut Key,
        bump: *mut u8,
    ) -> u64;
    #[cfg(target_os = "solana")]
    fn sol_panic_(file: *const u8, len: u64, line: u64, column: u64) -> !;
    #[cfg(not(target_os = "solana"))]
    fn test_heap() -> *mut u8;
}

/// Where the runtime gives each instruction 32 KiB
pub const HEAP: usize = 0x3_0000_0000;

pub fn heap() -> *mut u8 {
    #[cfg(target_os = "solana")]
    return HEAP as *mut u8;
    #[cfg(not(target_os = "solana"))]
    unsafe {
        test_heap()
    }
}

#[repr(C)]
#[derive(Clone, Copy)]
struct Bytes {
    start: *const u8,
    len: u64,
}

fn bytes(of: &[u8]) -> Bytes {
    Bytes { start: of.as_ptr(), len: of.len() as u64 }
}

#[repr(C)]
#[derive(Default)]
pub struct Clock {
    pub slot: u64,
    epoch_start: i64,
    epoch: u64,
    leader_epoch: u64,
    /// Since 1970, as the block before this one says. docs/assumptions.md has what is assumed of it.
    pub seconds: i64,
}

#[repr(C)]
struct Signer {
    seeds: *const Bytes,
    count: u64,
}

#[repr(C)]
#[derive(Clone, Copy)]
struct Meta {
    key: *const u8,
    writable: bool,
    signer: bool,
}

#[repr(C)]
struct Instruction {
    program: *const u8,
    accounts: *const Meta,
    account_count: u64,
    data: *const u8,
    data_len: u64,
}

#[repr(C)]
#[derive(Clone, Copy)]
struct AccountInfo {
    key: *const u8,
    lamports: *const u8,
    data_len: u64,
    data: *const u8,
    owner: *const u8,
    rent_epoch: u64,
    signer: bool,
    writable: bool,
    executable: bool,
}

/// An account in the runtime's buffer: 8 bytes of flags, its key, its owner, its lamports, the
/// length of its data, and the data
#[derive(Clone, Copy)]
pub struct Raw(*mut u8);

impl Raw {
    pub unsafe fn key<'a>(self) -> &'a Key {
        &*(self.0.add(8) as *const Key)
    }

    pub unsafe fn owner<'a>(self) -> &'a Key {
        &*(self.0.add(40) as *const Key)
    }

    pub unsafe fn signer(self) -> bool {
        *self.0.add(1) != 0
    }

    pub unsafe fn writable(self) -> bool {
        *self.0.add(2) != 0
    }

    pub unsafe fn lamports(self) -> u64 {
        ptr::read(self.0.add(72) as *const u64)
    }

    unsafe fn len(self) -> usize {
        ptr::read(self.0.add(80) as *const u64) as usize
    }

    pub unsafe fn data(self) -> *mut u8 {
        self.0.add(88)
    }

    pub unsafe fn bytes<'a>(self) -> &'a [u8] {
        slice::from_raw_parts(self.data(), self.len())
    }

    /// No other reference to the data may be in use.
    pub unsafe fn bytes_mut<'a>(self) -> &'a mut [u8] {
        slice::from_raw_parts_mut(self.data(), self.len())
    }

    unsafe fn info(self) -> AccountInfo {
        AccountInfo {
            key: self.0.add(8),
            lamports: self.0.add(72),
            data_len: self.len() as u64,
            data: self.data(),
            owner: self.0.add(40),
            rent_epoch: 0,
            signer: self.signer(),
            writable: self.writable(),
            executable: *self.0.add(3) != 0,
        }
    }
}

/// Reads the runtime's buffer: how many accounts of it are in `raw`, the instruction, and the address
/// of the program. Accounts that don't fit into `raw` are left out.
pub unsafe fn read<'a>(input: *mut u8, raw: &mut [Raw]) -> (usize, &'a [u8], &'a Key) {
    let count = ptr::read(input as *const u64) as usize;
    let mut next = input.add(8);
    for i in 0..count {
        let account = Raw(next);
        let repeats = *next as usize;
        if repeats == 0xff {
            next = account.data().add(account.len() + SPARE);
            next = next.add(next.align_offset(8));
        }
        next = next.add(8);
        if i < raw.len() {
            // A duplicate stands as the account that it repeats.
            raw[i] = if repeats == 0xff { account } else { raw[repeats] };
        }
    }
    let data = slice::from_raw_parts(next.add(8), ptr::read(next as *const u64) as usize);
    (count.min(raw.len()), data, &*(next.add(8 + data.len()) as *const Key))
}

pub const fn nothing() -> Raw {
    Raw(ptr::null_mut())
}

pub fn clock() -> Result<Clock, u64> {
    let mut clock = Clock::default();
    let failed = unsafe { sol_get_clock_sysvar(&mut clock) };
    if failed == 0 { Ok(clock) } else { Err(UNSUPPORTED_SYSVAR) }
}

/// `SysvarLastRestartS1ot1111111111111111111111`
const LAST_RESTART: Key = [
    6, 167, 213, 23, 25, 6, 221, 225, 205, 63, 148, 125, 202, 180, 200, 244,
    244, 245, 27, 173, 15, 152, 19, 184, 0, 210, 137, 71, 31, 192, 0, 0,
];

/// The slot of Solana's last restart, or 0 if there was none
pub fn last_restart() -> Result<u64, u64> {
    let mut slot = [0; 8];
    let failed = unsafe { sol_get_sysvar(&LAST_RESTART, slot.as_mut_ptr(), 0, 8) };
    if failed == 0 { Ok(u64::from_le_bytes(slot)) } else { Err(UNSUPPORTED_SYSVAR) }
}

/// The address of `program` for the seeds `name`, `of` and `bump`, unless it is on the curve
pub fn derive(name: &[u8], of: &Key, bump: u8, program: &Key) -> Option<Key> {
    let mut out = [0; 32];
    let bump = [bump];
    let seeds = [bytes(name), bytes(of), bytes(&bump)];
    let failed = unsafe { sol_create_program_address(seeds.as_ptr(), 3, program, &mut out) };
    if failed == 0 { Some(out) } else { None }
}

/// An account for a call, and whether the program that is called may write it, and has its signature
#[derive(Clone, Copy)]
pub struct Named {
    pub account: Raw,
    pub writable: bool,
    pub signer: bool,
}

/// Has `program` run `data` on `accounts`. With `seeds`, the caller signs for the address that they give.
/// `M` has to be `N + 1`.
pub unsafe fn invoke<const N: usize, const M: usize, const K: usize>(
    accounts: [Named; N],
    program: Raw,
    data: &[u8],
    seeds: Option<[&[u8]; K]>,
) -> Result<(), u64> {
    const { assert!(M == N + 1) };
    let mut metas = [Meta { key: ptr::null(), writable: false, signer: false }; N];
    let mut infos = [program.info(); M];
    for i in 0..N {
        let Named { account, writable, signer } = accounts[i];
        metas[i] = Meta { key: account.0.add(8), writable, signer };
        infos[i] = account.info();
    }
    let instruction = Instruction {
        program: program.0.add(8),
        accounts: metas.as_ptr(),
        account_count: N as u64,
        data: data.as_ptr(),
        data_len: data.len() as u64,
    };
    let failed = match seeds {
        Some(seeds) => {
            let seeds = seeds.map(bytes);
            let signer = Signer { seeds: seeds.as_ptr(), count: K as u64 };
            sol_invoke_signed_c(&instruction, infos.as_ptr(), M as u64, &signer, 1)
        }
        None => sol_invoke_signed_c(&instruction, infos.as_ptr(), M as u64, ptr::null(), 0),
    };
    if failed == 0 { Ok(()) } else { Err(failed) }
}

/// The seeds of an address and its bump. A seed that is empty changes nothing, so these are for addresses with fewer
/// seeds too.
#[allow(dead_code)]
pub type Seeds<'a> = [&'a [u8]; 4];

/// The address of `program` for these seeds, with the highest bump that gives one, and that
#[allow(dead_code)]
pub fn find(seeds: [&[u8]; 3], program: &Key) -> Option<(Key, u8)> {
    let (mut out, mut bump) = ([0; 32], 0);
    let seeds = seeds.map(bytes);
    let failed = unsafe { sol_try_find_program_address(seeds.as_ptr(), 3, program, &mut out, &mut bump) };
    if failed == 0 { Some((out, bump)) } else { None }
}

/// As `invoke`, but the caller can sign for several addresses. The kernels don't use it, so that their binaries stay
/// as they were when the audit began.
#[allow(dead_code)]
pub unsafe fn invoke_for<const N: usize, const M: usize, const S: usize>(
    accounts: [Named; N],
    program: Raw,
    data: &[u8],
    signers: [Seeds; S],
) -> Result<(), u64> {
    const { assert!(M == N + 1) };
    let mut infos = [program.info(); M];
    for (info, named) in infos.iter_mut().zip(accounts) {
        *info = named.account.info();
    }
    let metas = accounts.map(|Named { account, writable, signer }| Meta { key: account.0.add(8), writable, signer });
    let instruction = Instruction {
        program: program.0.add(8),
        accounts: metas.as_ptr(),
        account_count: N as u64,
        data: data.as_ptr(),
        data_len: data.len() as u64,
    };
    let seeds = signers.map(|seeds| seeds.map(bytes));
    let signers = seeds.each_ref().map(|seeds| Signer { seeds: seeds.as_ptr(), count: 4 });
    let failed = sol_invoke_signed_c(&instruction, infos.as_ptr(), M as u64, signers.as_ptr(), S as u64);
    if failed == 0 { Ok(()) } else { Err(failed) }
}

/// What the entrypoint returns. 0 would mean success, so an error is never that.
pub fn answer(result: Result<(), u64>, zero: u64) -> u64 {
    match result {
        Ok(()) => 0,
        Err(0) => zero,
        Err(code) => code,
    }
}

#[cfg(target_os = "solana")]
#[panic_handler]
fn panic(_: &PanicInfo) -> ! {
    unsafe { sol_panic_(ptr::null(), 0, 0, 0) }
}
