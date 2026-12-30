"""Verified transfers with per-show recovery and optional batch IDs."""
from pathlib import Path
import os,json,sqlite3,re
from contextlib import closing
from collections import defaultdict
from catalog import norm
from linkops import native,require,stamp,checked,chain
from exclusions import roots,signature,connect
from movies import SHOW
from core import DEFAULT

def database(j):
    db=connect(j)
    db.execute('CREATE TABLE IF NOT EXISTS routes(folder TEXT PRIMARY KEY, payload TEXT, stage TEXT)')
    return db

def active(path):
    if not path.exists():return {}
    with closing(sqlite3.connect(path)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='routes'").fetchone():return {}
        return {Path(f):(json.loads(p),s) for f,p,s in db.execute("SELECT * FROM routes WHERE stage!='restored'")}

def target(folder):
    return folder.parent.parent/SHOW/folder.name

def inventory(j,data):
    batches=defaultdict(dict)
    pairs=set(roots(data))
    for row in j.records():
        if row['state']!='Создано':continue
        dst=Path(row['dst'])
        for old,new in pairs:
            if dst.parent.parent.parent!=new or '..' in dst.parts:continue
            folder=old/dst.parent.parent.name
            batches[folder].setdefault(str(dst.relative_to(new/folder.name)),[row['src'],row['sig']])
    return dict(batches)

def audit(client,folders,progress,stop):
    libraries=client.get('Library/VirtualFolders')
    indexes={}
    for root in {p.parent for f in folders for p in (f,target(f))}:
        hits=[lib for lib in libraries if norm(root) in {norm(p) for p in lib.get('Locations',[])}]
        require(len(hits)==1 and hits[0].get('ItemId'),'Проверьте путь медиатеки Jellyfin · '+str(root))
        parent=hits[0]['ItemId']
        index=defaultdict(list)
        for kind in ('Series','Episode'):
            for item in client.items(kind,progress,stop,parent=parent,light=True,fields='Path'):
                if item.get('Path'):index[norm(item['Path'])].append(item)
        indexes[root]=index
    result={}
    for f,files in folders.items():
        new=target(f)
        oldidx,idx=indexes[f.parent],indexes[new.parent]
        old=sum(bool(oldidx.get(norm(f/r))) for r in files)
        cards=idx.get(norm(new),[])
        missing=[r for r in files if len(idx.get(norm(new/r),[]))!=1]
        ok=bool(files) and len(cards)==1 and not missing
        result[f]=(ok,old,bool(oldidx.get(norm(f))),len(files)-len(missing),
                   ' / '.join(i.get('Name','') for i in cards),missing)
    return result

def exists(p):return os.path.lexists(native(p))

def validate(f,files,data,restore=False):
    pairs=set(roots(data))
    require((f.parent,target(f).parent) in pairs and len([p for p in pairs if p[1]==target(f).parent])==1,
            'Неоднозначная папка сериалов')
    require(files and f.name not in ('','.','..') and '..' not in f.parts,'Неверный каталог')
    chain(f.parent)
    chain(target(f))
    sources=[Path(g['src']) for g in data['folders'] if g.get('dst') and Path(g['dst'])==f.parent and g['on'] and g['kind']=='Сериалы']
    for rel,(src,sig) in files.items():
        r=Path(rel)
        require(not r.anchor and len(r.parts)==2 and re.fullmatch('Season [0-9]+',r.parts[0])
                and r.suffix.lower()[1:] in DEFAULT['extensions'].split() and ':' not in rel,'Неверный путь серии')
        require(any(root in Path(src).parents for root in sources),'Источник вне папок сериалов')
        check(f,r,src,sig,restore)
    if restore:return
    for p in (target(f).parent,target(f),*{(target(f)/r).parent for r in files}):
        require(not exists(p/'.ignore'),'Обнаружен .ignore в мультсериалах')
    chain(f)
    seasons={Path(r).parent.name for r in files}
    require(set(os.listdir(native(f)))-{'.ignore'}==seasons,'Есть дополнительные файлы или каталоги')
    for s in seasons:
        require(set(os.listdir(native(f/s)))=={Path(r).name for r in files if Path(r).parent.name==s},'Изменился состав сезона · '+s)

def check(f,r,src,sig,restore):
    old=f/r
    a=stamp(Path(src))
    require(str(a)==sig and stamp(target(f)/r)==a,'Источник или новая ссылка изменились · '+str(r))
    if not restore or exists(old):
        require(stamp(old)==a and checked(old).st_nlink>=3,'Старая ссылка не совпала · '+str(r))
    else:require(checked(target(f)/r).st_nlink>=2,'Нет второй ссылки')

def marker(db,f):
    p=f/'.ignore'
    row=db.execute('SELECT identity FROM markers WHERE folder=?',(str(f),)).fetchone()
    if not row and not exists(p):return None
    require(row and row[0]==signature(checked(p)),'Нельзя убрать чужой или изменённый .ignore')
    return row[0]

def preview(j,data,f,files):
    require(f not in active(j.path),'Сначала выполните откат')
    require(inventory(j,data).get(f)==files,'Журнал изменился')
    validate(f,files,data)
    with closing(database(j)) as db:return marker(db,f)

def move(j,data,f,files,token,progress=lambda n:None,*,batch=None):
    require(preview(j,data,f,files)==token,'Изменилось исключение')
    payload=json.dumps(dict(files=files,marker=token,batch=batch),ensure_ascii=False)
    with closing(database(j)) as db:
        with db:
            db.execute('BEGIN IMMEDIATE')
            require(not db.execute("SELECT 1 FROM routes WHERE folder=? AND stage!='restored'",(str(f),)).fetchone(),'Операция уже начата')
            db.execute('INSERT OR REPLACE INTO routes VALUES(?,?,?)',(str(f),payload,'pending'))
        try:
            for i,(r,(src,sig)) in enumerate(files.items(),1):
                check(f,Path(r),src,sig,False)
                os.unlink(native(f/r))
                progress(i)
            for p in sorted({(f/r).parent for r in files}):
                chain(p)
                os.rmdir(native(p))
            chain(f)
            if token:
                require(marker(db,f)==token,'Изменился .ignore')
                os.unlink(native(f/'.ignore'))
            os.rmdir(native(f))
            with db:
                db.execute('DELETE FROM markers WHERE folder=?',(str(f),))
                db.execute("UPDATE routes SET stage='done' WHERE folder=?",(str(f),))
        except (OSError,ValueError,sqlite3.Error) as err:
            raise ValueError(f'Операция прервана. Используйте «Восстановить» для {f.name}. {err}') from err
    return len(files)

def restore(j,data,f,progress=lambda n:None):
    payload,_=active(j.path)[f]
    files=payload['files']
    validate(f,files,data,True)
    with closing(database(j)) as db:
        for p in [f,*sorted({(f/r).parent for r in files})]:
            chain(p.parent)
            if not exists(p):os.mkdir(native(p))
            chain(p)
        for i,(r,(src,sig)) in enumerate(files.items(),1):
            check(f,Path(r),src,sig,True)
            if not exists(f/r):os.link(native(Path(src)),native(f/r))
            check(f,Path(r),src,sig,False)
            progress(i)
        with db:
            if payload['marker']:
                p=f/'.ignore'
                if not exists(p):
                    with open(native(p),'xb'):pass
                    db.execute('INSERT OR REPLACE INTO markers VALUES(?,?)',(str(f),signature(checked(p))))
                else:marker(db,f)
            db.execute("UPDATE routes SET stage='restored' WHERE folder=?",(str(f),))
    return len(files)

def eligible(files,reports,routes):
    return {f:files[f] for f in sorted(files) if f not in routes and f in reports
            and reports[f][:3]==(True,len(files[f]),True)}

def group(routes,focus):
    tag=routes.get(focus,({},None))[0].get('batch')
    return {f:p for f,(p,_) in routes.items() if tag and p.get('batch')==tag}

def prepare_many(j,data,selection,job):
    plans={}
    errors=[]
    for f,files in selection.items():
        if job.isInterruptionRequested():break
        job.progress.emit(f'Проверка {len(plans)+len(errors)+1}/{len(selection)} · {f.name}')
        try:plans[f]=(files,preview(j,data,f,files))
        except (ValueError,OSError) as exc:errors.append(f'{f.name} · {exc}')
    return plans,errors

def execute_many(j,data,plans,job,api=None,*,undo=False):
    from uuid import uuid4
    tag=uuid4().hex
    stop=job.isInterruptionRequested
    done=[]
    errors=[]
    offset=0
    if not undo:
        selection={f:pair[0] for f,pair in plans.items()}
        try:current=audit(api,selection,job.progress.emit,stop)
        except InterruptedError:return [],[]
        ready=eligible(selection,current,active(j.path))
    for i,(f,(files,token)) in enumerate(plans.items(),1):
        if stop():break
        job.progress.emit(f'{i} / {len(plans)} · {f.name}')
        def progress(n):job.completed.emit(offset+n)
        try:
            if undo:
                require(active(j.path).get(f,(None,))[0]==token,'План отката изменился')
                restore(j,data,f,progress)
            else:
                require(f in ready,'Изменились данные Jellyfin или журнала')
                move(j,data,f,files,token,progress,batch=tag)
            done.append(f)
        except (ValueError,OSError,sqlite3.Error) as exc:
            errors.append(f'{f.name} · {exc}')
            if undo or active(j.path).get(f,(None,None))[1]=='pending':break
        offset+=len(files)
        job.completed.emit(offset)
    return done,errors
