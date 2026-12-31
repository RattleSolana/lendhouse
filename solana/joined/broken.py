#!/usr/bin/env python3
"""Breaks what `prove.sh PROGRAM WORK` made, one thing at a time, and checks that judge.sh then refuses it.

    broken.py PROGRAM WORK [CASE...]

WORK is left as it is. Each case has to be refused at the step that should catch it, with the complaint that it should
get, and must leave no program behind.
"""
import glob, os, re, runpy, shutil, subprocess, sys, tempfile

sys.dont_write_bytecode = True
from broken_places import BACKEND, CAREFUL, CLAIM, FINAL, SOURCE

here = os.path.dirname(os.path.abspath(__file__))
program, work = sys.argv[1], os.path.abspath(sys.argv[2])
ANTT = os.path.realpath(f'{here}/../../.toolchain/rattle') + '/build/cargo/release/antt'
HASH, OWN = (runpy.run_path(f"{here}/../../{'solana/stamp' if program == 'stamp' else f'programs/{program}'}/faults/file.py")[name]
             for name in ('HASH', 'CASES'))  # the hash of a call of Solana's that the program makes, and faults of this program alone
MIR = next(path for path in sorted(glob.glob('src/Mir*.antt', root_dir=work)) if HASH in open(f'{work}/{path}').read())


def more(by):
    return lambda match: match[1] + str(int(match[2]) + by)


# Each fault leaves a claim that can still be read: it makes an assumption say nothing, and doesn't leave it out. For then
# a proof would be refused only since it names what isn't there.
# Name, the step that has to refuse it, what it says, the file, what is replaced, and by what.
# First what ../onchain/claim/Whenever.antt says of any program, and that the final statement is about this one
SHARED = [
    ('the program is said to do so if it fails too', CAREFUL, 'whenever', 'careful/src/Whenever.antt',
     r'first calls 0 last$', 'first calls 1 last'),
    ('it is said to change nothing', CAREFUL, 'happened', 'careful/src/Whenever.antt',
     r'≡ \(finish effects .*\.world address$', '≡ first.bytes address'),
    ('Solana is trusted with calls that were never made', CAREFUL, 'sent', 'careful/src/Calls.antt',
     r'^(  pub sent : ).* ≡', r'\1it.words ≡'),
    ('the final statement is about another file', FINAL, 'TypeMismatch: in the check of `Final.is_right`', 'final.core.antt',
     r'("Keeps.Chain.IsRight") "Build.Bytes.value"', r'\1 "Build.Bytes.chunk0"'),
]
CASES = [
    ('one instruction differs', BACKEND, 'Final.each', 'src/Pieces.antt', r'^(words9 = \()(\d+)', more(1)),
    ('one place in the layout differs', BACKEND, 'Final.starts', 'src/Layout.antt',
     r'(routine_item R\.Overflow\); offset = )(\d+)', more(8)),
    ("a byte of the file's header differs", BACKEND, 'Final.file', f'{program}.linked', None, 4),
    ("the file's last byte differs", BACKEND, 'Final.file', f'{program}.linked', None, -1),
    ('another program was compiled', FINAL, 'Final.theorem', MIR, rf'\b{HASH}\b', '331461893'),
    # What ../onchain/claim proves of a program only fits a claim of the usual form.
    ('the claim promises more', *((FINAL, 'Final.theorem') if program == 'stamp' else (CAREFUL, 'is_right')), CLAIM, r'Exits status calls', 'Exits 0 calls'),
    ('the proof uses an axiom', SOURCE, 'the proof uses an axiom', f'careful/src/{"Careful" if program == "stamp" else "Whenever"}.antt',
     'careful trace always = ', 'careful trace always = let it : Prim.Axiom.Lem {0} = Prim.Axiom.lem in '),
] + OWN + ([] if program == 'stamp' else SHARED)


def break_it(folder, path, old, new):
    if old is None:
        with open(f'{folder}/{path}', 'rb') as file:
            data = bytearray(file.read())
        data[new] ^= 1
        with open(f'{folder}/{path}', 'wb') as file:
            file.write(data)
        return
    with open(f'{folder}/{path}') as file:
        text, count = re.subn(old, new, file.read(), flags=re.M)
    assert count, f'{path} has nothing to break'
    with open(f'{folder}/{path}', 'w') as file:
        file.write(text)


def refuse(case):
    name, wanted, says, path, old, new = case
    with tempfile.TemporaryDirectory(dir=os.path.dirname(work)) as folder:
        shutil.copytree(work, folder, dirs_exist_ok=True, symlinks=True,
                        ignore=shutil.ignore_patterns('needed.cache', 'only.cache', 'claim.cache', 'careful.cache', 'stated.cache', 'terms.cache', 'fake'))
        os.symlink(f'{work}/fake', f'{folder}/fake')
        for project in glob.glob('**/antt-project.json', root_dir=folder, recursive=True):
            if not project.startswith('fake/'):
                with open(f'{folder}/{project}') as file:
                    text = file.read().replace(f'{work}/claim', f'{folder}/claim')
                with open(f'{folder}/{project}', 'w') as file:
                    file.write(text)
        if path:
            break_it(folder, path, old, new)
        if path == MIR:
            # The linker is honest about the other program.
            with open(f'{folder}/src/Whole.antt') as file:
                main = re.search(r'^main = (\w+)', file.read(), re.M)[1]
            subprocess.run(['python3', '-I', f'{here}/../trial/link.py', folder, main, f'{folder}/{program}.linked'], check=True,
                           capture_output=True, env={**os.environ, 'ANTT': ANTT, 'ANTT_CACHE_DIR': f'{folder}/link.cache'})
        # The proof itself keeps to the usual limit of steps. A search that goes past it isn't accepted either.
        done = subprocess.run([f'{here}/judge.sh', program, folder], capture_output=True, text=True, errors='replace',
                              env={**os.environ, 'KERNEL': 'new', 'STEPS': '50000000', 'MEMORY': '9GiB'})
        step = done.stdout.split('== ')[-1].splitlines()[0]
        if done.returncode == 0:
            return name, wanted is None and os.path.exists(f'{folder}/{program}.so'), 'accepted', ''
        # judge.sh shows only the last lines of what the checker says.
        logs = [open(path, errors='replace').read() for path in (f'{folder}/claim.cache.log', f'{folder}/careful.cache.log') if os.path.exists(path)]
        lines = [line for line in '\n'.join([done.stderr, *logs]).splitlines() if says and says in line and ': warning: ' not in line and ': note: ' not in line]
        right = bool(wanted and step.startswith(wanted) and lines) and not os.path.exists(f'{folder}/{program}.so')
        return name, right, f'refused at "{step}"', (lines or done.stderr.splitlines()[-1:] or [''])[0][:200]


for name, _, _, path, old, _ in CASES:  # so that a stale one is noticed before the hour that the others take
    if old is not None:
        with open(f'{work}/{path}') as file:
            assert re.search(old, file.read(), flags=re.M), f'{name}: {path} has nothing to break'
chosen = [case for case in [('nothing is broken', None, None, None, None, None)] + CASES if not sys.argv[3:] or case[0] in sys.argv[3:]]
failed = False
# The last steps need 5 GiB each, so one case runs at a time.
for name, right, answer, complaint in map(refuse, chosen):
    failed |= not right
    print(f'{"" if right else "WRONG: "}{name}: {answer}: {complaint}' if complaint else f'{"" if right else "WRONG: "}{name}: {answer}', flush=True)
sys.exit(failed)
