"""Saved inventory. Timed scans can only enter explicitly selected directories."""
import json,os,sqlite3,time
from pathlib import Path
from contextlib import closing
from catalog import norm
from core import windows_scan_path
from review import LINKED
from collection_data import problems

MODES=['Автоматически','Всегда наблюдать','Только вручную']

def read(path,key,default):
    with closing(sqlite3.connect(path)) as db:
        db.execute('CREATE TABLE IF NOT EXISTS watch(k TEXT PRIMARY KEY, v TEXT)')
        row=db.execute('SELECT v FROM watch WHERE k=?',(key,)).fetchone()
        return json.loads(row[0]) if row else default

def write(path,key,value):
    with closing(sqlite3.connect(path)) as db,db:
        db.execute('CREATE TABLE IF NOT EXISTS watch(k TEXT PRIMARY KEY, v TEXT)')
        db.execute('INSERT OR REPLACE INTO watch VALUES(?,?)',(key,json.dumps(value,ensure_ascii=False)))

def folders(sh):
    return {str(Path(e.src,*e.group[1])) for e in sh.rows if e.single or len(e.rel.parts)>1}

def decision(sh,expected,alerts):
    if problems(sh) or any(e.state!=LINKED or str(Path(e.src)/e.rel) in alerts for e in sh.rows):
        return 'Есть проблемы'
    status=getattr(expected,'status','')
    if status in ('Returning Series','In Production','Planned','Pilot'):return 'Продолжается'
    if status not in ('Ended','Canceled','Cancelled'):return 'Статус неизвестен'
    if not (sh.synced and sh.files and sh.rows and set(sh.files)==set(sh.remote)
            and getattr(expected,'complete',False) and expected
            and {k:v for k,v in sh.seasons.items() if k}==expected):
        return 'Нужна сверка'
    return 'Архив'

def update(w,sh,mode=None,rules=None):
    path=w.history.path
    single=rules is None
    if single:rules=read(path,'rules',{})
    rule=rules.setdefault(sh.path,{'mode':0})
    if mode is not None:rule['mode']=mode
    status=decision(sh,w.expected.get(sh.tmdb),w.review.alerts)
    if status=='Архив' and getattr(w.snapshot,'offline',False):status='Нужна сверка'
    if busy(sh,w):status='Архив' if rule.get('status')=='Архив' and not mode else 'Загружается'
    elif status=='Архив' and w.ui.value('qbEnabled',False,type=bool) and (w.monitor.error or not w.monitor.stamp):
        status='Нужна сверка'
    if w.result[1] or w.review.suggestions:status='Нужна сверка'
    # Keep the last confirmed archive across restarts without a fresh snapshot.
    signature=sorted((str(Path(e.src)/e.rel),str(e.uid),e.number) for e in sh.rows)
    signature=[list(x) for x in signature]
    if (status=='Статус неизвестен' and rule.get('status')=='Архив' and not w.expected.get(sh.tmdb)
        and signature==rule.get('signature') and sorted(sh.files)==rule.get('files')):status='Архив'
    if status=='Статус неизвестен' and not sh.synced and rule.get('status')=='Продолжается':
        status='Продолжается'
    if status=='Статус неизвестен' and sh.synced:
        meta=w.snapshot.shows.get(sh.path,{})
        if meta.get('Status') in ('Continuing','Returning Series','In Production'):status='Продолжается'
    rule.update(status=status,folders=sorted(folders(sh)),files=sorted(sh.files),signature=signature,
                tmdb=sh.tmdb or rule.get('tmdb',''))
    if single:write(path,'rules',rules)
    return rule

def describe(rule):
    if rule['mode']==2:return 'Только ручная проверка'
    if rule['mode']==1:return 'Под наблюдением'
    return rule['status']

def targets(path,only=None):
    rules=read(path,'rules',{})
    active=set()
    blocked=set()
    for key,r in rules.items():
        paths=set(map(norm,r['folders']))|{key}
        if only is not None:
            if key==only:active.update(paths)
        elif r['mode']==2 or (not r['mode'] and r['status']=='Архив'):
            blocked.update(paths)
        elif r['mode']==1 or r['status'] in ('Продолжается','Есть проблемы','Нужна сверка','Загружается'):
            active.update(paths)
    return {a for a in active if not any(a==b or a.startswith(b+'\\') or b.startswith(a+'\\') for b in blocked)}

def native(s):
    return windows_scan_path(s) if os.name=='nt' else s

