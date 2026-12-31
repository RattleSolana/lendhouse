//! JSON-lines LiteSVM server for differential testing of the experimental
//! Lendhouse programs ELF. Research tooling only; it proves nothing about
//! safety for real funds.
//!
//! Usage: `litesvm <kernel.so> [--token-program p-token|spl-token]`; then one
//! JSON request per stdin line, one
//! JSON reply per stdout line. The runner is deliberately thin: it owns
//! LiteSVM, deterministic named keypairs and transaction assembly. All
//! account layouts, instruction encodings and comparisons live in the
//! Python driver (`tests/chain.py`).
//!
//! Every name maps to an address. A plain name is a deterministic keypair
//! (secret = sha256("lendhouse-v24-litesvm:" + name)), so runs are
//! reproducible. The text stays as it is, since proved programs may have such an address in their bytes. `@program`, `@token`,
//! `@token2022`, `@system`, `@payer` are reserved; `pda` registers a program-derived address under a name.
//!
//! Token program selection (`--token-program`): `p-token` (default) is the
//! LiteSVM 0.18.2 default, where the mainnet feature
//! `replace_spl_token_with_p_token` is active and Tokenkeg… runs the bundled
//! pinocchio p-token. `spl-token` builds the same LiteSVM environment with
//! that one feature deactivated, so LiteSVM loads its bundled classic
//! `spl_token-3.5.0.so` at Tokenkeg… under BPFLoader2. Token-2022 (bundled
//! `spl_token_2022-11.0.0.so`) is present at Tokenz… in both modes; the programs
//! must reject it.

use std::collections::HashMap;
use std::io::{BufRead, Write};

use agave_feature_set::replace_spl_token_with_p_token;
use litesvm::types::FailedTransactionMetadata;
use litesvm::LiteSVM;
use solana_compute_budget::compute_budget::ComputeBudget;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use solana_account::{Account, AccountSharedData};
use solana_address::Address;
use solana_instruction::{AccountMeta, Instruction};
use solana_keypair::Keypair;
use solana_message::Message;
use solana_signer::Signer;
use solana_transaction::Transaction;

const TOKEN_PROGRAM_ID: Address =
    Address::from_str_const("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA");
const TOKEN_2022_PROGRAM_ID: Address =
    Address::from_str_const("TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb");
const SYSTEM_PROGRAM_ID: Address = Address::from_str_const("11111111111111111111111111111111");
const BPF_LOADER_ID: Address =
    Address::from_str_const("BPFLoader2111111111111111111111111111111111");
const BPF_LOADER_DEPRECATED_ID: Address =
    Address::from_str_const("BPFLoader1111111111111111111111111111111111");
const BPF_LOADER_UPGRADEABLE_ID: Address =
    Address::from_str_const("BPFLoaderUpgradeab1e11111111111111111111111");
/// `UpgradeableLoaderState::ProgramData` metadata length (tag + slot + authority option).
const PROGRAMDATA_METADATA_LEN: usize = 45;

/// Which implementation LiteSVM loads at the SPL Token program id.
#[derive(Clone, Copy, PartialEq, Eq)]
enum TokenImpl {
    PToken,
    SplToken,
}

impl TokenImpl {
    fn parse(s: &str) -> Result<Self, String> {
        match s {
            "p-token" => Ok(Self::PToken),
            "spl-token" => Ok(Self::SplToken),
            _ => Err(format!("unknown token program {s:?} (expected p-token|spl-token)")),
        }
    }

