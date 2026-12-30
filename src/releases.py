"""Release notifications and film sets. All media information comes from APIs."""
from datetime import date
from collections import defaultdict
import json,re,time,http.client
from linkops import require
import watch,onboarding

def tmdb(token,stop):
    require(re.fullmatch('[a-zA-Z0-9._~-]{12,2048}',token or ''),'Нужен TMDB API Read Access Token.')
    def read(route):
        if stop():raise InterruptedError()
        c=http.client.HTTPSConnection('api.themoviedb.org',timeout=10)
        try:
            c.request('GET','/3/'+route+'?language=ru-RU',headers={'Authorization':'Bearer '+token})
            res=c.getresponse()
            if res.status==401:raise ValueError('TMDB · HTTP 401. Введите длинный API Read Access Token целиком без слова Bearer.')
            if res.status==404:return {}
            require(res.status==200,f'TMDB · HTTP {res.status}')
            return json.loads(res.read(6000000))
        finally:c.close()
    return read

def tid(item):
    value=str((item.get('ProviderIds') or {}).get('Tmdb') or '')
    return value if re.fullmatch('[1-9][0-9]{0,11}',value) else ''

def jelly(api,kind,job,**kw):
    return api.items(kind,job.progress.emit,job.isInterruptionRequested,light=True,fields='ProviderIds,Path',**kw)

def local_series(api,job,blocked):
    ids={}
    local={}
    for row in jelly(api,'Series',job):
        key=tid(row)
        if not key or key in blocked or not row.get('Path') or temporary(row):continue
        ids[row['Id']]=key
        local.setdefault(key,dict(name=row['Name'],owned=defaultdict(set)))
    for row in jelly(api,'Episode',job):
        key=ids.get(row.get('SeriesId'))
        if not key or not row.get('Path') or row.get('LocationType')=='Virtual':continue
        n=row.get('ParentIndexNumber')
        a=row.get('IndexNumber')
        b=row.get('IndexNumberEnd') or a
        if type(n)==type(a)==type(b)==int and n>0 and 0<a<=b<=a+50:
            local[key]['owned'][n].update(range(a,b+1))
    return {k:v for k,v in local.items() if v['owned']}

def temporary(row):
    return re.search(r'(?i)(?:^|[\\/])TB-[0-9a-f]{32}[\\/]',row.get('Path') or '')

def complete(season,details,today,later=False):
    count=season.get('episode_count')
    n=season['season_number']
    eps=details.get('episodes') or []
    if type(count)!=int or count<2 or len(eps)!=count or details.get('season_number')!=n:return
    try:
        by={e['episode_number']:e for e in eps if e.get('season_number')==n}
        if set(by)!=set(range(1,count+1)):return
        days=[date.fromisoformat(x['air_date']) for x in eps]
    except (ValueError,TypeError,KeyError):return
    if max(days)>=today or by[count].get('episode_type')=='mid_season':return
    if by[count].get('episode_type')!='finale' and not later:return
    if by[count]['air_date']!=max(days).isoformat():return
    return max(days).isoformat()

def poll(api,get,db,job,today=None,force=False):
    today=today or date.today()
    sid=onboarding.identity(api)
    store='seasons/'+sid
    state=watch.read(db,store,{})
    rules=watch.read(db,'rules',{})
    blocked={str(x.get('tmdb')) for x in rules.values() if x.get('mode')==2 or x.get('status')=='Архив'}
    local=local_series(api,job,blocked)
    for k in set(state)-set(local):state.pop(k)
    for i,(k,row) in enumerate(local.items(),1):
        if job.isInterruptionRequested():raise InterruptedError()
        job.progress.emit(f'Сериалы · {i} из {len(local)}')
        old=state.get(k,{})
        owned=row['owned']
        news={n:v for n,v in old.get('news',{}).items() if not set(range(1,v['count']+1))<=owned.get(int(n),set())}
        if old.get('closed') or (not force and old.get('checked')==today.isoformat()):
            old['news']=news
            continue
        info=get('tv/'+k)
        status=info.get('status')
        ended=status in ('Ended','Canceled')
        if not ended and status not in ('Returning Series','In Production'):continue
        seasons=[v for v in info['seasons'] if v['season_number']>0]
        if not seasons:continue
        first=old.get('since',today.isoformat())
        for v in seasons:
            n=v['season_number']
            if not old or n<max(2,old.get('floor',max(owned))) or str(n) in news:continue
            if not v.get('air_date') or v['air_date']>=today.isoformat() or not v.get('episode_count'):continue
            if set(range(1,v['episode_count']+1))<=owned.get(n,set()):continue
            later=any(m['season_number']>n and m.get('air_date') and m['air_date']<today.isoformat() for m in seasons)
            finish=complete(v,get(f'tv/{k}/season/{n}'),today,later)
            if finish and finish>=first:
                news[str(n)]=dict(count=v['episode_count'],date=finish)
        state[k]=dict(name=row['name'],news=news,since=first,checked=today.isoformat(),
                      floor=old.get('floor',max(owned)),closed=ended and (not old or all(
                      v.get('air_date') and v['air_date']<today.isoformat() and
                      (v['season_number']<max(2,old['floor']) or str(v['season_number']) in news or
                       set(range(1,v['episode_count']+1))<=owned.get(v['season_number'],set())) for v in seasons)))
    watch.write(db,store,state)
    return sid,len(local)

