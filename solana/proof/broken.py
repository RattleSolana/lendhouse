"""Breaks copies of the compiler, one fault at a time, and asks for the proof again: broken.py WORK

A copy that is accepted is a gap in the proof. The first copy has no fault, and has to pass. ANTT names the
checker, and ANTT_CACHE_DIR a cache that has the unbroken proof.
"""
import os, pathlib, shutil, subprocess, sys
from concurrent.futures import ThreadPoolExecutor

here = pathlib.Path(__file__).resolve().parent
solana, repo = here.parent, here.parent.parent
work = pathlib.Path(sys.argv[1]).resolve() / 'broken'
P, C, K = 'backend/src/Platform.antt', 'proof/own/Whole/Careful.antt', 'backend/src/Calls.antt'
E, A, O = 'proof/edits/Control/', 'proof/own/Control/Arguments/Calling.antt', 'proof/own/Control/Entering/Opening.antt'
platform = [f'Platform/{name}.antt' for name in ['Reading', 'Writing', 'Asking']]

# A name, the modules that have to notice, and the changes. A fault in `Calls` is put into the proof's text too,
# so that not only the words differ.
faults = [
    ('nothing', platform + ['Functions.antt'], [(P, "-- `r7` has the hash that", "-- `r7` holds the hash that")]),
    ('a read from the wrong place', platform, [(P, "concat [ move 6 3, move 1 2, move 2 4,", "concat [ move 6 3, move 1 4, move 2 2,")]),
    ('a write that gives another result', platform, [(P, "writes = concat [ move 6 3,", "writes = concat [ move 6 2,")]),
    ('a call whose failure is ignored', platform,
     [(P, "(system_call hash ++ either I.ne 0 (num 0) abort_routine (concat [ move 0 6, leave ]))", "(system_call hash ++ concat [ move 0 6, leave ])")]),
    ('arguments one word further on', platform, [(P, "(8 * first)", "(8 * suc first)")]),
    ('another register for the hash', platform, [(P, "either I.ne 7 (reg 8)", "either I.ne 6 (reg 8)")]),
    ('a request for four words', platform, [(C, "leb 40 size &&", "leb 32 size &&")]),
    ("an account's description outside of what is sent", platform, [(C, "(leb (index + info_size) size", "(leb index size")]),
    ('requests to any address', platform,
     [(C, "is_outside (_ ∷ _ ∷ address ∷ _) = leb outside address", "is_outside (_ ∷ _ ∷ address ∷ _) = true")]),
    ('a frame that is given back too far', ['Functions.antt'],
     [(K, "alu I.add frame plan.size\n      ++ elim", "alu I.add frame (plan.size + 8)\n      ++ elim"),
      (E + 'Calls.antt', "I.alu I.add I.frame this.plan.size", "I.alu I.add I.frame (this.plan.size + 8)"),
      (E + 'Calls.antt', "wrap (s.register 9 + this.plan.size)", "wrap (s.register 9 + (this.plan.size + 8))"),
      (E + 'Calls.antt', "step_alu I.add 9 this.plan.size", "step_alu I.add 9 (this.plan.size + 8)")]),
    ('no room kept for the frame', ['Functions.antt'],
     [(K, "load_number 0 (least_pointer + plan.size)", "load_number 0 least_pointer"),
      (E + 'Entering.antt', "least = least_pointer + size", "least = least_pointer")]),
    ('an argument from the register before', ['Functions.antt'],
     [(K, "I.store Bits64 (under frame (spare_depth index)) (suc index)", "I.store Bits64 (under frame (spare_depth index)) index"),
      (O, "saves (spare_depth index) (suc index)", "saves (spare_depth index) index")]),
    ('a result in the wrong place', ['Functions.antt'],
     [(K, "put 7 (address_at result.depth)", "put 7 (address_at (result.depth + 8))"),
      (A, "address_at result.depth", "address_at (result.depth + 8)"),
      (A, "let place = frame_pointer this - result.depth", "let place = frame_pointer this - (result.depth + 8)")]),
    ('a check of the stack the wrong way round', ['Functions.antt'],
     [(K, "jump_if I.ge frame", "jump_if I.lt frame"), (E + 'Entering.antt', "I.jump_if I.ge", "I.jump_if I.lt"),
      (E + 'Entering.antt', "step_if I.ge", "step_if I.lt")]),
]

def refused_by(number, modules, changes):
    """The modules that the checker refuses in a copy with these changes."""
    copy = work / str(number) / 'copy'
    copy.mkdir(parents=True)
    shutil.copytree(solana, copy / 'solana', ignore=shutil.ignore_patterns('build', 'target'))
    (copy / '.toolchain').symlink_to((repo / '.toolchain').resolve())
    for path, old, new in changes:
        text = (copy / 'solana' / path).read_text()
        assert old in text, (path, old)
        (copy / 'solana' / path).write_text(text.replace(old, new))
    subprocess.run([sys.executable, copy / 'solana/proof/tree.py'], check=True)
    def is_refused(module):
        done = subprocess.run([os.environ['ANTT'], 'check', '-j', '1', f'src/{module}'], cwd=copy / 'solana/proof/build',
                              capture_output=True, text=True)
        assert done.returncode in (0, 1), done.stdout[-2000:] + done.stderr[-2000:]
        return done.returncode == 1
    return [module for module in modules if is_refused(module)]

with ThreadPoolExecutor(os.cpu_count()) as pool:
    results = list(pool.map(lambda it: refused_by(it[0], *it[1][1:]), enumerate(faults)))
wrong = 0
for (name, _, _), refused in zip(faults, results):
    good = bool(refused) == (name != 'nothing')
    wrong += not good
    print(f"{'ok   ' if good else 'WRONG'} {name}: {'refused by ' + ', '.join(refused) if refused else 'accepted'}")
if wrong:
    sys.exit(f'{wrong} wrong')
print(f'{len(faults) - 1} faults, each refused')
