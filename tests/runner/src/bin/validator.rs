//! JSON-lines runner that drives a real local `solana-test-validator` over
//! JSON-RPC, for runtime evidence about the experimental Lendhouse programs
//! ELF beyond LiteSVM. Research tooling only; it proves nothing about safety
//! for real funds.
//!
//! Usage: `validator <rpc-url>`, then one JSON request per stdin line and
//! one JSON reply per stdout line (the protocol of `litesvm`, see
//! `src/main.rs`). Names map to addresses exactly as in `litesvm`
//! (deterministic keypairs, secret = sha256("lendhouse-v24-litesvm:" + name)),
//! so a LiteSVM replay of the same scenario uses the same addresses.
//!
//! What a real validator cannot do is not emulated: there is no `set_account`
//! and no `warp`. Accounts are created by real transactions (`create_account`,
//! `create_mint`, `create_token_account`, `mint_to`), time passes in real
//! slots (`wait_slot`), and every kernel instruction is sent as a signed
//! transaction with preflight skipped, so failing transactions also land
//! (fee charged) and their on-chain status, logs, compute units, fee and slot
//! are read back with `getTransaction` at `confirmed` commitment.
//!
//! The program under test must be loaded by the validator at the address of
//! the name `@program` (`--bpf-program <that address> program.so`); the
//! runner reads its executable back from chain (`program_info`) so the ELF
//! hash that actually ran is recorded.
//!
//! With `COMPUTE_UNITS` set, each transaction asks for that limit instead of the default one. One that is too large
//! gets a lookup table for its addresses.

use std::collections::HashMap;
use std::io::{BufRead, Read, Write};
use std::net::TcpStream;
use std::str::FromStr;
use std::time::{Duration, Instant};

use base64::Engine;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use solana_address::Address;
use solana_hash::Hash;
use solana_instruction::{AccountMeta, Instruction};
use solana_keypair::Keypair;
use solana_message::{v0, AddressLookupTableAccount, Message, VersionedMessage};
use solana_signature::Signature;
use solana_signer::Signer;

const TOKEN_PROGRAM_ID: Address =
    Address::from_str_const("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA");
const TOKEN_2022_PROGRAM_ID: Address =
    Address::from_str_const("TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb");
const SYSTEM_PROGRAM_ID: Address = Address::from_str_const("11111111111111111111111111111111");
const COMPUTE_BUDGET_ID: Address = Address::from_str_const("ComputeBudget111111111111111111111111111111");
const LOOKUP_TABLE_ID: Address = Address::from_str_const("AddressLookupTab1e1111111111111111111111111");
/// The most bytes that a transaction may have.
const PACKET: usize = 1232;
const BPF_LOADER_ID: Address =
    Address::from_str_const("BPFLoader2111111111111111111111111111111111");
const BPF_LOADER_DEPRECATED_ID: Address =
    Address::from_str_const("BPFLoader1111111111111111111111111111111111");
const BPF_LOADER_UPGRADEABLE_ID: Address =
    Address::from_str_const("BPFLoaderUpgradeab1e11111111111111111111111");
const LOADER_V4_ID: Address = Address::from_str_const("LoaderV411111111111111111111111111111111111");
/// `UpgradeableLoaderState::ProgramData` metadata length (tag + slot + authority option).
const PROGRAMDATA_METADATA_LEN: usize = 45;
/// Loader-v4 program account header (slot + authority + status).
const LOADER_V4_HEADER_LEN: usize = 48;
const MINT_LEN: u64 = 82;
const TOKEN_ACCOUNT_LEN: u64 = 165;
const CONFIRM_TIMEOUT: Duration = Duration::from_secs(90);

fn keypair_for(name: &str) -> Keypair {
    let mut h = Sha256::new();
    h.update(b"lendhouse-v24-litesvm:");
    h.update(name.as_bytes());
    let seed: [u8; 32] = h.finalize().into();
    Keypair::new_from_array(seed)
}

