#!/usr/bin/env python3
"""tree.py: writes proof/build, the AnTT project of the Solana backend's proof.

Most of the proof says nothing about a processor, and comes unchanged from Rattle's bootstrap/proof at the
pinned commit, apart from its imports. Every name of the x86 machine is replaced here by Solana's. The
files in own/ add to those, or take their place. Nothing here is trusted: AnTT checks the result.
"""
import json, os, pathlib, re, shutil, sys

here = pathlib.Path(__file__).resolve().parent
rattle = (here / '../../.toolchain/rattle').resolve()
source = rattle / 'bootstrap/proof/src'
own = here / 'own'
build = here / 'build'

# The folders and files that the proof takes from Rattle. `leave` lists what it doesn't.
take = (here / 'taken').read_text().split()
leave = {line.split()[0] for line in (here / 'left').read_text().splitlines() if line and line[0] != '#'}

RUNNING, MACHINE = 'RattleMiniProof.Solana.Running', 'SolanaMachine.Machine'
# A module's names that have a new home, or all of its names, and that home
moved = {
    'Rattle.assembler.specs.Lemmas.Running': [(None, RUNNING)],
    'Rattle.assembler.specs.Running': [(None, RUNNING)],
    'Rattle.assembler.specs.Follows': [(None, RUNNING)],
    'Rattle.assembler.specs.Loaded': [({'Linked'}, RUNNING)],
    'Rattle.assembler.specs.Machine': [({'Core', 'set_register', 'set_bytes'}, MACHINE)],
    'Rattle.x64_refinement.specs.Convention': [({'HasReturned', 'IsStart', 'IsInCaller', 'result_bytes', 'result_place',
                                                  'arguments_end'}, 'RattleMiniProof.Solana.Convention')],
    'RattleMini.Frames': [(None, 'Solana.Frames')],
    'RattleMini.Code': [({'jump', 'jump_back', 'jump_size'}, 'Solana.Isa')],
    'RattleMini.Commands': [({'jump_over'}, 'Solana.Isa'), ({'command_code'}, 'Solana.Store')],
    'RattleMini.X64': [({'into', 'jump_if_zero', 'item_address'}, 'Solana.Evaluate')],
    'RattleMini.Control': [({'before', 'begin_storage', 'call_statement', 'run_arms', 'run_body', 'run_statement',
                             'simply', 'plan_for', 'compiled_in', 'compiled'}, 'Solana.Control')],
    'RattleMini.Statements.Calls': [({'function_call', 'go_to', 'keep_result', 'return_code', 'call_code', 'pass_all',
                                      'pass', 'put'}, 'Solana.Calls')],
    'RattleFunction.Simulation': [(None, 'RattleMiniProof.Sequential.Simulation')],
    'RattleFunction.Function': [(None, 'RattleMiniProof.Sequential.Function')],
    'RattleFunction.Proofs.Compose': [(None, 'RattleMiniProof.Sequential.Compose')],
    'RattleMiniProof.Host': [({'signature_for'}, 'RattleMiniProof.Solana.Convention')],
}
statement = re.compile(r'^from ([\w.\-]+) use((?: [^\n]*)?(?:\n    [^\n]*)*)\n', re.M)

def redirect(text):
    def one(match):
        module, names = match[1], [it.strip() for it in match[2].replace('\n', ' ').split(',')]
        if module not in moved:
            return match[0]
        parts, stay = [], names
        for which, new in moved[module]:
            parts.append((new, [it for it in stay if which is None or it.split()[0] in which]))
            stay = [it for it in stay if it not in parts[-1][1]]
        lines = [f'from {place} use {", ".join(some)}\n' for place, some in [(module, stay)] + parts if some]
        return ''.join(lines)
    return statement.sub(one, text)

# edits/PATH holds pairs of texts: each old one has to occur once, and the new one takes its place. A line with
# only an ellipsis stands for all lines up to the next one, or up to the end of the file.
def edited(path, text):
    file = here / 'edits' / path
    if file.exists():
        for part in ('\n' + file.read_text()).split('\n==== ')[1:]:
            old, new = part.split('\n', 1)[1].split('\n---- becomes')
            old, new = old.strip('\n'), new.strip('\n')
            pattern = re.escape(old).replace('\\\n', '\n').replace('\n…\n', '\n(?s:.*?)\n')
            if pattern.endswith('\n…'):
                pattern = pattern[:-1] + '(?s:.*)'
            count = len(re.findall(pattern, text))
            if count != 1:
                sys.exit(f'{file}: {count} times in the source:\n{old}')
            text = re.sub(pattern, lambda _: new, text)
    return text

files = {}
# How code follows MIR, for a machine with one thread: Rattle's definition without atomics and tables that change
framework = rattle / 'compiler/backend/refinement/function/src'
for name in ['Simulation', 'Function', 'Proofs/Compose']:
    at = f'Sequential/{name.split("/")[-1]}.antt'
    files[at] = edited(at, redirect((framework / f'{name}.antt').read_text()))
for path in sorted(source.rglob('*.antt')):
    name = path.relative_to(source).as_posix()
    if name.split('/')[0].removesuffix('.antt') in take and name not in leave:
        files[name] = edited(name, redirect(path.read_text()))
for path in sorted(own.rglob('*.antt')):
    files[path.relative_to(own).as_posix()] = path.read_text()

# A module is declared by the file that is named like its folder. Declarations of missing ones go away.
for name, text in list(files.items()):
    folder = name.removesuffix('.antt') + '/' if name != 'Lib.antt' else ''
    def keep(match):
        return match[0] if folder + match[2] + '.antt' in files else ''
    if folder or name == 'Lib.antt':
        files[name] = re.sub(r'^((?:pub )?mod ([A-Z]\w*)( +--.*)?\n)', keep, text, flags=re.M)
tops = sorted({name.split('/')[0].removesuffix('.antt') for name in files})
files['Lib.antt'] = ''.join(f'pub mod {top}\n' for top in tops if top != 'Lib')

project = json.loads((rattle / 'bootstrap/proof/antt-project.json').read_text())
project['mounts'] = {name: os.path.relpath(rattle / 'bootstrap/proof' / path, build) for name, path in project['mounts'].items()}
more = {
    'RattleCallTable': 'logic/linux/table',
    'text': 'antt/lib/native-text',
}
project['mounts'] |= {name: os.path.relpath(rattle / path, build) for name, path in more.items()}
project['mounts'] |= {'SolanaMachine': '../../machine', 'Solana': '../../backend'}
files_of_build = {f'src/{name}': text for name, text in files.items()} | {'antt-project.json': json.dumps(project, indent=2) + '\n'}

# An unchanged file keeps its time, so that AnTT needn't read it again.
build.mkdir(exist_ok=True)
for path in list(build.rglob('*')):
    if path.is_file() and path.relative_to(build).as_posix() not in files_of_build:
        path.unlink()
for name, text in files_of_build.items():
    path = build / name
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() or path.read_text() != text:
        path.write_text(text)