    fn name(self) -> &'static str {
        match self {
            Self::PToken => "p-token",
            Self::SplToken => "spl-token",
        }
    }

    /// The LiteSVM 0.18.2 basic environment (`LiteSVM::new()`), except that for
    /// `SplToken` the p-token replacement feature is deactivated before the
    /// default programs are loaded. The builder sequence mirrors
    /// `LiteSVM::into_basic` (no precompiles feature is enabled in this crate).
    fn new_svm(self) -> LiteSVM {
        match self {
            Self::PToken => LiteSVM::new(),
            Self::SplToken => {
                let mut fs = LiteSVM::mainnet_feature_set();
                fs.deactivate(&replace_spl_token_with_p_token::id());
                LiteSVM::default()
                    .with_feature_set(fs)
                    .with_builtins()
                    .with_lamports(1_000_000u64 * 1_000_000_000)
                    .with_sysvars()
                    .with_feature_accounts()
                    .with_default_programs()
                    .with_sigverify(true)
                    .with_blockhash_check(true)
            }
        }
    }
}

struct Runner {
    svm: LiteSVM,
    program: Address,
    keys: HashMap<String, Keypair>,
    addrs: HashMap<String, Address>,
}

fn keypair_for(name: &str) -> Keypair {
    let mut h = Sha256::new();
    h.update(b"lendhouse-v24-litesvm:");
    h.update(name.as_bytes());
    let seed: [u8; 32] = h.finalize().into();
    Keypair::new_from_array(seed)
}

fn hex_encode(b: &[u8]) -> String {
    let mut s = String::with_capacity(b.len() * 2);
    for x in b {
        s.push_str(&format!("{:02x}", x));
    }
    s
}

fn hex_decode(s: &str) -> Result<Vec<u8>, String> {
    if s.len() % 2 != 0 {
        return Err("odd hex length".into());
    }
    (0..s.len())
        .step_by(2)
        .map(|i| u8::from_str_radix(&s[i..i + 2], 16).map_err(|e| e.to_string()))
        .collect()
}

impl Runner {
    fn addr(&mut self, name: &str) -> Address {
        match name {
            "@program" => return self.program,
            "@token" => return TOKEN_PROGRAM_ID,
            "@token2022" => return TOKEN_2022_PROGRAM_ID,
            "@system" => return SYSTEM_PROGRAM_ID,
            _ => {}
        }
        if let Some(a) = self.addrs.get(name) {
            return *a;
        }
        let kp = keypair_for(name);
        let a = kp.pubkey();
        self.keys.insert(name.to_string(), kp);
        self.addrs.insert(name.to_string(), a);
        a
    }

    fn account_json(&self, a: &Address) -> Value {
        self.svm.get_account(a).map_or(Value::Null, |acc| account_json(&acc))
    }

    /// The executable bytes behind a program account: the account data for
    /// BPFLoader1/2, the ProgramData payload for the upgradeable loader.
    fn program_elf(&self, a: &Address) -> Result<(Address, Vec<u8>), String> {
        let acc = self.svm.get_account(a).ok_or(format!("no account {a}"))?;
        if !acc.executable {
            return Err(format!("{a} is not executable"));
        }
        if acc.owner == BPF_LOADER_ID || acc.owner == BPF_LOADER_DEPRECATED_ID {
            return Ok((acc.owner, acc.data));
        }
        if acc.owner == BPF_LOADER_UPGRADEABLE_ID && acc.data.len() >= 36 {
            let pd = Address::try_from(&acc.data[4..36]).map_err(|e| format!("{e:?}"))?;
            let pda = self.svm.get_account(&pd).ok_or(format!("no programdata {pd}"))?;
            if pda.data.len() < PROGRAMDATA_METADATA_LEN {
                return Err("short programdata".into());
            }
            return Ok((acc.owner, pda.data[PROGRAMDATA_METADATA_LEN..].to_vec()));
        }
        Err(format!("{a} has unsupported loader {}", acc.owner))
    }

    fn program_info(&self, a: &Address) -> Value {
        match self.program_elf(a) {
            Ok((loader, elf)) => json!({
                "addr": a.to_string(), "loader": loader.to_string(),
                "elf_sha256": hex_encode(&Sha256::digest(&elf)), "elf_size": elf.len(),
            }),
            Err(e) => json!({"addr": a.to_string(), "error": e}),
        }
    }

