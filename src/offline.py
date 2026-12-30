"""Rebuild the last review from profile data only. No live readiness flags."""
import json,sqlite3
from contextlib import closing
from pathlib import Path
from catalog import Snapshot,norm
from review import Review
from history import file_key
from collection_data import Episodes
import watch,qbt

def save_snapshot(w):
    s=w.snapshot
    def clean(item):
        keys=('Id','ServerId','Name','OriginalTitle','IndexNumber','IndexNumberEnd','ParentIndexNumber','ProductionYear')
        out={k:item[k] for k in keys if k in item}
        out['ProviderIds']={'Tmdb':(item.get('ProviderIds') or {}).get('Tmdb')}
        fields=('Type','Height','Width','IsInterlaced','IsAttachedPic','Title','Language','Codec','Channels')
        out['MediaStreams']=[{k:m[k] for k in fields if k in m} for m in item.get('MediaStreams') or []]
        return out
    watch.write(w.history.path,'serverReview',dict(port=s.port,roots=sorted(s.roots),
        shows={p:clean(i) for p,i in s.shows.items()},episodes={p:clean(i) for p,i in s.episodes.items()},
        time=s.time,failed=s.failed))

def save_expected(w):
    watch.write(w.history.path,'expected',{k:[{str(n):sorted(nums) for n,nums in series.items()},
        getattr(series,'status','')] for k,series in w.expected.items()})

def restore(w):
    path=w.history.path
    ignored=w.history.ignored()
    index=watch.Inventory(path,w.data,ignored,set())
    if any(len(uid)!=2 or not all(type(v)==int for v in uid) for rows in index.old.values() for _,uid in rows):
        raise ValueError('Неполный снимок')
    review=Review()
    result=review.scan(w.data,ignored=ignored,walk=index.walk)
    review.cached=index.cached
    known={str(Path(e.src)/e.rel):str(tuple(e.uid))[:-1]+',' for e in review.items}
    media=path.parent/'media.sqlite3'
    if media.exists():
        with closing(sqlite3.connect(media)) as db:
            for p,sig,data in db.execute('SELECT path,sig,data FROM media'):
                if p in known and sig.startswith(known[p]):review.media[p]=json.loads(data)
            for p,sig,num,why in db.execute('SELECT path,sig,number,reason FROM muted'):
                if p in known and sig.startswith(known[p]):review.muted[p]=(num,why)
    w.history.record(review,w.data,False)
    with closing(sqlite3.connect(path)) as db:
        pending=set(db.execute('SELECT src,rel,uid FROM inbox')) if db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='inbox'").fetchone() else set()
    for e in review.items:
        e.pending=file_key(e) in pending
        e.armed=e.stable=False
    if w.ui.value('qbEnabled',False,type=bool):
        review.qb=qbt.Statuses()
        review.qb_error='Очередь из снимка. Готовность раздач требует повторной проверки.'
        for p,h in watch.read(path,'queueGroups',{}).items():
            for e in review.items:
                if e.pending and norm(Path(e.src)/e.rel)==p:
                    review.qb.keys_by_path[p]=(e.group,h)
                    break
    s=watch.read(path,'serverReview',{})
    snap=None
    if s and s['port']==w.ui.value('serverPort',8096,type=int):
        snap=Snapshot(shows=s['shows'],episodes=s['episodes'],roots=set(s['roots']),time=s['time'],failed=s['failed'])
        snap.port=s['port']
        snap.offline=True
    expected={}
    for k,(rows,status) in watch.read(path,'expected',{}).items():
        series=Episodes({int(n):set(v) for n,v in rows.items()})
        series.status=status
        series.complete=False
        expected[k]=series
    w.result,w.review,w.snapshot,w.expected=result,review,snap,expected
    w.from_cache=True
    w.last_scan=index.stamp

def remember_groups(w):
    mapping=getattr(getattr(w.review,'qb',None),'keys_by_path',{})
    groups={}
    for e in w.review.items:
        if not getattr(e,'pending',False):continue
        p=norm(Path(e.src)/e.rel)
        bucket=mapping.get(p)
        if bucket and bucket!=e.group:groups[p]=bucket[1]
    watch.write(w.history.path,'queueGroups',groups)
