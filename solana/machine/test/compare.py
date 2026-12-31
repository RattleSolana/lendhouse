"""Compares ../src/Machine.antt with Solana's VM: compare.py VM WORK [PROGRAMS] [SEED]

VM is the program of vm, which logs the registers before each instruction. This makes random
programs, and asks the model for the state after each step. ANTT names the checker.

The memory that the model is given is kept here. A load that the VM logs shows whether it is right.
"""
import collections, json, os, random, struct, subprocess, sys
vm, work = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
programs, seed = int(sys.argv[3]) if len(sys.argv) > 3 else 60, int(sys.argv[4]) if len(sys.argv) > 4 else 1
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
rng = random.Random(seed)
CODE, STACK, U = 1 << 32, 2 << 32, (1 << 64) - 1
MOVE, FILL, ABORT = 1128493560, 930151202, 3069975057
NAMES = {}
ALU = [0x07, 0x17, 0x27, 0x37, 0x47, 0x57, 0x67, 0x77, 0x97, 0xA7, 0xB7, 0xC7]
JUMPS = [0x15, 0x25, 0x35, 0x55, 0x75, 0xA5, 0xC5]
WIDTH = {0x61: 4, 0x69: 2, 0x71: 1, 0x79: 8, 0x62: 4, 0x6A: 2, 0x72: 1, 0x7A: 8, 0x63: 4, 0x6B: 2, 0x73: 1, 0x7B: 8}
LOADS, STORES = [0x61, 0x69, 0x71, 0x79], [0x62, 0x6A, 0x72, 0x7A, 0x63, 0x6B, 0x73, 0x7B]

def slot(op, to=0, by=0, offset=0, number=0):
    return op | to << 8 | by << 12 | (offset & 0xFFFF) << 16 | (number & 0xFFFFFFFF) << 32

def word():
    return rng.choice([rng.getrandbits(64), rng.getrandbits(8), rng.getrandbits(32), U - rng.getrandbits(8),
        (1 << rng.randrange(64)) + rng.choice([-1, 0, 1]), 0]) & U

def long(r, n):
    return [slot(0x18, r, 0, 0, n), slot(0, number=n >> 32)]

def program():
    """`main`, and a function that it calls. `r9` stays a place in the stack."""
    helper = 200
    def body(count):
        out = []
        while len(out) < count:
            kind, to, by = rng.random(), rng.randrange(9), rng.randrange(9)
            n = word()
            if kind < .45:
                op = rng.choice(ALU)
                if rng.random() < .5:
                    if op in (0x37, 0x97) and rng.random() < .8: out += [slot(0x47, by, 0, 0, 1)]
                    out += [slot(op | 8, to, by)]
                else:
                    if op in (0x37, 0x97): n |= 1
                    if op in (0x67, 0x77, 0xC7): n %= 64
                    out += [slot(op, to, 0, 0, n)]
            elif kind < .5: out += [slot(0xBC, to, by)]
            elif kind < .62: out += long(to, n)
            elif kind < .8:
                op, at = rng.choice(LOADS + STORES), rng.choice([rng.randrange(-40, 40), rng.randrange(-900, 900)])
                out += [slot(op, to, 9, at)] if op in LOADS else [slot(op, 9, by if op & 1 else 0, at, 0 if op & 1 else n)]
            elif kind < .93:
                skipped = [slot(0x07, rng.randrange(9), 0, 0, k + 1) for k in range(rng.randrange(4))]
                op = rng.choice(JUMPS + [0x05])
                other = rng.random() < .5 and op != 0x05
                out += [slot(op | (8 if other else 0), 0 if op == 0x05 else to, by if other else 0, len(skipped),
                    0 if other or op == 0x05 else n)] + skipped
            elif kind < .97:
                a, b = rng.randrange(-300, 300), rng.randrange(-300, 300)
                out += [slot(0xBF, 1, 9), slot(0x07, 1, 0, 0, a), slot(0xB7, 2, 0, 0, n), slot(0xB7, 3, 0, 0, rng.randrange(60))]
                if rng.random() < .6: out += [slot(0xBF, 2, 9), slot(0x07, 2, 0, 0, b), slot(0x85, 0, 0, 0, MOVE)]
                else: out += [slot(0x85, 0, 0, 0, FILL)]
        return out
    first, second = body(30), body(12)
    if rng.random() < .1: second += [slot(0x85, 0, 0, 0, ABORT)]
    # A backward jump, twice
    loop = [slot(0xB7, 8, 0, 0, 2), slot(0x17, 8, 0, 0, 1), slot(0x07, 4, 0, 0, 7), slot(0x55, 8, 0, -3, 0)]
    start = [w for r in range(9) for w in long(r, word())] + long(9, STACK + 2000)
    last = [slot(0x07, 9, 0, 0, 8)] + second + [slot(0x95)]
    call = long(7, 0) + [slot(0x8D, 7)]
    code = start + loop + first + call + body(5) + [slot(0x95)]
    at = len(start + loop + first)
    code[at:at + 2] = long(7, CODE + 8 * len(code) + rng.randrange(8))
    return code + last

def elf(code):
    text = b''.join(struct.pack('<Q', w) for w in code)
    data = bytes(8)
    return (b'\x7fELF\x02\x01\x01' + bytes(9) + struct.pack('<HHIQQQIHHHHHH', 3, 247, 1, CODE, 64, 0, 3, 64, 56, 2, 64, 0, 0)
        + struct.pack('<IIQQQQQQ', 1, 4, 176, 0, 0, 8, 8, 8)
        + struct.pack('<IIQQQQQQ', 1, 1, 184, CODE, CODE, len(text), len(text), 8) + data + text)