    fn handle(&mut self, req: &Value) -> Result<Value, String> {
        let cmd = req["cmd"].as_str().ok_or("missing cmd")?;
        let s = |k: &str| -> Result<String, String> {
            req[k].as_str().map(str::to_string).ok_or(format!("missing string {k}"))
        };
        let u = |k: &str| -> Result<u64, String> { req[k].as_u64().ok_or(format!("missing u64 {k}")) };
        match cmd {
            "addr" => {
                let a = self.addr(&s("name")?);
                Ok(json!({"addr": a.to_string()}))
            }
            "address" => {
                // Gives an address a name, for an account that no key here signs for.
                let a: Address = s("address")?.parse().map_err(|e| format!("{e:?}"))?;
                self.addrs.insert(s("name")?, a);
                Ok(json!({}))
            }
            "pda" => {
                // `seeds` in hex, or [tag bytes, address(of)], for `program`, or else the kernel. Registers the PDA under `name`.
                let program = match req["program"].as_str() {
                    Some(name) => self.addr(name),
                    None => self.program,
                };
                let seeds = match req["seeds"].as_array() {
                    Some(list) => {
                        list.iter().map(|x| hex_decode(x.as_str().unwrap_or("?"))).collect::<Result<Vec<_>, _>>()?
                    }
                    None => vec![s("tag")?.into_bytes(), self.addr(&s("of")?).to_bytes().to_vec()],
                };
                let seeds: Vec<&[u8]> = seeds.iter().map(Vec::as_slice).collect();
                let (pda, bump) = Address::find_program_address(&seeds, &program);
                self.addrs.insert(s("name")?, pda);
                Ok(json!({"addr": pda.to_string(), "bump": bump}))
            }
            "airdrop" => {
                let a = self.addr(&s("name")?);
                self.svm.airdrop(&a, u("lamports")?).map_err(|e| format!("{:?}", e.err))?;
                Ok(json!({}))
            }
            "set_account" => {
                let a = self.addr(&s("name")?);
                let owner = self.addr(&s("owner")?);
                let data = hex_decode(&s("data")?)?;
                let lamports = req["lamports"].as_u64().unwrap_or(1_000_000_000);
                self.svm
                    .set_account(a, Account { lamports, data, owner, executable: false, rent_epoch: 0 })
                    .map_err(|e| format!("{:?}", e))?;
                Ok(json!({"addr": a.to_string()}))
            }
            "get" => {
                let names = req["names"].as_array().ok_or("missing names")?;
                let mut out = serde_json::Map::new();
                for n in names {
                    let n = n.as_str().ok_or("name not string")?;
                    let a = self.addr(n);
                    out.insert(n.to_string(), self.account_json(&a));
                }
                Ok(Value::Object(out))
            }
            "warp" => {
                self.svm.warp_to_slot(u("slot")?);
                Ok(json!({}))
            }
            "set_time" => {
                // The time of the chain's clock, in seconds, which has nothing to do with its slot here
                let mut c: solana_clock::Clock = self.svm.get_sysvar();
                c.unix_timestamp = req["time"].as_i64().ok_or("missing i64 time")?;
                self.svm.set_sysvar(&c);
                Ok(json!({}))
            }
            "set_restart" => {
                // The slot of the chain's last restart, or 0 for none
                self.svm.set_sysvar(&solana_last_restart_slot::LastRestartSlot { last_restart_slot: u("slot")? });
                Ok(json!({}))
            }
            "slot" => {
                let c: solana_clock::Clock = self.svm.get_sysvar();
                let r: solana_last_restart_slot::LastRestartSlot = self.svm.get_sysvar();
                Ok(json!({"slot": c.slot, "time": c.unix_timestamp, "restart": r.last_restart_slot}))
            }
            "program_info" => {
                let a = self.addr(&s("name")?);
                Ok(self.program_info(&a))
            }
            "deploy" => {
                // Deploy an sBPF ELF from a file (upgradeable loader) under `name`.
                let a = self.addr(&s("name")?);
                let elf = std::fs::read(s("path")?).map_err(|e| e.to_string())?;
                self.svm.add_program(a, &elf).map_err(|e| format!("{e:?}"))?;
                Ok(self.program_info(&a))
            }
            "clone_program" => {
                // Deploy the executable of program `from` at a fresh address `name`.
                let from = self.addr(&s("from")?);
                let a = self.addr(&s("name")?);
                let (_, elf) = self.program_elf(&from)?;
                self.svm.add_program(a, &elf).map_err(|e| format!("{e:?}"))?;
                Ok(self.program_info(&a))
            }
            "send" => self.send(req),
            "simulate" => self.simulate(req),
            _ => Err(format!("unknown cmd {cmd}")),
        }
    }

