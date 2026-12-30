import os,json,sqlite3
from pathlib import Path
from contextlib import closing
from core import windows_scan_path

def signature(path):
    st=os.stat(windows_scan_path(str(path)) if os.name=='nt' else path,follow_symlinks=False)
    return str((st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns))

class Cache:
    def __init__(self,folder):
        self.path=Path(folder)/'media.sqlite3'
        with closing(sqlite3.connect(self.path)) as db:
            db.execute('CREATE TABLE IF NOT EXISTS media(path TEXT PRIMARY KEY, sig TEXT, data TEXT)')
            db.execute('CREATE TABLE IF NOT EXISTS muted(path TEXT PRIMARY KEY, sig TEXT, number TEXT, reason TEXT)')

    def read(self,path,probe,force=False):
        try:sig=signature(path)
        except OSError as exc:return {'error':str(exc)}
        with closing(sqlite3.connect(self.path)) as db,db:
            if not force:
                row=db.execute('SELECT data FROM media WHERE path=? AND sig=?',(path,sig)).fetchone()
                if row:
                    try:return json.loads(row[0])
                    except ValueError:pass
            result=probe(path)
            if signature(path)!=sig:return {'error':'Файл изменился во время чтения'}
            if result.get('seconds'):
                db.execute('INSERT OR REPLACE INTO media VALUES(?,?,?)',(path,sig,json.dumps(result)))
            else:db.execute('DELETE FROM media WHERE path=?',(path,))
            return result

    def change(self,path,number,reason,mute):
        with closing(sqlite3.connect(self.path)) as db,db:
            if mute:db.execute('INSERT OR REPLACE INTO muted VALUES(?,?,?,?)',(path,signature(path),number,reason))
            else:db.execute('DELETE FROM muted WHERE path=?',(path,))

    def restore(self,r):
        with closing(sqlite3.connect(self.path)) as db:
            rows=list(db.execute('SELECT path,sig,data FROM media'))
            ignored=list(db.execute('SELECT path,sig,number,reason FROM muted'))
        known={str(Path(e.src)/e.rel) for e in r.items}-getattr(r,'cached',set())
        for path,sig,data in rows:
            try:
                if path in known and signature(path)==sig:r.media[path]=json.loads(data)
            except (OSError,ValueError):pass
        r.muted={}
        for path,sig,num,reason in ignored:
            try:
                if path in known and signature(path)==sig:r.muted[path]=(num,reason)
            except OSError:pass
