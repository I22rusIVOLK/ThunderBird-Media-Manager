"""Local hard links. Each operation has a durable intent and a separate receipt."""
import os
import re
import stat
import sqlite3
from pathlib import Path
from dataclasses import dataclass
from datetime import datetime
from uuid import uuid4
from contextlib import closing
from core import windows_scan_path, DEFAULT
from review import READY, parse, detect, code

def native(p):
    return windows_scan_path(str(p)) if os.name=='nt' else str(p)

def require(ok,msg):
    if not ok: raise ValueError(msg)

def checked(p,folder=False):
    st=os.lstat(native(p))
    require(not getattr(st,'st_file_attributes',0)&1024 and
            (stat.S_ISDIR if folder else stat.S_ISREG)(st.st_mode),f'Неверный тип или перенаправление пути — {p}')
    return st

def chain(p):
    require(p.is_absolute() and '..' not in p.parts,'Небезопасный путь')
    for parent in reversed(p.parents):checked(parent,True)
    return checked(p,True)

def stamp(p):
    chain(p.parent)
    st=checked(p)
    require(st.st_ino and st.st_size,'Пустой файл или нет идентификатора')
    return (st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns)

@dataclass(frozen=True)
class Plan:
    src:Path
    dst:Path
    root:Path
    signature:tuple
    number:str
    rootid:tuple

def plan(e):
    require(e.state==READY,'Выберите только строки «Готово»')
    require(e.dst and e.target and parse(e.number),'Нет назначения или номера')
    require(e.title and e.title==e.title.strip() and not re.search(r'[<>:"/\\|?*\x00-\x1f]|\.$',e.title)
            and not re.match(r'(?i)^(con|prn|aux|nul|com\d|lpt\d)(\.|$)',e.title),'Недопустимое название папки')
    root=Path(e.dst)
    src=Path(e.src)/e.rel
    require(not e.rel.is_absolute() and '..' not in e.rel.parts and Path(e.src) in src.parents,'Неверный источник')
    require(root not in src.parents and Path(e.src) not in root.parents,'Пересечение папок')
    season=parse(e.number)[0]
    dst=root/e.title/f'Season {season:02}'/f'{e.title} {e.number}{src.suffix}'
    require(dst==Path(e.target) and src.suffix[1:].lower() in DEFAULT['extensions'].split(),'Проверьте назначение и расширение')
    sig=stamp(src)
    require(sig[:2]==e.uid,'Исходный файл заменён')
    d=chain(root)
    require(sig[0]==d.st_dev,'Для жёстких ссылок нужен один том')
    p=Plan(src,dst,root,sig,e.number,(d.st_dev,d.st_ino))
    verify(p)
    return p

def verify(p,create=False):
    if hasattr(p,"verify_media"):return p.verify_media(create)
    require(stamp(p.src)==p.signature,'Исходный файл изменился')
    d=chain(p.root)
    require((d.st_dev,d.st_ino)==p.rootid,'Папка назначения изменилась')
    for folder in (p.dst.parent.parent,p.dst.parent):
        if create:
            try:os.mkdir(native(folder))
            except FileExistsError:pass
        try:checked(folder,True)
        except FileNotFoundError:
            if not create:return
            raise
    a,b,c=parse(p.number)
    for name in os.listdir(native(p.dst.parent)):
        other=Path(name)
        if other.suffix[1:].lower() not in DEFAULT['extensions'].split():continue
        n=parse(detect(Path(p.dst.parent.name)/other))
        if name.casefold()==p.dst.name.casefold() or (n and n[0]==a and n[1]<=c and b<=n[2]):
            raise ValueError('Номер уже занят — '+name)

class Journal:
    def __init__(self,path):
        self.path=path
        with closing(sqlite3.connect(path)) as db:
            db.execute('CREATE TABLE IF NOT EXISTS links(id INTEGER PRIMARY KEY, batch TEXT, ts TEXT, src TEXT, dst TEXT, sig TEXT, state TEXT, note TEXT)')

    def records(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory=sqlite3.Row
            return list(db.execute('SELECT * FROM links ORDER BY id DESC'))

    def apply(self,plans,*,stop=None,progress=None):
        batch=uuid4().hex
        result=[]
        with closing(sqlite3.connect(self.path)) as db:
            moved=set()
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='routes'").fetchone():
                moved={Path(f) for (f,) in db.execute("SELECT folder FROM routes WHERE stage!='restored'")}
            previous=None
            for p in plans:
                # The preview keeps sibling versions contiguous.
                group=p.dst.parent if getattr(p,'siblings',()) else None
                if stop and stop() and (group is None or group!=previous):break
                previous=group
                with db:
                    rid=db.execute('INSERT INTO links VALUES(NULL,?,?,?,?,?,?,?)',
                        (batch,datetime.now().isoformat(timespec='seconds'),str(p.src),str(p.dst),str(p.signature),'Начато','')).lastrowid
                made=False
                try:
                    require(p.dst.parent.parent not in moved,'Мультсериал перенесён. Выберите назначение «Мультсериалы».')
                    verify(p,True)
                    os.link(native(p.src),native(p.dst))
                    made=True
                    require(stamp(p.dst)==p.signature==stamp(p.src),'Идентификаторы или свойства изменились')
                    state,note='Создано',''
                except (ValueError,OSError) as exc:
                    state,note=('Проверить' if made else 'Пропуск'),str(exc)
                with db:db.execute('UPDATE links SET state=?,note=? WHERE id=?',(state,note,rid))
                result.append((state,str(p.dst),note))
                if progress:progress(len(result))
        return result

    def undo(self,ids):
        result=[]
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory=sqlite3.Row
            protected=set()
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='markers'").fetchone():
                for (folder,) in db.execute('SELECT folder FROM markers'):
                    old=Path(folder)
                    protected.update((old,old.parent.parent/'Мультсериалы'/old.name))
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='routes'").fetchone():
                for (folder,) in db.execute("SELECT folder FROM routes WHERE stage!='restored'"):
                    old=Path(folder)
                    protected.update((old,old.parent.parent/'Мультсериалы'/old.name))
            for rid in ids:
                with db:
                    db.execute('BEGIN IMMEDIATE')
                    r=db.execute("SELECT * FROM links WHERE id=? AND state='Создано'",(rid,)).fetchone()
                    if not r:continue
                    src,dst=Path(r['src']),Path(r['dst'])
                    try:
                        require(dst.parent.parent not in protected,"Сначала отмените перенос или снимите исключение мультсериала")
                        require(src!=dst and str(stamp(src))==r['sig']==str(stamp(dst)) and checked(dst).st_nlink>=2,'Файл изменён или исходная ссылка отсутствует')
                        os.unlink(native(dst))
                        state,note='Отменено',datetime.now().isoformat(timespec='seconds')
                    except (OSError,ValueError) as exc:
                        state,note='Создано','Отказ в откате · '+str(exc)
                    db.execute('UPDATE links SET state=?,note=? WHERE id=?',(state,note,rid))
                    result.append((state,str(dst),note))
        return result