    /// One instruction exactly as described: account order, signer and writable flags, raw data
    fn instruction(&mut self, req: &Value) -> Result<Instruction, String> {
        let program = self.addr(req["program"].as_str().ok_or("missing program")?);
        let data = hex_decode(req["data"].as_str().ok_or("missing data")?)?;
        let mut metas = Vec::new();
        for m in req["accounts"].as_array().ok_or("missing accounts")? {
            let name = m[0].as_str().ok_or("account name")?;
            let signer = m[1].as_bool().ok_or("signer flag")?;
            let writable = m[2].as_bool().ok_or("writable flag")?;
            let a = self.addr(name);
            metas.push(if writable { AccountMeta::new(a, signer) } else { AccountMeta::new_readonly(a, signer) });
        }
        Ok(Instruction { program_id: program, accounts: metas, data })
    }

    /// The transaction of these instructions, signed by every keypair that the message requires. The fee
    /// payer `@payer` is a separate account.
    fn transaction(&mut self, requests: &[&Value]) -> Result<Transaction, String> {
        let mut ixs = Vec::new();
        for req in requests {
            ixs.push(self.instruction(req)?);
        }
        let payer = self.addr("@payer");
        let msg = Message::new(&ixs, Some(&payer));
        let nsig = msg.header.num_required_signatures as usize;
        let mut signers: Vec<&Keypair> = Vec::new();
        for k in &msg.account_keys[..nsig] {
            let kp = self
                .keys
                .values()
                .find(|kp| kp.pubkey() == *k)
                .ok_or(format!("no keypair for required signer {k}"))?;
            signers.push(kp);
        }
        self.svm.expire_blockhash();
        let mut tx = Transaction::new_unsigned(msg);
        tx.try_sign(&signers, self.svm.latest_blockhash()).map_err(|e| e.to_string())?;
        Ok(tx)
    }

    /// Execute one instruction, after those in `before` if there are any, as one transaction.
    fn send(&mut self, req: &Value) -> Result<Value, String> {
        let requests: Vec<&Value> = req["before"].as_array().into_iter().flatten().chain([req]).collect();
        let tx = self.transaction(&requests)?;
        match self.svm.send_transaction(tx) {
            Ok(meta) => Ok(json!({"ok": true, "cu": meta.compute_units_consumed, "logs": meta.logs})),
            Err(f) => Ok(failure(&f)),
        }
    }

    /// What `instructions` would do as one transaction, with the accounts `names` after it
    fn simulate(&mut self, req: &Value) -> Result<Value, String> {
        let requests: Vec<&Value> = req["instructions"].as_array().into_iter().flatten().collect();
        let tx = self.transaction(&requests)?;
        let done = match self.svm.simulate_transaction(tx) {
            Ok(done) => done,
            Err(f) => return Ok(failure(&f)),
        };
        let after: HashMap<Address, AccountSharedData> = done.post_accounts.into_iter().collect();
        let mut accounts = serde_json::Map::new();
        for n in req["names"].as_array().ok_or("missing names")? {
            let n = n.as_str().ok_or("name not string")?;
            let a = self.addr(n);
            let account = match after.get(&a) {
                Some(account) => account_json(&Account::from(account.clone())),
                None => self.account_json(&a),
            };
            accounts.insert(n.to_string(), account);
        }
        Ok(json!({"ok": true, "logs": done.meta.logs, "accounts": accounts}))
    }
}

