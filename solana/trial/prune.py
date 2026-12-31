# Writes crates.used from ids and all.listing: keeps the items that main reaches, by any id that an item mentions.
import re,sys
main=open('ids').readline().strip()
crates=[l.split() for l in open('ids').read().splitlines()[1:]]
name_of={};body={};code=[]
for l in open('all.listing'):
    m=re.match(r'"([^"]+)" = (.*)',l)
    if not m: continue
    n,t=m.groups()
    if n.endswith('.code'):
        for i,q in re.findall(r'0 = (\d+); 1 = "([^"]+)"',t): name_of[i]=q
        code.append(t)
    else: body[n]=t
# statics are listed without an id: it is their first number
for t in code:
    s=t.split('; statics = ')[1].split('; thread_locals')[0]
    for q in re.findall(r'"([^"]+)"',s): name_of[re.search(r'\d+',body[q]).group()]=q
seen=set();todo=[main]
num=re.compile(r'\d{6,}')
while todo:
    i=todo.pop()
    if i in seen or i not in name_of: continue
    seen.add(i); todo+=num.findall(body[name_of[i]])
with open('crates.used','w') as f:
    for c in crates: f.write(' '.join(i for i in c if i in seen)+'\n')
print(len(seen))