class Inventory:
    def __init__(self,path,data,ignored,scope=None):
        self.path=path
        self.key=[data,sorted(ignored)]
        self.scope=scope
        self.old={}
        self.new={}
        self.cached=set()
        self.exact={}
        if scope is not None:
            saved=read(path,'inventory',{})
            if saved.get('key')!=self.key:raise ValueError('Нужна первая ручная проверка папок после изменения настроек.')
            self.old=saved['rows']
            self.stamp=saved.get('stamp','')

    def save(self):
        self.stamp=time.strftime('%d.%m.%Y %H:%M:%S')+(' · полная' if self.scope is None else ' · выборочная')
        prior=read(self.path,'inventory',{})
        fresh={}
        for f in self.key[0]['folders']:
            base=f['src']
            if f['kind']!='Фильмы' or base not in self.new:continue
            old=dict(prior.get('rows',{}).get(base,[]))
            for rel,uid in self.new[base]:
                path=norm(Path(base)/rel)
                if (path in self.exact or prior.get('movie_new',{}).get(path)==uid or
                    (base in prior.get('rows',{}) and old.get(rel)!=uid)):
                    fresh[path]=uid
        write(self.path,'inventory',dict(key=self.key,rows=self.new,stamp=self.stamp,movie_new=fresh))

    def walk(self,data,stop,progress,visit,ignored=()):
        from core import inventory
        from review import relative,identity
        rows,errors=[],[]
        for f in data['folders']:
            if not f['on']:continue
            base=f['src']
            items=self.new[base]=[]
            def collect(_,p):
                uid=identity(p)
                items.append([str(relative(p,base)),list(uid)])
                visit(f,p,uid)
            if self.scope is None:
                scan=inventory(dict(data,folders=[f]),stop,progress,collect,ignored)
                if scan is None:return
                rows.extend(scan[0]);errors.extend(scan[1])
                continue
            for root,path,size in self.exact.values():
                if root==base:collect(f,native(str(path)))
            dirs={Path(d) for d in getattr(self,'directories',[]) if Path(base) in Path(d).parents or Path(d)==Path(base)}
            if f.get('single') and norm(base) in self.scope:dirs.add(Path(base))
            for rel,uid in self.old[base]:
                if stop():return
                part=Path(rel)
                if part.is_absolute() or '..' in part.parts or part.drive:raise ValueError('Проверьте сохранённый путь')
                p=Path(base)/part
                if norm(p) in self.exact:continue
                parent=next((x for x in p.parents if norm(x) in self.scope and (x==Path(base) or Path(base) in x.parents)),None)
                if parent is not None:
                    dirs.add(parent)
                    continue
                items.append([rel,uid])
                self.cached.add(str(p))
                visit(f,native(str(p)),tuple(uid))
            if None in self.scope and f.get('kind') in ('Сериалы','Мультсериалы') and not f.get('single'):
                known={Path(rel).parts[0] for rel,_ in self.old[base]}
                skip=set(map(norm,ignored))
                with os.scandir(native(base)) as entries:
                    for e in entries:
                        if e.name in known or norm(Path(base)/e.name) in skip:continue
                        if e.is_dir(follow_symlinks=False) and not e.is_symlink() and not getattr(e,'is_junction',lambda:False)():
                            dirs.add(Path(base)/e.name)
            for folder in dirs:
                if any(parent in dirs for parent in folder.parents):continue
                if any(norm(folder)==norm(i) or norm(folder).startswith(norm(i)+chr(92)) for i in self.key[1]):continue
                if '..' in folder.parts:raise ValueError('Недопустимый путь')
                # Reject junctions and symlinks even if replaced since the last full scan.
                current=Path(base)
                for name in folder.relative_to(base).parts:
                    current=current/name
                    if current.is_symlink() or getattr(current,'is_junction',lambda:False)():
                        raise ValueError('Путь изменён · '+str(current))
                scan=inventory(dict(data,folders=[dict(f,src=str(folder))]),stop,progress,collect,ignored)
                if scan is None:return
                errors.extend(scan[1])
            rows.append((base,len(items),0,0))
        return rows,errors

def register(w):
    from collection_data import shows
    rules=read(w.history.path,'rules',{})
    for sh in shows(w):
        if not sh.rows:continue
        if sh.path in rules and rules[sh.path]['status']=='Архив' and all(str(Path(e.src)/e.rel) in getattr(w.review,'cached',set()) for e in sh.rows):continue
        update(w,sh,rules=rules)
    write(w.history.path,'rules',rules)

def busy(sh,w):
    roots=set(map(norm,folders(sh)))
    for t in w.monitor.data.values():
        content=norm(t.get('content_path',''))
        if t['progress']<1 and any(content==r or content.startswith(r+'\\') for r in roots):return True
    return False