fn failure(f: &FailedTransactionMetadata) -> Value {
    let (ix_err, custom) = match &f.err {
        solana_transaction::TransactionError::InstructionError(_, e) => {
            let custom = match e {
                solana_instruction::error::InstructionError::Custom(c) => Some(*c),
                _ => None,
            };
            (Some(format!("{:?}", e)), custom)
        }
        _ => (None, None),
    };
    json!({
        "ok": false,
        "err": format!("{:?}", f.err),
        "ix_err": ix_err,
        "custom": custom,
        "cu": f.meta.compute_units_consumed,
        "logs": f.meta.logs,
    })
}

fn account_json(acc: &Account) -> Value {
    json!({
        "owner": acc.owner.to_string(),
        "lamports": acc.lamports,
        "executable": acc.executable,
        "data": hex_encode(&acc.data),
    })
}

fn main() {
    const USAGE: &str = "usage: litesvm <kernel.so> [--token-program p-token|spl-token]";
    let args: Vec<String> = std::env::args().skip(1).collect();
    let (so_path, token) = match args.as_slice() {
        [elf] => (elf.clone(), TokenImpl::PToken),
        [elf, flag, t] if flag == "--token-program" => {
            (elf.clone(), TokenImpl::parse(t).unwrap_or_else(|e| panic!("{e}; {USAGE}")))
        }
        _ => panic!("{USAGE}"),
    };
    let elf = std::fs::read(&so_path).unwrap_or_else(|e| panic!("read {so_path}: {e}"));
    let sha = hex_encode(&Sha256::digest(&elf));
    let mut svm = token.new_svm();
    // A transaction may ask for up to 1.4 million units. Without that it gets 200,000 for each instruction.
    if let Ok(units) = std::env::var("COMPUTE_UNITS") {
        let mut budget = ComputeBudget::new_with_defaults(true);
        budget.compute_unit_limit = units.parse().expect("COMPUTE_UNITS is a number");
        svm = svm.with_compute_budget(budget);
    }
    let program = keypair_for("@program").pubkey();
    svm.add_program(program, &elf).expect("ELF load failed");
    let token_loader = svm.get_account(&TOKEN_PROGRAM_ID).map(|a| a.owner);
    let token_impl = match token_loader {
        Some(o) if o == BPF_LOADER_ID => "spl_token-3.5.0 (litesvm bundled, BPFLoader2)",
        Some(_) => "pinocchio p-token (litesvm bundled, upgradeable loader)",
        None => "missing",
    };
    let mut r = Runner { svm, program, keys: HashMap::new(), addrs: HashMap::new() };
    let token_info = r.program_info(&TOKEN_PROGRAM_ID);
    let token2022_info = r.program_info(&TOKEN_2022_PROGRAM_ID);
    let payer = r.addr("@payer");
    r.svm.airdrop(&payer, 100_000_000_000_000).expect("airdrop");
    let stdout = std::io::stdout();
    let mut out = stdout.lock();
    let hello = json!({
        "ready": true, "elf": so_path, "elf_sha256": sha, "elf_size": elf.len(),
        "program_id": program.to_string(), "litesvm": "0.18.2", "token_program": token_impl,
        "token_program_mode": token.name(), "token_program_info": token_info,
        "token2022_program_info": token2022_info,
    });
    writeln!(out, "{hello}").unwrap();
    out.flush().unwrap();
    let stdin = std::io::stdin();
    for line in stdin.lock().lines() {
        let line = line.expect("stdin");
        if line.trim().is_empty() {
            continue;
        }
        let reply = match serde_json::from_str::<Value>(&line) {
            Ok(req) => match r.handle(&req) {
                Ok(v) => json!({"ok_cmd": true, "r": v}),
                Err(e) => json!({"ok_cmd": false, "error": e}),
            },
            Err(e) => json!({"ok_cmd": false, "error": format!("bad json: {e}")}),
        };
        writeln!(out, "{reply}").unwrap();
        out.flush().unwrap();
    }
}
