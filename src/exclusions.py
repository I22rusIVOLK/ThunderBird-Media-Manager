"""Reversible Jellyfin exclusions for verified mirrors of animated shows."""
import os,sqlite3,stat,re
from pathlib import Path
from contextlib import closing
from collections import defaultdict
from linkops import native,checked,chain,require,stamp
from movies import SHOW
from core import DEFAULT

def roots(data):
    for f in data['folders']:
        if not (f['on'] and f['kind']=='Сериалы' and f.get('dst')):continue
        old=Path(f['dst'])
        new=old.parent/SHOW
        if not old.is_absolute() or old==old.parent or old==new or '..' in old.parts:continue
        if any(a==b or a in b.parents or b in a.parents for a in (old,new)
               for g in data['folders'] for b in [Path(g['src'])]):continue
        yield old,new

def candidates(journal,data,only=None):
    records=journal.records()
    result=defaultdict(dict)
    for old,new in set(roots(data)):
        for r in records:
            dest=Path(r['dst'])
            if r['state']!='Создано' or new not in dest.parents:continue
            if len(dest.relative_to(new).parts)!=3 or '..' in dest.parts:continue
            if only is not None and dest.parent.parent not in only:continue
            folder=old/dest.parent.parent.name
            result[folder].setdefault(dest.relative_to(dest.parent.parent),r['sig'])
    from migration import active
    for folder in active(journal.path):result.pop(folder,None)
    return result

def verify(folder,expected):
    other=folder.parent.parent/SHOW/folder.name
    require(folder!=other and bool(expected),'Нет импорта')
    chain(folder)
    chain(other)
    found=set()
    for name in os.listdir(native(folder)):
        path=folder/name
        info=os.lstat(native(path))
        if stat.S_ISDIR(info.st_mode):
            checked(path,True)
            require(re.fullmatch(r'Season [0-9]+',name),'Дополнительная папка · '+name)
            for file in os.listdir(native(path)):
                item=path/file
                checked(item)
                if item.suffix.lower() in ('.nfo','.jpg','.png','.webp','.jpeg'):continue
                relative=item.relative_to(folder)
                require(relative in expected and item.suffix.lower()[1:] in DEFAULT['extensions'].split(),
                        'Нет подтверждённой пары · '+file)
                sig=stamp(item)
                require(str(sig)==expected[relative] and stamp(other/relative)==sig,'Ссылка изменилась · '+file)
                found.add(relative)
        else:
            checked(path)
            require(path.suffix.lower() in ('.nfo','.jpg','.png','.webp','.jpeg'),'Дополнительный файл · '+name)
    require(found==set(expected),'Состав серий изменился')
    for path in (other.parent,other,*(other/p for p in {r.parent for r in expected})):
        require(not os.path.lexists(native(path/'.ignore')),'Есть .ignore в мультсериалах')
    return len(found)

def connect(journal):
    db=sqlite3.connect(journal.path)
    db.execute('CREATE TABLE IF NOT EXISTS markers(folder TEXT PRIMARY KEY, identity TEXT)')
    return db

def owned(journal):
    with closing(connect(journal)) as db:
        return {Path(k):v for k,v in db.execute('SELECT folder,identity FROM markers')}

def signature(st):
    require(st.st_size==0 and st.st_ino and st.st_nlink==1,'Файл изменён')
    return str((st.st_dev,st.st_ino,st.st_mtime_ns,getattr(st,'st_birthtime_ns',st.st_ctime_ns)))

def inspect(journal,data,only=None,stop=lambda:False):
    saved=owned(journal)
    plans=candidates(journal,data,only)
    result=[]
    for folder in sorted(set(plans) | (set(saved) if only is None else set())):
        if stop():break
        expected=plans.get(folder,{})
        marker=folder/'.ignore'
        try:
            chain(folder)
            if folder in saved:
                require(signature(checked(marker))==saved[folder],'Файл .ignore изменён')
                result.append((folder,expected,'undo','Скрыт ThunderBird'))
            else:
                require(not os.path.lexists(native(marker)),'Уже есть сторонний .ignore')
                count=verify(folder,expected)
                result.append((folder,expected,'hide',f'Проверено серий · {count}'))
        except (ValueError,OSError) as exc:
            result.append((folder,expected,'skip',str(exc)))
    return result

def change(journal,items,action,stop=lambda:False):
    result=[]
    with closing(connect(journal)) as db:
        for folder,expected,mode,_ in items:
            if stop():break
            if mode!=action or mode not in ('hide','undo'):continue
            marker=folder/'.ignore'
            try:
                with db:
                    db.execute('BEGIN IMMEDIATE')
                    row=db.execute('SELECT identity FROM markers WHERE folder=?',(str(folder),)).fetchone()
                    if mode=='hide':
                        require(not row,'Уже зарегистрировано')
                        verify(folder,expected)
                        with open(native(marker),'xb'):pass
                        token=signature(checked(marker))
                        db.execute('INSERT INTO markers VALUES(?,?)',(str(folder),token))
                    else:
                        chain(folder)
                        require(row and row[0]==signature(checked(marker)),'Изменён или сторонний .ignore')
                        os.unlink(native(marker))
                        db.execute('DELETE FROM markers WHERE folder=?',(str(folder),))
                result.append((folder,True,'Скрыт' if mode=='hide' else 'Исключение снято'))
            except (ValueError,OSError,sqlite3.Error) as exc:
                result.append((folder,False,str(exc)))
    return result

def automatic(journal,data,receipts):
    paths={Path(dst).parent.parent for state,dst,_ in receipts if state=='Создано'
           and Path(dst).parent.parent.parent.name==SHOW}
    if not paths:return ''
    rows=inspect(journal,data,paths)
    results=change(journal,rows,'hide')
    done=sum(ok for _,ok,_ in results)
    return f' Автоисключение · создано {done} · уже скрыто {sum(r[2]=="undo" for r in rows)} · проверить {len(paths)-done-sum(r[2]=="undo" for r in rows)}.'