def signed(n, bits): return n - (1 << bits) if n >> (bits - 1) else n

os.makedirs(work + '/src', exist_ok=True)
open(work + '/input-0', 'wb').write(bytes(64))
steps, seen = [], collections.Counter()
for _ in range(programs):
    code = program()
    open(work + '/program', 'wb').write(elf(code))
    answer = subprocess.run([vm, work + '/program', work + '/input-0'], env={**os.environ, 'LOG': work + '/log'},
        capture_output=True, text=True)
    if answer.returncode: sys.exit(answer.stdout + answer.stderr)
    rows = [(int(line.split(' ')[0]), [int(x, 16) for x in line[line.index('[') + 1:line.index(']')].split(', ')])
        for line in open(work + '/log')]
    memory, calls = collections.defaultdict(int), []
    for i, (pc, r) in enumerate(rows):
        w = code[pc]; op, to, by = w & 255, w >> 8 & 15, w >> 12 & 15
        offset = signed(w >> 16 & 0xFFFF, 16)
        next_pc, after = rows[i + 1] if i + 1 < len(rows) else (None, None)
        touched, change = [], {}
        if op in WIDTH:
            base = r[by] if op in LOADS else r[to]
            touched = [base + offset + k for k in range(WIDTH[op])]
            if op in STORES:
                value = r[by] if op & 1 else signed(w >> 32, 32) & U
                change = {a: value >> 8 * k & 255 for k, a in enumerate(touched)}
        if op == 0x85 and w >> 32 != ABORT:
            copies = w >> 32 == MOVE
            touched = [r[1] + k for k in range(r[3])]
            change = {a: memory[r[2] + k] if copies else r[2] & 255 for k, a in enumerate(touched)}
            touched += [r[2] + k for k in range(r[3])] if copies else []
        near = sorted({a + d for a in touched for d in (-1, 0, 1)}) if touched else []
        steps.append(dict(pc=CODE + 8 * pc, slots=(w, code[pc + 1] if pc + 1 < len(code) else 0), registers=r, op=op,
            calls=[list(c) for c in calls], before={a: memory[a] for a in near},
            next=None if next_pc is None else CODE + 8 * next_pc, after=after, bytes=[change.get(a, memory[a]) for a in near]))
        seen[op] += 1
        memory.update(change)
        if op == 0x8D: calls.insert(0, (CODE + 8 * pc + 8, r))
        if op == 0x95 and calls: calls.pop(0)
        if next_pc is None: steps[-1]['how'] = answer.stdout.split(': ', 1)[1].split(' written')[0]

def numbers(all_of): return '[ ' + ', '.join(map(str, all_of)) + ' ]' if all_of else '[]'
def cells(memory): return '[ ' + ', '.join(f'({a}, {b})' for a, b in memory.items()) + ' ]' if memory else '[]'
with open(work + '/src/Lib.antt', 'w') as f:
    f.write(open(os.path.dirname(os.path.abspath(__file__)) + '/Steps.antt').read())
    f.write('\nanswers : List (List ℕ)\nanswers =\n')
    for s in steps:
        calls = ' ∷ '.join(f'saved {back} {numbers(r)}' for back, r in s['calls']) + ' ∷ []' if s['calls'] else '[]'
        f.write(f"    after {s['pc']} {s['slots'][0]} {s['slots'][1]} {numbers(s['registers'])} ({calls}) {cells(s['before'])} ∷\n")
    f.write('    []\n')
project = json.load(open(root + '/antt-project.json'))
def resolve(x):
    if isinstance(x, dict): return {k: resolve(v) for k, v in x.items()}
    return x if not isinstance(x, str) or not x.startswith(('.', '/')) else os.path.normpath(os.path.join(root, x))
project = resolve(project)
project['name'] = 'Compared'
project['mounts']['SolanaMachine'] = root
json.dump(project, open(work + '/antt-project.json', 'w'))
answer = subprocess.run([os.environ['ANTT'], 'nf', '--whole', 'src/Lib.antt', 'answers'], cwd=work, capture_output=True, text=True)
if answer.returncode: sys.exit(answer.stdout[-2000:] + answer.stderr[-2000:])
import re
given, current, depth = [], None, 0
# A list ends in an empty one, which has no number in it.
for group in re.findall(r'\d+|\[\]', answer.stdout):
    if group != '[]': current = (current or []) + [int(group)]
    elif current is not None: given.append(current); current = None
assert len(given) == len(steps), (len(given), len(steps))
wrong, how = 0, collections.Counter()
for s, got in zip(steps, given):
    if s['next'] is None:
        same = got == [2, s['registers'][0]] if 'Ok(%d)' % s['registers'][0] in s['how'] else \
            got == [3] if 'DivideByZero' in s['how'] else got[0] == 1 and 'abort' in s['how']
        how[s['how'].split('(')[0]] += 1
    elif s['op'] == 0x85:
        # The model leaves `r1` to `r5` open.
        same = got[:2] == [1, s['next']] and s['after'][0] == 0 and got[8:12] == s['after'][6:10] and got[12:] == s['bytes']
    else:
        same = got == [0, s['next'], *s['after'][:10], *s['bytes']]
    if not same:
        wrong += 1
        if wrong < 6: print(hex(s['op']), s, got, sep='\n  ')
print(f'{len(steps)} steps of {programs} programs, {len(seen)} kinds of instruction, {dict(how)} at the end: {wrong} wrong')
sys.exit(wrong > 0)
