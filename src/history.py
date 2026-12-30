"""Local per-user scan history, separate from media and settings exports."""
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from review import LINKED, ERROR


def norm(path):
    return os.path.normcase(os.path.normpath(path))


def file_key(e):
    return norm(e.src),str(e.rel),str(e.uid)


def fields(e):
    return e.title,e.number,int(e.excluded)


class History:
    def __init__(self, path):
        self.path=path
        with closing(sqlite3.connect(path)) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS baseline(src TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS seen(src TEXT, rel TEXT, uid TEXT,
                    PRIMARY KEY(src,rel,uid));
                CREATE TABLE IF NOT EXISTS edits(src TEXT, rel TEXT, uid TEXT,
                    title TEXT, number TEXT, omitted INTEGER, PRIMARY KEY(src,rel,uid));
                CREATE TABLE IF NOT EXISTS ignored(path TEXT PRIMARY KEY);
            """)

    def ignored(self):
        with closing(sqlite3.connect(self.path)) as db:
            return [r[0] for r in db.execute('SELECT path FROM ignored ORDER BY path')]

    def exclude(self, paths, undo=False):
        query='DELETE FROM ignored WHERE path=?' if undo else 'INSERT OR IGNORE INTO ignored VALUES (?)'
        with closing(sqlite3.connect(self.path)) as db,db:
            db.executemany(query,[(str(p),) for p in paths])

    def record(self,review,data,complete,epoch=""):
        roots={norm(f['src']) for f in data['folders'] if f['on'] and f['kind'] in ('Сериалы','Мультсериалы')}
        with closing(sqlite3.connect(self.path)) as db,db:
            baseline={r[0] for r in db.execute('SELECT src FROM baseline')}
            seen=set(db.execute('SELECT * FROM seen'))
            edits={r[:3]:r[3:] for r in db.execute('SELECT * FROM edits')}
            review.initial=roots-baseline
            for e in review.items:
                k=file_key(e)
                e.new=bool(e.uid and k[0] in baseline and k not in seen)
                e.original=fields(e)
                if k in edits and e.state not in (LINKED,ERROR):
                    e.title,e.number,e.excluded=edits[k]
            review.refresh()
            if complete:
                from inbox import record
                record(db,review,roots,epoch)
                db.executemany('INSERT OR IGNORE INTO baseline VALUES (?)',[(r,) for r in roots])
                db.executemany('DELETE FROM seen WHERE src=?',[(r,) for r in roots])
                db.executemany('INSERT INTO seen VALUES (?,?,?)',[file_key(e) for e in review.items])

    def persist(self, changed):
        with closing(sqlite3.connect(self.path)) as db,db:
            for e in changed:
                if fields(e)==e.original:
                    db.execute('DELETE FROM edits WHERE src=? AND rel=? AND uid=?',file_key(e))
                else:
                    db.execute('INSERT OR REPLACE INTO edits VALUES (?,?,?,?,?,?)',file_key(e)+fields(e))

    def events(self,text=None):
        with closing(sqlite3.connect(self.path,timeout=1)) as db,db:
            db.execute('CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, message TEXT)')
            if text is not None:
                db.execute('INSERT INTO events(message) VALUES(?)',(text[:16384],))
                db.execute('DELETE FROM events WHERE id <= (SELECT max(id) FROM events)-1000')
                return
            return [r[0] for r in db.execute('SELECT message FROM events ORDER BY id DESC LIMIT 1000')]

    def completed(self,states):
        changes=[]
        if not states:return changes
        with closing(sqlite3.connect(self.path)) as db,db:
            db.execute('CREATE TABLE IF NOT EXISTS torrent_status(key TEXT PRIMARY KEY, ready INTEGER)')
            for token,(name,ready) in states.items():
                previous=db.execute('SELECT ready FROM torrent_status WHERE key=?',(token,)).fetchone()
                if previous==(0,) and ready:changes.append(name)
                db.execute('INSERT OR REPLACE INTO torrent_status VALUES(?,?)',(token,int(ready)))
        return changes