fn hex_encode(b: &[u8]) -> String {
    b.iter().map(|x| format!("{x:02x}")).collect()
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

fn b64(b: &[u8]) -> String {
    base64::engine::general_purpose::STANDARD.encode(b)
}

fn unb64(s: &str) -> Result<Vec<u8>, String> {
    base64::engine::general_purpose::STANDARD.decode(s).map_err(|e| e.to_string())
}

/// Solana short-vec (compact-u16) length prefix.
fn short_vec_len(mut n: usize, out: &mut Vec<u8>) {
    loop {
        let mut b = (n & 0x7f) as u8;
        n >>= 7;
        if n == 0 {
            out.push(b);
            return;
        }
        b |= 0x80;
        out.push(b);
    }
}

/// Wire format of a transaction: short-vec signatures, then the message.
fn wire(signatures: &[Signature], message: &[u8]) -> Vec<u8> {
    let mut out = Vec::new();
    short_vec_len(signatures.len(), &mut out);
    for s in signatures {
        out.extend_from_slice(s.as_ref());
    }
    out.extend_from_slice(message);
    out
}

/// Minimal blocking HTTP/1.1 JSON-RPC client (localhost only; no TLS).
struct Rpc {
    host_port: String,
    path: String,
    next_id: u64,
}

impl Rpc {
    fn new(url: &str) -> Result<Self, String> {
        let rest = url.strip_prefix("http://").ok_or("only http:// RPC URLs are supported")?;
        let (hp, path) = match rest.find('/') {
            Some(i) => (&rest[..i], &rest[i..]),
            None => (rest, "/"),
        };
        Ok(Rpc { host_port: hp.to_string(), path: path.to_string(), next_id: 1 })
    }

    fn call(&mut self, method: &str, params: Value) -> Result<Value, String> {
        let id = self.next_id;
        self.next_id += 1;
        let body = json!({"jsonrpc": "2.0", "id": id, "method": method, "params": params}).to_string();
        let mut s = TcpStream::connect(&self.host_port).map_err(|e| format!("connect: {e}"))?;
        s.set_read_timeout(Some(Duration::from_secs(60))).ok();
        let req = format!(
            "POST {} HTTP/1.1\r\nHost: {}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
            self.path, self.host_port, body.len(), body
        );
        s.write_all(req.as_bytes()).map_err(|e| e.to_string())?;
        let mut raw = Vec::new();
        s.read_to_end(&mut raw).map_err(|e| e.to_string())?;
        let split = raw.windows(4).position(|w| w == b"\r\n\r\n").ok_or("bad HTTP response")?;
        let head = String::from_utf8_lossy(&raw[..split]).to_ascii_lowercase();
        let mut payload = raw[split + 4..].to_vec();
        if head.contains("transfer-encoding: chunked") {
            payload = dechunk(&payload)?;
        }
        let v: Value = serde_json::from_slice(&payload).map_err(|e| format!("bad JSON-RPC body: {e}"))?;
        if let Some(err) = v.get("error") {
            return Err(format!("rpc {method}: {err}"));
        }
        Ok(v["result"].clone())
    }
}

fn dechunk(mut b: &[u8]) -> Result<Vec<u8>, String> {
    let mut out = Vec::new();
    loop {
        let eol = b.windows(2).position(|w| w == b"\r\n").ok_or("bad chunk")?;
        let n = usize::from_str_radix(std::str::from_utf8(&b[..eol]).map_err(|e| e.to_string())?.trim(), 16)
            .map_err(|e| e.to_string())?;
        if n == 0 {
            return Ok(out);
        }
        out.extend_from_slice(&b[eol + 2..eol + 2 + n]);
        b = &b[eol + 4 + n..];
    }
}

/// RPC JSON for an `InstructionError` rendered as LiteSVM's `Debug` form
/// (`Custom(24102)`, `InvalidAccountData`, ...), so codes compare verbatim.
fn ix_err_debug(e: &Value) -> String {
    match e {
        Value::String(s) => s.clone(),
        Value::Object(o) if o.len() == 1 => {
            let (k, v) = o.iter().next().unwrap();
            match v {
                Value::Number(n) => format!("{k}({n})"),
                Value::String(s) => format!("{k}({s})"),
                other => format!("{k}({other})"),
            }
        }
        other => other.to_string(),
    }
}

struct Runner {
    rpc: Rpc,
    program: Address,
    keys: HashMap<String, Keypair>,
    addrs: HashMap<String, Address>,
    last_blockhash: Option<String>,
    /// Slot of the last transaction this runner saw land; account reads wait for it.
    last_landed_slot: u64,
}

impl Runner {
    fn addr(&mut self, name: &str) -> Address {
        match name {
            "@program" => return self.program,
            "@token" => return TOKEN_PROGRAM_ID,
            "@token2022" => return TOKEN_2022_PROGRAM_ID,
            "@system" => return SYSTEM_PROGRAM_ID,
            "@nativeMint" => return Address::from_str("So11111111111111111111111111111111111111112")
                .expect("canonical native mint address"),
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

    fn token_program(&mut self, req: &Value) -> Address {
        let n = req["token_program"].as_str().unwrap_or("@token").to_string();
        self.addr(&n)
    }

    fn accounts_raw(&mut self, addrs: &[Address]) -> Result<(u64, Vec<Value>), String> {
        let mut out = Vec::new();
        let mut slot = 0;
        for chunk in addrs.chunks(100) {
            let keys: Vec<String> = chunk.iter().map(|a| a.to_string()).collect();
            // Read at a confirmed bank that includes the last landed transaction.
            let cfg = json!({"encoding": "base64", "commitment": "confirmed",
                             "minContextSlot": self.last_landed_slot});
            let start = Instant::now();
            let r = loop {
                match self.rpc.call("getMultipleAccounts", json!([keys, cfg])) {
                    Ok(r) if r["context"]["slot"].as_u64().unwrap_or(0) >= self.last_landed_slot => break r,
                    Ok(_) | Err(_) if start.elapsed() < CONFIRM_TIMEOUT => {
                        std::thread::sleep(Duration::from_millis(100));
                    }
                    Ok(_) => return Err("account read never reached the landed slot".into()),
                    Err(e) => return Err(e),
                }
            };
            slot = r["context"]["slot"].as_u64().unwrap_or(0);
            for v in r["value"].as_array().ok_or("getMultipleAccounts: no value")? {
                out.push(v.clone());
            }
        }
        Ok((slot, out))
    }

    fn account_json(v: &Value) -> Result<Value, String> {
        if v.is_null() {
            return Ok(Value::Null);
        }
        let data = unb64(v["data"][0].as_str().ok_or("account data")?)?;
        Ok(json!({
            "owner": v["owner"], "lamports": v["lamports"], "executable": v["executable"],
            "data": hex_encode(&data),
        }))
    }

    fn account_bytes(&mut self, a: &Address) -> Result<Option<(Address, bool, Vec<u8>)>, String> {
        let (_, v) = self.accounts_raw(&[*a])?;
        let v = &v[0];
        if v.is_null() {
            return Ok(None);
        }
        let owner = Address::from_str(v["owner"].as_str().ok_or("owner")?).map_err(|e| format!("{e:?}"))?;
        let data = unb64(v["data"][0].as_str().ok_or("data")?)?;
        Ok(Some((owner, v["executable"].as_bool().unwrap_or(false), data)))
    }

    /// The executable bytes behind a program account as stored on chain.
    fn program_info(&mut self, a: &Address) -> Value {
        let res = (|| -> Result<Value, String> {
            let (owner, exec, data) = self.account_bytes(a)?.ok_or(format!("no account {a}"))?;
            if !exec {
                return Err(format!("{a} is not executable"));
            }
            let (pd_addr, elf) = if owner == BPF_LOADER_ID || owner == BPF_LOADER_DEPRECATED_ID {
                (None, data)
            } else if owner == BPF_LOADER_UPGRADEABLE_ID && data.len() >= 36 {
                let pd = Address::try_from(&data[4..36]).map_err(|e| format!("{e:?}"))?;
                let (_, _, pdata) = self.account_bytes(&pd)?.ok_or(format!("no programdata {pd}"))?;
                if pdata.len() < PROGRAMDATA_METADATA_LEN {
                    return Err("short programdata".into());
                }
                (Some(pd), pdata[PROGRAMDATA_METADATA_LEN..].to_vec())
            } else if owner == LOADER_V4_ID && data.len() >= LOADER_V4_HEADER_LEN {
                (None, data[LOADER_V4_HEADER_LEN..].to_vec())
            } else {
                return Ok(json!({"addr": a.to_string(), "loader": owner.to_string(), "native": true}));
            };
            Ok(json!({
                "addr": a.to_string(), "loader": owner.to_string(),
                "programdata": pd_addr.map(|p| p.to_string()),
                "elf_sha256": hex_encode(&Sha256::digest(&elf)), "elf_size": elf.len(),
            }))
        })();
        res.unwrap_or_else(|e| json!({"addr": a.to_string(), "error": e}))
    }

    fn slot(&mut self) -> Result<u64, String> {
        self.rpc.call("getSlot", json!([{"commitment": "confirmed"}]))?.as_u64().ok_or("getSlot".into())
    }

    /// The time that the chain's clock had when a slot ended. A node takes a moment to write it down.
    fn time(&mut self, slot: u64) -> Result<i64, String> {
        let start = Instant::now();
        loop {
            match self.rpc.call("getBlockTime", json!([slot])) {
                Ok(t) if t.is_i64() => return Ok(t.as_i64().unwrap()),
                r if start.elapsed() > CONFIRM_TIMEOUT => return Err(format!("getBlockTime {slot}: {r:?}")),
                _ => std::thread::sleep(Duration::from_millis(50)),
            }
        }
    }

    /// The time that the clock shows to the transactions of a slot: a leader sets it at the end of a block, for the next.
    fn time_in(&mut self, slot: u64) -> Result<i64, String> {
        let options = json!({"transactionDetails": "none", "rewards": false, "commitment": "confirmed"});
        let block = self.call_until_there("getBlock", json!([slot, options]))?;
        self.time(block["parentSlot"].as_u64().ok_or("getBlock: no parentSlot")?)
    }

    /// Asks again while the answer is null, or that the block isn't there yet (-32004 and -32014): the node confirms a
    /// transaction before it can show it.
    fn call_until_there(&mut self, method: &str, params: Value) -> Result<Value, String> {
        let start = Instant::now();
        loop {
            let answer = self.rpc.call(method, params.clone());
            let early = match &answer {
                Ok(answer) => answer.is_null(),
                Err(e) => e.contains("\"code\":-32004") || e.contains("\"code\":-32014"),
            };
            if !early || start.elapsed() > CONFIRM_TIMEOUT {
                return answer;
            }
            std::thread::sleep(Duration::from_millis(100));
        }
    }

    /// A blockhash different from the previous transaction's, so that two
    /// byte-identical instructions never collide as duplicate signatures.
    fn fresh_blockhash(&mut self) -> Result<String, String> {
        let start = Instant::now();
        loop {
            let r = self.rpc.call("getLatestBlockhash", json!([{"commitment": "confirmed"}]))?;
            let bh = r["value"]["blockhash"].as_str().ok_or("blockhash")?.to_string();
            if self.last_blockhash.as_deref() != Some(bh.as_str()) {
                self.last_blockhash = Some(bh.clone());
                return Ok(bh);
            }
            if start.elapsed() > CONFIRM_TIMEOUT {
                return Err("blockhash did not advance".into());
            }
            std::thread::sleep(Duration::from_millis(100));
        }
    }

    fn parse_ix(&mut self, v: &Value) -> Result<Instruction, String> {
        let program = self.addr(v["program"].as_str().ok_or("missing program")?);
        let data = hex_decode(v["data"].as_str().ok_or("missing data")?)?;
        let mut metas = Vec::new();
        for m in v["accounts"].as_array().ok_or("missing accounts")? {
            let name = m[0].as_str().ok_or("account name")?;
            let signer = m[1].as_bool().ok_or("signer flag")?;
            let writable = m[2].as_bool().ok_or("writable flag")?;
            let a = self.addr(name);
            metas.push(if writable { AccountMeta::new(a, signer) } else { AccountMeta::new_readonly(a, signer) });
        }
        Ok(Instruction { program_id: program, accounts: metas, data })
    }

    /// A new table with the accounts of these instructions that don't sign, for a transaction that is too large
    /// with all of their addresses in it.
    fn lookup_table(&mut self, ixs: &[Instruction]) -> Result<AddressLookupTableAccount, String> {
        let payer = self.addr("@payer");
        let signs = |a: &Address| ixs.iter().flat_map(|i| &i.accounts).any(|m| m.is_signer && m.pubkey == *a);
        let mut addresses: Vec<Address> = Vec::new();
        for meta in ixs.iter().flat_map(|i| &i.accounts) {
            if meta.pubkey != payer && !signs(&meta.pubkey) && !addresses.contains(&meta.pubkey) {
                addresses.push(meta.pubkey);
            }
        }
        let slot = self.rpc.call("getSlot", json!([{"commitment": "finalized"}]))?.as_u64().ok_or("getSlot")?;
        let (key, bump) = Address::find_program_address(&[payer.as_ref(), &slot.to_le_bytes()], &LOOKUP_TABLE_ID);
        let metas = vec![
            AccountMeta::new(key, false),
            AccountMeta::new_readonly(payer, true),
            AccountMeta::new(payer, true),
            AccountMeta::new_readonly(SYSTEM_PROGRAM_ID, false),
        ];
        // `CreateLookupTable`, and then `ExtendLookupTable` with as many as fit into a transaction each time
        let mut steps = vec![[&0u32.to_le_bytes()[..], &slot.to_le_bytes(), &[bump]].concat()];
        for some in addresses.chunks(20) {
            let mut data = [&2u32.to_le_bytes()[..], &(some.len() as u64).to_le_bytes()].concat();
            some.iter().for_each(|a| data.extend_from_slice(a.as_ref()));
            steps.push(data);
        }
        for data in steps {
            let step = Instruction { program_id: LOOKUP_TABLE_ID, accounts: metas.clone(), data };
            let done = self.send_ixs(&[step])?;
            if done["ok"] != json!(true) {
                return Err(format!("no lookup table: {done}"));
            }
        }
        // It can be used from the next slot on.
        while self.rpc.call("getSlot", json!([{"commitment": "confirmed"}]))?.as_u64().ok_or("getSlot")? <= self.last_landed_slot {
            std::thread::sleep(Duration::from_millis(100));
        }
        Ok(AddressLookupTableAccount { key, addresses })
    }

    /// Sign (every required signer by its named keypair, fee payer `@payer`),
    /// send with preflight skipped, wait for `confirmed`, and read the landed
    /// transaction back.
    fn send_ixs(&mut self, ixs: &[Instruction]) -> Result<Value, String> {
        let payer = self.addr("@payer");
        let mut ixs = ixs.to_vec();
        if let Ok(units) = std::env::var("COMPUTE_UNITS") {
            // `SetComputeUnitLimit`. It comes last, so that an error has the number that it would have without.
            let units: u32 = units.parse().map_err(|_| "COMPUTE_UNITS is a number")?;
            let data = [&[2][..], &units.to_le_bytes()].concat();
            ixs.push(Instruction { program_id: COMPUTE_BUDGET_ID, accounts: vec![], data });
        }
        let mut msg = VersionedMessage::Legacy(Message::new(&ixs, Some(&payer)));
        let signed = 1 + 64 * msg.header().num_required_signatures as usize;
        if signed + msg.serialize().len() > PACKET {
            let table = self.lookup_table(&ixs)?;
            msg = VersionedMessage::V0(
                v0::Message::try_compile(&payer, &ixs, &[table], Hash::default()).map_err(|e| e.to_string())?,
            );
        }
        let bh = self.fresh_blockhash()?;
        msg.set_recent_blockhash(Hash::from_str(&bh).map_err(|e| format!("{e:?}"))?);
        let bytes = msg.serialize();
        let mut signatures = Vec::new();
        for k in &msg.static_account_keys()[..msg.header().num_required_signatures as usize] {
            let kp = self
                .keys
                .values()
                .find(|kp| kp.pubkey() == *k)
                .ok_or(format!("no keypair for required signer {k}"))?;
            signatures.push(kp.sign_message(&bytes));
        }
        let sig = signatures[0].to_string();
        let encoded = b64(&wire(&signatures, &bytes));
        let send_cfg = json!({"encoding": "base64", "skipPreflight": true, "maxRetries": 0});
        self.rpc.call("sendTransaction", json!([encoded, send_cfg]))?;
        let start = Instant::now();
        let mut last_resend = Instant::now();
        loop {
            let st = self.rpc.call("getSignatureStatuses", json!([[sig]]))?;
            let s = &st["value"][0];
            if !s.is_null() {
                let c = s["confirmationStatus"].as_str().unwrap_or("");
                if c == "confirmed" || c == "finalized" {
                    break;
                }
            }
            if start.elapsed() > CONFIRM_TIMEOUT {
                return Err(format!("transaction {sig} not confirmed"));
            }
            if last_resend.elapsed() > Duration::from_secs(2) {
                // Same bytes, same signature: a resend can only land once.
                let _ = self.rpc.call("sendTransaction", json!([encoded, send_cfg]));
                last_resend = Instant::now();
            }
            std::thread::sleep(Duration::from_millis(100));
        }
        let t = self.call_until_there(
            "getTransaction",
            json!([sig, {"encoding": "json", "commitment": "confirmed", "maxSupportedTransactionVersion": 0}]),
        )?;
        let landed = t["slot"].as_u64().ok_or("getTransaction: no slot")?;
        self.last_landed_slot = self.last_landed_slot.max(landed);
        let meta = &t["meta"];
        let logs = meta["logMessages"].clone();
        let cu = meta["computeUnitsConsumed"].clone();
        let time = self.time_in(landed)?;
        let mut out = json!({
            "signature": sig, "slot": t["slot"], "time": time, "fee": meta["fee"], "cu": cu, "logs": logs,
            "payer_pre": meta["preBalances"][0], "payer_post": meta["postBalances"][0],
        });
        let err = &meta["err"];
        if err.is_null() {
            out["ok"] = json!(true);
        } else {
            out["ok"] = json!(false);
            out["err"] = json!(err.to_string());
            if let Some(ie) = err.get("InstructionError") {
                let e = &ie[1];
                out["ix_index"] = ie[0].clone();
                out["ix_err"] = json!(ix_err_debug(e));
                out["custom"] = e.get("Custom").cloned().unwrap_or(Value::Null);
            }
        }
        Ok(out)
    }

    fn rent(&mut self, space: u64) -> Result<u64, String> {
        self.rpc
            .call("getMinimumBalanceForRentExemption", json!([space, {"commitment": "confirmed"}]))?
            .as_u64()
            .ok_or("rent".into())
    }

    fn create_account_ix(&mut self, name: &str, owner: Address, space: u64, lamports: u64) -> Instruction {
        let payer = self.addr("@payer");
        let new = self.addr(name);
        let mut data = vec![0u8, 0, 0, 0];
        data.extend_from_slice(&lamports.to_le_bytes());
        data.extend_from_slice(&space.to_le_bytes());
        data.extend_from_slice(owner.as_ref());
        Instruction {
            program_id: SYSTEM_PROGRAM_ID,
            accounts: vec![AccountMeta::new(payer, true), AccountMeta::new(new, true)],
            data,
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
                let sig = self.rpc.call(
                    "requestAirdrop",
                    json!([a.to_string(), u("lamports")?, {"commitment": "confirmed"}]),
                )?;
                let start = Instant::now();
                loop {
                    let st = self.rpc.call("getSignatureStatuses", json!([[sig]]))?;
                    let c = st["value"][0]["confirmationStatus"].as_str().unwrap_or("");
                    if c == "confirmed" || c == "finalized" {
                        return Ok(json!({"signature": sig}));
                    }
                    if start.elapsed() > CONFIRM_TIMEOUT {
                        return Err("airdrop not confirmed".into());
                    }
                    std::thread::sleep(Duration::from_millis(100));
                }
            }
            "get" => {
                let names: Vec<String> = req["names"]
                    .as_array()
                    .ok_or("missing names")?
                    .iter()
                    .map(|n| n.as_str().map(str::to_string).ok_or("name not string".to_string()))
                    .collect::<Result<_, _>>()?;
                let addrs: Vec<Address> = names.iter().map(|n| self.addr(n)).collect();
                let (_, vals) = self.accounts_raw(&addrs)?;
                let mut out = serde_json::Map::new();
                for (n, v) in names.iter().zip(vals.iter()) {
                    out.insert(n.clone(), Self::account_json(v)?);
                }
                Ok(Value::Object(out))
            }
            "slot" => {
                let slot = self.slot()?;
                Ok(json!({"slot": slot, "time": self.time(slot)?}))
            }
            "wait_time" => {
                let target = req["time"].as_i64().ok_or("missing i64 time")?;
                let start = Instant::now();
                loop {
                    let slot = self.slot()?;
                    let now = self.time(slot)?;
                    if now >= target {
                        return Ok(json!({"slot": slot, "time": now}));
                    }
                    if start.elapsed() > Duration::from_secs(600) {
                        return Err("wait_time timeout".into());
                    }
                    std::thread::sleep(Duration::from_millis(100));
                }
            }
            "wait_slot" => {
                let target = u("slot")?;
                let start = Instant::now();
                loop {
                    let now = self.slot()?;
                    if now >= target {
                        return Ok(json!({"slot": now}));
                    }
                    if start.elapsed() > Duration::from_secs(600) {
                        return Err("wait_slot timeout".into());
                    }
                    std::thread::sleep(Duration::from_millis(100));
                }
            }
            "program_info" => {
                let a = self.addr(&s("name")?);
                Ok(self.program_info(&a))
            }
            "version" => self.rpc.call("getVersion", json!([])),
            "rpc" => {
                // Read-only passthrough for evidence (e.g. getGenesisHash, getEpochInfo).
                let m = s("method")?;
                if !m.starts_with("get") {
                    return Err("only get* methods are passed through".into());
                }
                self.rpc.call(&m, req["params"].clone())
            }
            "create_account" => {
                let owner = self.addr(&s("owner")?);
                let space = u("space")?;
                let lamports = match req["lamports"].as_u64() {
                    Some(l) => l,
                    None => self.rent(space)?,
                };
                let ix = self.create_account_ix(&s("name")?, owner, space, lamports);
                self.send_ixs(&[ix])
            }
            "create_mint" => {
                let tp = self.token_program(req);
                let auth = self.addr("@mintauth");
                let mint = self.addr(&s("name")?);
                let lamports = self.rent(MINT_LEN)?;
                let a = self.create_account_ix(&s("name")?, tp, MINT_LEN, lamports);
                let mut data = vec![20u8, req["decimals"].as_u64().unwrap_or(6) as u8];
                data.extend_from_slice(auth.as_ref());
                data.push(0); // no freeze authority
                data.extend_from_slice(&[0u8; 32]);
                let b = Instruction { program_id: tp, accounts: vec![AccountMeta::new(mint, false)], data };
                self.send_ixs(&[a, b])
            }
            "create_token_account" => {
                let tp = self.token_program(req);
                let acct = self.addr(&s("name")?);
                let mint = self.addr(&s("mint")?);
                let owner = self.addr(&s("owner")?);
                let lamports = self.rent(TOKEN_ACCOUNT_LEN)?;
                let a = self.create_account_ix(&s("name")?, tp, TOKEN_ACCOUNT_LEN, lamports);
                let mut data = vec![18u8];
                data.extend_from_slice(owner.as_ref());
                let b = Instruction {
                    program_id: tp,
                    accounts: vec![AccountMeta::new(acct, false), AccountMeta::new_readonly(mint, false)],
                    data,
                };
                let mut ixs = vec![a, b];
                // Optional initial balance, minted in the same transaction.
                let amount = req["amount"].as_u64().unwrap_or(0);
                if amount > 0 {
                    let auth = self.addr("@mintauth");
                    let mut data = vec![7u8];
                    data.extend_from_slice(&amount.to_le_bytes());
                    ixs.push(Instruction {
                        program_id: tp,
                        accounts: vec![AccountMeta::new(mint, false), AccountMeta::new(acct, false),
                                       AccountMeta::new_readonly(auth, true)],
                        data,
                    });
                }
                self.send_ixs(&ixs)
            }
            "mint_to" => {
                let tp = self.token_program(req);
                let mint = self.addr(&s("mint")?);
                let dest = self.addr(&s("dest")?);
                let auth = self.addr("@mintauth");
                let mut data = vec![7u8];
                data.extend_from_slice(&u("amount")?.to_le_bytes());
                let ix = Instruction {
                    program_id: tp,
                    accounts: vec![AccountMeta::new(mint, false), AccountMeta::new(dest, false),
                                   AccountMeta::new_readonly(auth, true)],
                    data,
                };
                self.send_ixs(&[ix])
            }
            "send" => {
                // Either one instruction ({program, accounts, data}) or `ixs`, a list of them,
                // all in one transaction.
                let ixs = match req.get("ixs") {
                    Some(list) => list
                        .as_array()
                        .ok_or("ixs not a list")?
                        .iter()
                        .map(|v| self.parse_ix(v))
                        .collect::<Result<Vec<_>, _>>()?,
                    None => vec![self.parse_ix(req)?],
                };
                self.send_ixs(&ixs)
            }
            "set_account" | "warp" | "deploy" | "clone_program" => {
                Err(format!("{cmd} is not available on a real validator"))
            }
            _ => Err(format!("unknown cmd {cmd}")),
        }
    }
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let url = match args.as_slice() {
        [u] => u.clone(),
        _ => panic!("usage: validator <http://127.0.0.1:PORT>"),
    };
    let rpc = Rpc::new(&url).unwrap_or_else(|e| panic!("{e}"));
    let program = keypair_for("@program").pubkey();
    let mut r = Runner { rpc, program, keys: HashMap::new(), addrs: HashMap::new(), last_blockhash: None, last_landed_slot: 0 };
    let payer = r.addr("@payer");
    let version = r.rpc.call("getVersion", json!([])).unwrap_or_else(|e| panic!("getVersion: {e}"));
    let genesis = r.rpc.call("getGenesisHash", json!([])).unwrap_or(Value::Null);
    // Just after a restart a validator may drop it.
    let airdrop = json!({"cmd": "airdrop", "name": "@payer", "lamports": 500_000_000_000_000u64});
    (0..4).map(|_| r.handle(&airdrop)).find(|x| x.is_ok()).expect("payer airdrop: not confirmed in 4 attempts");
    let hello = json!({
        "ready": true, "rpc": url, "validator_version": version, "genesis_hash": genesis,
        "program_id": program.to_string(), "payer": payer.to_string(),
        "program_info": r.program_info(&program),
        "token_program_info": r.program_info(&TOKEN_PROGRAM_ID),
        "token2022_program_info": r.program_info(&TOKEN_2022_PROGRAM_ID),
    });
    let stdout = std::io::stdout();
    let mut out = stdout.lock();
    writeln!(out, "{hello}").unwrap();
    out.flush().unwrap();
    for line in std::io::stdin().lock().lines() {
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
