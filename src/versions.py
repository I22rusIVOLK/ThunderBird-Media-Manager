"""Movie versions. Ranking is by one explicit bitrate field at a time."""
from collections import defaultdict
import re,json
from catalog import norm

DUP='Возможный дубль'
SKIP='Другая версия выбрана'

def groups(rows):
    by=defaultdict(list)
    for e in rows:
        if e.category in ('Фильмы','Мультфильмы') and e.relative.parts:
            by[norm(e.dst.parent)].append(e)
    return {folder:sorted(items,key=lambda e:e.key) for folder,items in by.items() if len(items)>1}

def key(rows):
    return json.dumps([norm(rows[0].dst.parent),sorted(x.key for x in rows)],ensure_ascii=False)

def available(rows):
    return all(x.note==DUP and not getattr(x,'shared_elsewhere',False) for x in rows)

def selection(rows,choices):
    if not available(rows):return []
    ids=choices.get(key(rows),[])
    selected=[x for x in rows if x.key in ids]
    if len(selected)!=len(ids) or len({x.uid for x in selected})!=len(selected):return []
    return selected

def resolve(rows,choices):
    """Only unblock the exact set of sources reviewed by the user."""
    for batch in groups(rows).values():
        selected=selection(batch,choices)
        if not selected:continue
        for e in batch:e.note=SKIP
        for i,e in enumerate(selected,1):
            e.note=''
            if len(selected)>1:
                e.relative=e.relative.with_name(f'{e.relative.parent.name} - Версия {i:02}{e.src.suffix.lower()}')
                e.version=True
                if len(e.relative.name.encode('utf-16-le'))>510:e.note='Слишком длинное имя'

def num(value):
    try:return max(int(value),0)
    except (ValueError,TypeError,OverflowError):return 0

def metadata(source):
    streams=source.get('MediaStreams') or []
    video=next((x for x in streams if x.get('Type')=='Video' and not x.get('IsAttachedPic')), {})
    size=num(source.get('Size'))
    seconds=num(source.get('RunTimeTicks'))/10000000
    total=num(source.get('Bitrate')) or (round(size*8/seconds) if seconds else 0)
    audio=[' '.join(str(v) for v in (x.get('Language') or 'und',x.get('Codec'),x.get('Channels'),x.get('Title')) if v)
        for x in streams if x.get('Type')=='Audio']
    resolution=f"{video['Width']}×{video['Height']}" if video.get('Width') and video.get('Height') else ''
    return dict(video=num(video.get('BitRate')),total=total,seconds=seconds,bytes=size,
                codec=video.get('Codec') or '',resolution=resolution,audio=audio,origin='Jellyfin')

def fetch(api,rows,job):
    ids=sorted({x.server_id for x in rows if re.fullmatch('[a-fA-F0-9-]+',getattr(x,'server_id',''))})
    if not ids:raise ValueError('Сначала обновите жанры в разделе «Мультфильмы».')
    matches=defaultdict(list)
    for i in range(0,len(ids),8):
        if job.isInterruptionRequested():return {}
        part=ids[i:i+8]
        result=api.get('Items',Ids=','.join(part),Fields='Path,MediaSources,MediaStreams',
                       IncludeItemTypes='Movie',Recursive='true',EnableImages='false',EnableUserData='false')
        for item in result['Items']:
            if item.get('Id') not in part:continue
            sources=item.get('MediaSources') or []
            if not sources:sources=[item]
            for source in sources:
                path=source.get('Path') or (item.get('Path') if len(sources)==1 else None)
                if not path:continue
                data=dict(source)
                if item.get('Path') and norm(item['Path'])==norm(path):
                    for field in ('MediaStreams','RunTimeTicks','Size'):
                        if not data.get(field):data[field]=item.get(field)
                matches[item['Id'],norm(path)].append(metadata(data))
        job.progress.emit(f'Jellyfin · {i+len(part)} из {len(ids)}')
    out={}
    for e in rows:
        found=matches[getattr(e,'server_id',''),norm(e.src)]
        if len(found)==1:out[e.key]=found[0]
    return out

def best(batch,stats,field):
    if not available(batch) or len({e.uid for e in batch})!=len(batch):return None
    rates=[num(stats.get(e.key,{}).get(field)) for e in batch]
    if not all(rates) or rates.count(max(rates))!=1:return None
    return batch[rates.index(max(rates))]

def rate(n):
    if not n:return '—'
    return f'{n/1000:.3f}'.rstrip('0').rstrip('.').replace('.',',')

def probe(exe,rows,job):
    import diagnostics
    from linkops import stamp
    out={}
    for i,e in enumerate(rows):
        if job.isInterruptionRequested():break
        job.progress.emit(f'FFprobe · {i+1} из {len(rows)}')
        before=stamp(e.src)
        if before[:2]!=e.uid:raise ValueError('Файл заменён. Обновите список.')
        data=diagnostics.probe(exe,str(e.src))
        if data.get('error'):raise ValueError(data['error'])
        if stamp(e.src)!=before:raise ValueError('Файл изменился во время проверки.')
        data['origin']='FFprobe'
        out[e.key]=data
    return out
