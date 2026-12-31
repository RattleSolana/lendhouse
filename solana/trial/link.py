"""Places the items that a program needs, and asks antt for the pieces of a program for SBPF v3.

    link.py FOLDER MAIN OUTPUT

FOLDER is one that compile.sh or prove.sh made, with a program's MIR, and MAIN the id of its `main`. This only
finds the layout: `Solana.Linker` checks it, and gives every byte but the header's. If FOLDER has a list
`all_statics`, then the program has all of these, in that order, and not only those that it reaches.
"""
import re,sys,subprocess,os,struct,json,time
from concurrent.futures import ThreadPoolExecutor
P=sys.argv[1]; MAIN=sys.argv[2]; OUT=sys.argv[3]
OUT=os.path.abspath(OUT); ANTT=os.environ['ANTT']; os.chdir(P); env=os.environ
tok=re.compile(r'[(){};]|[^\s(){};]+')
def whole(xs):
    parts=[[]]
    for x in xs:
        if isinstance(x,str) and x=='∷': parts.append([])
        else: parts[-1].append(x)
    parts=[p[0] if len(p)==1 else p for p in parts]; out=parts.pop()
    while parts: out=['std.List.◌∷◌',parts.pop(),out]
    return out
def parse(t):
    ts=tok.findall(t); i=0
    def app(stop):
        nonlocal i; xs=[]
        while ts[i] not in stop:
            x=ts[i]; i+=1
            if x=='(': xs.append(app((')',))); i+=1
            elif x=='record' and ts[i]=='{':
                i+=1; r={}
                while ts[i]!='}':
                    k=ts[i]; i+=2; r[k]=app((';','}'))
                    if ts[i]==';': i+=1
                i+=1; xs.append(r)
            else: xs.append(x)
        return whole(xs)
    ts.append(''); return app(('',))
def lst(x):
    out=[]
    while isinstance(x,list): out.append(x[1]); x=x[2]
    assert x.endswith('[]'),x
    return out
def emit(x):
    if isinstance(x,dict): return 'record {'+'; '.join(f'{k} = {emit(v)}' for k,v in x.items())+'}'
    if isinstance(x,list):
        if x[0].endswith('◌∷◌'): return f'({emit(x[1])} ∷ {emit(x[2])})'
        return '('+' '.join(emit(y) for y in x)+')'
    if x.isdigit() or x=='[]': return x
    q,_,n=x.rpartition('.')
    return {'RattleLanguage.Types':'C.','RattleLanguage.Syntax':'M.','Rattle.object.types':'R.','Rattle.object.types.symbol-Runtime':'R.','C':'C.','M':'M.','R':'R.'}.get(q,'')+n
HEAD='''from Build.Whole use value
use RattleLanguage.Types as C
use RattleLanguage.Syntax as M
from Rattle.object.types use symbol-Runtime as R
from RattleIeee.Float use binary32, binary64
from RattleMini.Item use Item, descriptor_item, function_item, local_item, routine_item, static_item, table_item
from Solana.Show use Part, show
from Solana.Linker use piece
from RattleMini.Linker.Directory use hash
from Prim.Native.Nat use ℕ
from std.Option use Option, none, some
from Solana.Loaded use as_loaded
from std.List use List, [], ◌∷◌
'''
J=4
def ask(files):
    """Evaluates a definition in each of these modules, whose texts it takes, at the same time."""
    def one(job):
        n,text=job; f=f'src/Ask{n}.antt'; open(f,'w').write(HEAD+text)
        r=subprocess.run([ANTT,'nf','--whole',f,'shown'],env=env,capture_output=True,text=True)
        if r.returncode: sys.exit(r.stdout[-2000:]+r.stderr[-3000:])
        return parse(r.stdout)
    with ThreadPoolExecutor(J) as ex: return list(ex.map(one,enumerate(files)))
def spread(xs,ty,term):
    """The value of `term` for each x, from J processes."""
    parts=[xs[i::J] for i in range(J) if xs[i::J]]
    got=ask([f'\nshown : List ({ty})\nshown = '+' ∷ '.join(term(x) for x in p)+' ∷ []\n' for p in parts])
    out={}
    for p,g in zip(parts,got):
        for x,y in zip(p,lst(g)): out[x]=y
    return [out[x] for x in xs]
