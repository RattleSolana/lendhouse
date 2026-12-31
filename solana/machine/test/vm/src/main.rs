// vm PROGRAM INPUT...: runs a program on Solana's VM, and prints each wrong result, and the highest cost.
// An input is a file whose name ends in the error that the kernel gives, or 0. The program
// leaves it in the place of the input's size.
// With JIT, the VM compiles the program. LOG and TRACE get the last run's steps, and how often each ran.
use solana_sbpf::{aligned_memory::AlignedMemory, declare_builtin_function, ebpf, elf::Executable, error::EbpfError,
  memory_region::{AccessType, MemoryMapping, MemoryRegion}, program::{BuiltinProgram, BuiltinFunctionDefinition}, verifier::RequisiteVerifier,
  vm::{CallFrame, Config, ContextObject, EbpfVm, ExecutionMode}};
use std::{ptr::NonNull, sync::Arc};
struct Ctx { left: u64, map: MemoryMapping, calls: [u64; 4], spent: u64 }
impl ContextObject for Ctx {
  fn consume(&mut self, n: u64) { self.left = self.left.saturating_sub(n) }
  fn get_remaining(&self) -> u64 { self.left }
  fn active_mapping_ptr(&mut self) -> NonNull<MemoryMapping> { NonNull::from(&mut self.map) }
}
type E = Box<dyn std::error::Error>;
impl Ctx {
  fn at(&self, k: AccessType, a: u64, n: u64) -> Result<*mut u8, E> { let r: Result<_, EbpfError> = self.map.map(k, a, n).into(); Ok(r?.ptr() as *mut u8) }
  fn cost(&mut self, n: u64) -> Result<(), E> { let c = 10.max(n / 250); self.spent += c; if self.left < c { return Err("budget".into()) } self.left -= c; Ok(()) }
}
declare_builtin_function!(Abort, fn rust(_c: &mut Ctx, _a: u64, _b: u64, _d: u64, _e: u64, _f: u64,) -> Result<u64, E> { Err("abort".into()) });
declare_builtin_function!(Move, fn rust(c: &mut Ctx, to: u64, from: u64, n: u64, _e: u64, _f: u64,) -> Result<u64, E> {
  c.cost(n)?; c.calls[0] += 1; if n > 0 { let (d, s) = (c.at(AccessType::Store, to, n)?, c.at(AccessType::Load, from, n)?); unsafe { std::ptr::copy(s, d, n as usize) } } Ok(0) });
declare_builtin_function!(Fill, fn rust(c: &mut Ctx, to: u64, b: u64, n: u64, _e: u64, _f: u64,) -> Result<u64, E> {
  c.cost(n)?; c.calls[1] += 1; if n > 0 { let d = c.at(AccessType::Store, to, n)?; unsafe { std::ptr::write_bytes(d, b as u8, n as usize) } } Ok(0) });
fn main() {
  let a: Vec<String> = std::env::args().collect();
  let trace = std::env::var("TRACE").ok();
  let config = Config { enable_register_tracing: trace.is_some() || std::env::var("LOG").is_ok(), enabled_sbpf_versions: solana_sbpf::program::SBPFVersion::V3..=solana_sbpf::program::SBPFVersion::V3, ..Config::default() };
  let mut l = BuiltinProgram::new_loader(config);
  l.register_function("abort", (Abort::vm, Abort::codegen)).unwrap();
  l.register_function("sol_memmove_", (Move::vm, Move::codegen)).unwrap();
  l.register_function("sol_memset_", (Fill::vm, Fill::codegen)).unwrap();
  let l = Arc::new(l);
  let exe = Executable::<Ctx>::from_elf(&std::fs::read(&a[1]).unwrap(), l.clone()).expect("load");
  exe.verify::<RequisiteVerifier>().expect("verify");
  let jit = std::env::var("JIT").is_ok();
  if jit { exe.jit_compile().unwrap(); }
  let v = exe.get_sbpf_version();
  let (mut good, mut bad, mut most) = (0, 0, 0);
  for f in &a[2..] {
    let r = std::fs::read(f).unwrap();
    let mut whole = (r.len() as u64).to_le_bytes().to_vec(); whole.extend(&r);
    let mut mem = AlignedMemory::<{ ebpf::HOST_ALIGN }>::from_slice(&whole);
    let mut stack = AlignedMemory::<{ ebpf::HOST_ALIGN }>::zero_filled(exe.get_config().stack_size());
    let mut heap = AlignedMemory::<{ ebpf::HOST_ALIGN }>::zero_filled(32768);
    let n = stack.len();
    let regions = vec![exe.get_ro_region(), MemoryRegion::new(&raw mut *stack.as_slice_mut(), ebpf::MM_STACK_START), MemoryRegion::new(&raw mut *heap.as_slice_mut(), ebpf::MM_HEAP_START), MemoryRegion::new(&raw mut *mem.as_slice_mut(), ebpf::MM_INPUT_START)];
    let map = unsafe { MemoryMapping::new(regions, exe.get_config(), v).unwrap() };
    let mut c = Ctx { left: 100_000_000, map, calls: [0; 4], spent: 0 };
    let mut vm = EbpfVm::new(l.clone(), v, &mut c, n); vm.registers[1] = ebpf::MM_INPUT_START;
    let mut frames = vec![CallFrame::default(); exe.get_config().max_call_depth];
    let mut mode = if jit { ExecutionMode::Jit } else { ExecutionMode::Interpreted };
    let (cu, res) = vm.execute_program(&exe, &mut mode, &mut frames);
    if let Ok(t) = std::env::var("LOG") { use std::io::Write; let mut w = std::io::BufWriter::new(std::fs::File::create(t).unwrap()); for r in vm.register_trace.iter() { writeln!(w, "{} {:x?}", r[11], &r[..10]).unwrap(); } }
    if let Some(t) = &trace { let mut h = std::collections::BTreeMap::new(); for r in vm.register_trace.iter() { *h.entry(r[11]).or_insert(0u64) += 1; }
      std::fs::write(t, h.iter().map(|(p, n)| format!("{p} {n}\n")).collect::<String>()).unwrap(); }
    let used = stack.as_slice().iter().rposition(|b| *b != 0).unwrap_or(0);
    let after = &mem.as_slice()[8..];
    let word = |at: usize| u64::from_le_bytes(r[at..at + 8].try_into().unwrap()) as usize;
    let same = (0..r[1] as usize).all(|i| { let p = 199 + 106 * i; let (x, m, y, k) = (word(p + 74), word(p + 82), word(p + 90), word(p + 98)); m == k && after[x..x + m] == r[y..y + k] });
    most = most.max(cu);
    let want: u64 = f.rsplit('-').next().unwrap().parse().unwrap_or(0);
    let error = u64::from_le_bytes(mem.as_slice()[..8].try_into().unwrap());
    let ok = matches!(res, solana_sbpf::error::ProgramResult::Ok(0)) && error == want && (same || want != 0); if ok { good += 1 } else { bad += 1 }
    if a.len() < 12 || !ok { println!("{f}: {res:?} written right: {same}, cost {cu} (moves {}, fills {}, their cost {}), stack {used}", c.calls[0], c.calls[1], c.spent); }
  }
  println!("{good} right, {bad} wrong, highest cost {most}");
}
