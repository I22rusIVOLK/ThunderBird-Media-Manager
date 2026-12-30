"""Reversible episode label changes inside a single season directory."""
from pathlib import Path
from uuid import uuid4
from datetime import datetime
import os,sqlite3
from contextlib import closing
from dataclasses import dataclass
from linkops import native,require,stamp,checked,DEFAULT
from review import LINKED,parse,code,detect,named

@dataclass(frozen=True)
class Change:
    source:Path
    old:Path
    new:Path
    sig:str

def prepare(e,number):
    require(e.state==LINKED and e.target and e.dst,'Ссылка не найдена')
    a=parse(e.number)
    b=parse(number)
    require(a and b and a[0]==b[0] and a!=b,'Требуется новый номер в том же сезоне')
    old=Path(e.target)
    src=Path(e.src)/e.rel
    require(old.parent==Path(e.dst)/e.title/f'Season {a[0]:02}' and old.parent.parent.parent==Path(e.dst)
            and Path(e.dst) not in src.parents and Path(e.src) not in old.parents,'Проверьте папку назначения')
    require(old.stem.casefold()==(e.title+' '+code(*a)).casefold(),'Нестандартное имя ссылки. Проверьте вручную.')
    new=old.with_name(e.title+' '+code(*b)+old.suffix)
    sig=stamp(src)
    require(sig[:2]==e.uid,'Исходный файл заменён')
    change=Change(src,old,new,str(sig))
    check(change)
    return change

def check(c):
    require(c.old.parent==c.new.parent and c.source.parent!=c.old.parent and c.old!=c.new and
            c.old.suffix==c.new.suffix and c.old.suffix[1:].lower() in DEFAULT['extensions'].split(),'Неверное назначение')
    require(str(stamp(c.source))==c.sig==str(stamp(c.old)) and checked(c.old).st_nlink>=2,'Исходник или ссылка изменились')
    a,b,end=named(c.new)
    for name in os.listdir(native(c.old.parent)):
        other=Path(name)
        if name==c.old.name:continue
        if name.casefold()==c.new.name.casefold():raise ValueError('Имя уже занято')
        if other.suffix[1:].lower() not in DEFAULT['extensions'].split():continue
        n=named(other) or parse(detect(Path(c.old.parent.name)/other))
        require(not n or n[0]!=a or n[1]>end or n[2]<b,'Номер занят — '+name)

def move(c):
    check(c)
    if os.name=='nt':
        os.rename(native(c.old),native(c.new)) # Windows fails if target exists
    else:
        os.link(c.old,c.new)
        require(str(stamp(c.old))==c.sig==str(stamp(c.new)),'Изменение файла во время операции')
        os.unlink(c.old)
    require(str(stamp(c.new))==c.sig==str(stamp(c.source)),'Проверьте результат вручную')

def connect(journal):
    db=sqlite3.connect(journal.path)
    db.row_factory=sqlite3.Row
    db.execute('CREATE TABLE IF NOT EXISTS changes(id INTEGER PRIMARY KEY, old TEXT, parent_id INTEGER)')
    return db

def apply(journal,c):
    check(c)
    with closing(connect(journal)) as db:
        with db:
            prior=db.execute("SELECT id,state FROM links WHERE dst=? AND sig=? AND state IN ('Создано','Новый номер') ORDER BY id DESC LIMIT 1",(str(c.old),c.sig)).fetchone()
            require(not prior or prior['state']=='Создано','Сначала отмените предыдущее исправление в журнале.')
            rid=db.execute('INSERT INTO links VALUES(NULL,?,?,?,?,?,?,?)',(uuid4().hex,datetime.now().isoformat(timespec='seconds'),str(c.source),str(c.new),c.sig,'Начато','Было · '+str(c.old))).lastrowid
            db.execute('INSERT INTO changes VALUES(?,?,?)',(rid,str(c.old),prior['id'] if prior else None))
        try:move(c)
        except (ValueError,OSError) as exc:
            with db:db.execute("UPDATE links SET state='Проверить',note=note||? WHERE id=?",('\n'+str(exc),rid))
            raise
        with db:
            db.execute("UPDATE links SET state='Новый номер' WHERE id=?",(rid,))
            if prior:db.execute("UPDATE links SET state='Переименовано' WHERE id=?",(prior['id'],))
        return rid

def undo(journal,rid):
    with closing(connect(journal)) as db,db:
        db.execute('BEGIN IMMEDIATE')
        r=db.execute("SELECT * FROM links JOIN changes USING(id) WHERE id=? AND state='Новый номер'",(rid,)).fetchone()
        require(r,'Операция недоступна для отката')
        c=Change(Path(r['src']),Path(r['dst']),Path(r['old']),r['sig'])
        move(c)
        db.execute("UPDATE links SET state='Отменено',note=note||? WHERE id=?",('\nВозвращено '+datetime.now().isoformat(timespec='seconds'),rid))
        db.execute("UPDATE links SET state='Создано' WHERE id=? AND state='Переименовано'",(r['parent_id'],))
        return [('Отменено',str(c.new),'Возвращён прежний номер')]