lib=open('src/Lib.antt').read(); lib=re.sub(r'pub mod (Ask\d+|Layout)\n','',lib)
open('src/Layout.antt','w').write('')
open('src/Lib.antt','w').write(lib+''.join(f'pub mod Ask{i}\n' for i in range(J))+'pub mod Layout\n')
t0=time.time()
# ---- the items that `main` needs, and their sizes
ALL=os.path.exists('all_statics'); STATICS=list(map(int,open('all_statics').read().split())) if ALL else []
found={}; pending=[f'(function_item record {{id = {MAIN}; generic_args = []}})']+[f'(static_item {i})' for i in STATICS+[2000,2002,2001]]
last=lambda q: q.split('.')[-1]
while pending:
    new=[]
    for i,ps in zip(pending,spread(pending,'List Part',lambda i: f'show (as_loaded (value {MAIN})) {i}')):
        ps=lst(ps); size=0; align=8
        for p in ps:
            if p=='Solana.Show.missing': sys.exit(f'can not compile {i}')
            k=last(p[0])
            if k in('names','points'): new.append(emit(p[1]))
            if k=='bits': size+=int(p[1])
            elif k=='bytes': size+=len(lst(p[1]))
            elif k=='fill': size+=int(p[1])
            elif k=='points': size+=8
            elif k=='aligned': align=max(8,int(p[1]))
        found[i]=(max(8,-(-size//8)*8),align)
    pending=[i for i in dict.fromkeys(new) if i not in found]
print(len(found),'items',round(time.time()-t0,1),'s')
# ---- the layout
items=list(found); key=dict(zip(items,map(int,spread(items,'ℕ',lambda i: f'hash {i}'))))
is_code=lambda i: i.startswith(('(function_item','(routine_item'))
def place(all,at,base):
    out=[]
    for i in sorted(all,key=key.get):
        size,align=found[i]; at+=-(base+at)%align; out.append((i,at)); at+=size
    return out,at
constants,constants_end=place([i for i in items if not is_code(i)],0,4096)
code,code_end=place([i for i in items if is_code(i)],2**32-4096+48,4096)
# Zeros between two items belong to the first, so the first has to start where the section does.
def tree(xs):
    if not xs: return 'no_entries'
    m=len(xs)//2; i,at=xs[m]
    return f'(entry {tree(xs[:m])} {key[i]} (record {{item = {i}; offset = {at}}}) {tree(xs[m+1:])})'
ids=STATICS+[2000,2002,2001] if ALL else [re.search(r'\d+',i).group() for i in items if i.startswith('(static_item')]
open('src/Layout.antt','w').write(HEAD+f'''from Solana.Linker use Layout
from RattleMini.Linker.Directory use entry, no_entries
from RattleLanguage.Syntax use StaticId

unfoldable pub ids : List StaticId
ids = {' ∷ '.join(map(str,ids))} ∷ []

unfoldable pub layout : Layout
layout = record {{
  constants = {tree(constants)};
  constants_end = {constants_end};
  code = {tree(code)};
  code_end = {code_end};
}}
''')
# ---- the pieces
n=1+len(constants)+len(code)
HEAD+='from Build.Layout use ids, layout\n'
pieces=spread(list(range(n)),'Option (List ℕ)',lambda i: f'piece (as_loaded (value {MAIN})) ids layout {i}')
def words(i):
    p=pieces[i]
    if not isinstance(p,list): sys.exit(f'piece {i} has no value: {([0]+constants+code)[i]}')
    return b''.join(struct.pack('<Q',int(x)) for x in lst(p[1]))
ro=bytes(4096)+b''.join(words(i) for i in range(1,1+len(constants)))
text=words(0)+b''.join(words(i) for i in range(1+len(constants),n))
ident=b'\x7fELF\x02\x01\x01'+bytes(9)
eh=ident+struct.pack('<HHIQQQIHHHHHH',3,247,1,1<<32,64,0,3,64,56,2,64,0,0)
ph=struct.pack('<IIQQQQQQ',1,4,176,0,0,len(ro),len(ro),8)+struct.pack('<IIQQQQQQ',1,1,176+len(ro),1<<32,1<<32,len(text),len(text),8)
open(OUT,'wb').write(eh+ph+ro+text)
json.dump([(at+4096-2**32,i) for i,at in code],open(OUT+'.syms','w'),ensure_ascii=False)
print('code',len(text),'data',len(ro),round(time.time()-t0,1),'s')
if ALL:
    listed=lambda xs: '('+''.join(f'{x} ∷ ' for x in xs)+'[])'
    names=[f'words{i}' for i in range(n)]
    own='\n'.join(f'abbrev pub {name} : List ℕ\n{name} = {listed(int(x) for x in lst(piece[1]))}\n' for name,piece in zip(names,pieces))
    open('src/Pieces.antt','w').write(f'''from Build.Layout use ids, layout
from Build.Whole use main, value
from Prim.Native.Nat use ℕ
from RattleMini.Source use Source
from RattleMiniProof.Linking.Pieces use AreEach, ArePieces, Pieces, are_pieces
from Solana.Linker use piece
from Solana.Loaded use as_loaded
from std.List use List, [], ◌++◌, ◌∷◌
from std.Option use Option, some
from std.Path use refl, ◌≡◌

{own}
abbrev pub pieces : Pieces
pieces = record {{
  start = words0;
  constants = {listed(names[1:1+len(constants)])};
  functions = {listed(names[1+len(constants):])};
}}

abbrev source : Source
source = as_loaded (value main)

-- The kernel computes these two, in the last step of ../prove.sh.
abbrev pub Starts : Type 0
Starts = piece source ids layout 0 ≡ some pieces.start

abbrev pub Each : Type 0
Each = AreEach source ids layout 0 (pieces.constants ++ pieces.functions)

abbrev pub Found : Type 0
Found = Option (List ℕ)

abbrev pub found : List ℕ → Found
found = some

pub is_given : Starts → Each → ArePieces source ids layout pieces
unfolding layout
is_given starts each = are_pieces source ids layout pieces starts each refl refl
''')
