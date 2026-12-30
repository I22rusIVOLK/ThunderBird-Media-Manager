"""Persistent discovery queue. Only the scheduler can submit new plans."""
from collections import defaultdict
from contextlib import closing
from pathlib import Path
import re,sqlite3,time
from history import file_key,norm
from review import READY,LINKED,parse,key
from identify import filename_title,title_parts,editable
from linkops import Journal,stamp,plan,native

WAIT=600

def record(db,review,roots,epoch):
    db.execute('CREATE TABLE IF NOT EXISTS inbox(src,rel,uid,size,mtime,since,epoch,PRIMARY KEY(src,rel,uid))')
    db.execute('CREATE TABLE IF NOT EXISTS armed(src PRIMARY KEY,epoch)')
    armed=dict(db.execute('SELECT * FROM armed'))
    prior={r[:3]:r[3:] for r in db.execute('SELECT * FROM inbox')}
    for root in roots:
        db.execute('DELETE FROM inbox WHERE src=?',(root,))
        db.execute('INSERT OR REPLACE INTO armed VALUES (?,?)',(root,epoch))
    now=time.time()
    for e in review.items:
        k=file_key(e)
        if e.state==LINKED or e.excluded or (not e.new and k not in prior):continue
        previous=prior.get(k)
        token=previous[3] if previous else (epoch if armed.get(k[0])==epoch else '')
        e.fresh=not previous
        e.pending=True
        e.stable=False
        e.armed=bool(epoch and epoch==token)
        if str(Path(e.src)/e.rel) in getattr(review,'cached',set()):
            if previous:db.execute('INSERT INTO inbox VALUES (?,?,?,?,?,?,?)',k+previous)
            continue
        size=mtime=0
        since=now
        try:
            sig=stamp(Path(e.src)/e.rel)
            if sig[:2]!=e.uid:raise ValueError()
            e.observed=sig
            size,mtime=sig[2:]
            if previous and previous[:2]==(size,mtime) and previous[2]<=now:
                since=previous[2]
                e.stable=now-since>=WAIT
        except (OSError,ValueError):pass
        db.execute('INSERT INTO inbox VALUES (?,?,?,?,?,?,?)',k+(size,mtime,since,token))

def bucket(review,e):
    from catalog import norm as winpath
    mapping=getattr(getattr(review,'qb',None),'keys_by_path',None)
    if mapping is None:return e.group
    return mapping.get(winpath(Path(e.src)/e.rel),e.group)

def groups(review):
    result=defaultdict(list)
    for e in review.items:
        if getattr(e,'pending',False) and not e.excluded and e.state!=LINKED:
            result[bucket(review,e)].append(e)
    return result

def dismiss(history,rows):
    with closing(sqlite3.connect(history.path)) as db,db:
        db.executemany('DELETE FROM inbox WHERE src=? AND rel=? AND uid=?',[file_key(e) for e in rows])
    for e in rows:e.pending=False

def eligible(review,e):
    if not (e.armed and e.stable and editable(e) and e.state==READY and not e.hint):return False
    if not re.search(r'(?i)(?:^|[ ._-])S\d{1,3}E\d{1,4}(?=$|[ ._-])',e.rel.stem):return False
    season,a,b=parse(e.number)
    if not season or a!=b:return False
    name,year=filename_title(e.rel.stem)
    options=[t for t in review.names[e.dst] if key(title_parts(t)[0])==key(name) and
             (not year or title_parts(t)[1]==year)]
    return options==[e.title] and bool(title_parts(e.title)[1])

def auto_apply(review,history,stop,root):
    from qbt import allowed
    if review.suggestions:return []
    db=Journal(history.path.parent/'links.sqlite3')
    prior={norm(r['src']) for r in db.records()}
    results=[]
    for rows in groups(review).values():
        if stop():break
        if rows[0].src!=root or not allowed(review,rows):continue
        if len({x.title for x in rows})!=1:continue
        if not all(eligible(review,e) and norm(Path(e.src)/e.rel) not in prior for e in rows):continue
        try:
            plans=[plan(e) for e in rows]
            if any(p.signature!=e.observed for p,e in zip(plans,rows)):continue
            if any(Path(native(p.src)).with_name(p.src.name+ext).exists()
                   for p in plans for ext in ('.part','.!qB','.aria2')):continue
        except (ValueError,OSError):continue
        if stop():break
        results.extend(db.apply(plans))
    return results

def lookup(review,cache,port,stop):
    """Return suggestions only. Never change names, numbers or import eligibility."""
    from catalog import Client
    from identify import suggest,search
    import vault
    client=None
    budget=4
    for rows in groups(review).values():
        if stop():break
        e=rows[0]
        if not all(x.stable for x in rows) or not e.dst:continue
        title,_=suggest(Path(e.src,*e.group[1]),rows,review.names[e.dst])
        if not title or title in review.names[e.dst]:continue
        k=(port,title)
        if k not in cache:
            if not budget:continue
            try:
                if client is None:client=Client(vault.read(port),port)
                cache[k]=search(client,title)
                budget-=1
            except Exception:
                e.lookup_note='Поиск недоступен. Проверьте сохранённый ключ и сервер.'
                break
        matches=cache[k]
        if len(matches)==1:
            e.candidate=matches[0]
            e.lookup_note='Jellyfin предлагает «'+matches[0]+'». Подтвердите в мастере.'
        elif matches:e.lookup_note='Jellyfin нашёл несколько вариантов. Выберите год в мастере.'
        else:e.lookup_note='Jellyfin не нашёл совпадений. Уточните название в мастере.'