def notices(db,sid):
    seen=set(watch.read(db,'seenSeason/'+sid,[]))
    events=[]
    for k,row in watch.read(db,'seasons/'+sid,{}).items():
        for n,v in row['news'].items():
            id=k+'/'+n
            events.append((v['date'],row['name'],int(n),v['count'],id,id not in seen))
    return sorted(events,reverse=True)

def movies(api,job):
    ids=defaultdict(list)
    for item in jelly(api,'Movie',job):
        k=tid(item)
        if k and not temporary(item) and item.get('Path'):ids[k].append(item['Id'])
    return ids

def sets(api,get,db,job):
    sid=onboarding.identity(api)
    films=movies(api,job)
    key='filmGroup/'+sid
    cache=watch.read(db,key,{})
    groups=defaultdict(dict)
    try:
        for i,k in enumerate(films,1):
            if job.isInterruptionRequested():raise InterruptedError()
            job.progress.emit(f'Фильмы · {i} из {len(films)}')
            if k not in cache or time.time()-cache[k][0]>30*86400:
                data=get('movie/'+k)
                group=str((data.get('belongs_to_collection') or {}).get('id') or '')
                cache[k]=[time.time(),group]
                if i%25==0:watch.write(db,key,cache)
            group=cache[k][1]
            if re.fullmatch('[1-9][0-9]{0,11}',group):groups[group][k]=films[k]
    finally:watch.write(db,key,cache)
    result=[]
    for i,(k,items) in enumerate(groups.items(),1):
        job.progress.emit(f'Коллекции · {i} из {len(groups)}')
        data=get('collection/'+k)
        if str(data.get('id'))!=k or not data.get('name'):continue
        parts={str(r['id']):r for r in data['parts'] if r.get('id')}
        existing=sorted(set(items)&set(parts))
        if not existing:continue
        missing=[r.get('title') or r.get('original_title') or id for id,r in parts.items()
                 if id not in films and r.get('release_date') and r['release_date']<=date.today().isoformat()]
        result.append(dict(group=k,name=data['name'],ids={id:items[id] for id in existing},missing=missing))
    return sid,sorted(result,key=lambda r:r['name'].casefold())

def publish(api,sid,groups,job,existing_only=False):
    require(onboarding.identity(api)==sid,'Проверьте сервер Jellyfin')
    films=movies(api,job)
    boxes=list(jelly(api,'BoxSet',job))
    done=[]
    for group in groups:
        if job.isInterruptionRequested():break
        name=group['name']
        job.progress.emit('Коллекция · '+name)
        ids=group['ids']
        if len(ids)<2 or any(len(v)!=1 or films.get(k)!=v for k,v in ids.items()):
            done.append(name+' · проверьте версии')
            continue
        paths=[v[0] for v in ids.values()]
        require(all(re.fullmatch('[a-fA-F0-9-]{32,36}',p) for p in paths),'Неверный ID фильма')
        hits=[b for b in boxes if tid(b)==group['group'] or b['Name'].casefold()==name.casefold()]
        if not hits:
            if existing_only:continue
            api.send('POST','Collections',dict(name=name,ids=','.join(paths),isLocked='false'))
            boxes.append(dict(Name=name,Id='',ProviderIds={}))
            done.append(name+' · создана')
            continue
        box=hits[0]
        boxid=box['Id']
        if len(hits)!=1 or tid(box) not in ('',group['group']) or not re.fullmatch('[a-fA-F0-9-]{32,36}',boxid):
            done.append(name+' · конфликт')
            continue
        members={x['Id'] for x in jelly(api,'Movie',job,parent=boxid)}
        if not tid(box) and not members.intersection(paths):
            done.append(name+' · проверьте совпадение имени')
            continue
        missing=sorted(set(paths)-members)
        if missing:api.send('POST','Collections/'+boxid+'/Items',dict(ids=','.join(missing)))
        done.append(name+f' · добавлено {len(missing)}')
    return done

def maintain(api,get,db,job):
    """Update only previously approved, still identifiable sets."""
    sid=onboarding.identity(api)
    groups=watch.read(db,'approved/'+sid,[])
    if not groups:return []
    films=movies(api,job)
    selected=[]
    for group in groups:
        key=group['group']
        if not re.fullmatch('[1-9][0-9]{0,11}',key):continue
        remote=get('collection/'+key)
        if str(remote.get('id'))!=key:continue
        parts={str(x['id']) for x in remote['parts']}
        ids={k:films[k] for k in parts if k in films and len(films[k])==1}
        if len(ids)>=2 and set(ids)&set(group['ids']):
            selected.append(dict(group,ids=ids))
    if not selected:return []
    return publish(api,sid,selected,job,existing_only=True)
