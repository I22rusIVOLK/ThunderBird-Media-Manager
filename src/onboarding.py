"""Local Jellyfin setup. Only owned, verified temporary links can be removed."""
import os,re,uuid,json,http.client
from pathlib import Path
from urllib.parse import urlencode
from collections import defaultdict
import simple as s,watch,versions,movies,completion
from catalog import norm,Client
from linkops import native,require,chain,stamp,checked

PENDING='wizard/session'
TYPES={s.TV:'tvshows',s.SHOW:'tvshows',s.FILM:'movies',s.CARTOON:'movies'}

class Server(Client):
    def send(self,method,route,params,body=None):
        c=http.client.HTTPConnection('127.0.0.1',self.port,timeout=30)
        try:
            c.request(method,'/'+route+'?'+urlencode(params,doseq=True),
                      json.dumps(body).encode() if body is not None else None,
                      {'Authorization':self.auth,'Content-Type':'application/json'})
            response=c.getresponse()
            require(response.status in (200,201,204),f'Jellyfin · HTTP {response.status} · {route}')
        finally:c.close()

def discover(port):
    for p in dict.fromkeys((port,8096)):
        try:
            c=http.client.HTTPConnection('127.0.0.1',p,timeout=2)
            try:
                c.request('GET','/System/Info/Public')
                data=json.loads(c.getresponse().read(65536))
                if data.get('Id') and 'jellyfin' in str(data.get('ProductName','')).lower():
                    return p,data.get('ServerName','Jellyfin'),data['Id']
            finally:c.close()
        except (ValueError,OSError,http.client.HTTPException,AttributeError):pass
    raise ValueError('Локальный Jellyfin не найден. Запустите сервер и проверьте порт.')

def identity(api):
    info=api.get('System/Info')
    require(info.get('Id'),'Сервер не сообщил идентификатор.')
    return info['Id']

def libraries(api):
    return api.get('Library/VirtualFolders')

def overlap(p,q):
    return completion.below(norm(p),norm(q)) or completion.below(norm(q),norm(p))

def check(libs,name,path,kind):
    hits=[l for l in libs if l['Name'].casefold()==name.casefold() or
          any(overlap(p,path) for p in l.get('Locations',[]))]
    if not hits:return None
    item=hits[0]
    require(len(hits)==1 and item['Name']==name and list(map(norm,item.get('Locations',[])))==[norm(path)]
            and str(item.get('CollectionType','')).lower()==kind,
            'Конфликт имени, пути или типа медиатеки · '+name+'. Настройки не заменены.')
    return item

def setup(api,entries,scan,only_new=False):
    libs=libraries(api)
    existing=[check(libs,*entry) for entry in entries]
    if only_new:require(not any(existing),'Временная медиатека уже существует.')
    created=[]
    for (name,path,kind),item in zip(entries,existing):
        chain(path)
        if item:continue
        require(not check(libraries(api),name,path,kind),'Список медиатек изменился.')
        opts=dict(PreferredMetadataLanguage='ru',MetadataCountryCode='RU',EnableTrickplay=False,
                  EnableChapterImageExtraction=False,EnableRealTimeMonitor=not only_new,
                  SaveLocalMetadata=False,EnableEmbeddedTitles=False)
        api.send('POST','Library/VirtualFolders',dict(name=name,collectionType=kind,paths=[str(path)],refreshLibrary='false'),
                 dict(LibraryOptions=opts))
        created.append(name)
    if scan:
        current=libraries(api)
        for name,path,kind in entries:
            item=check(current,name,path,kind)
            key=(item or {}).get('ItemId') or ''
            require(re.fullmatch('[a-fA-F0-9-]+',key),'Пока нет идентификатора · '+name+'. Повторите запуск индексации позже.')
            api.send('POST',f'Items/{key}/Refresh',dict(recursive='true',metadataRefreshMode='Default',imageRefreshMode='Default',replaceAllMetadata='false',replaceAllImages='false'))
    return created

def final_entries(source,folders=()):
    targets,_=s.routes(source,folders)
    return [(k,targets[k],TYPES[k]) for k in s.KINDS]

def probe(source):
    base,out=s.roots(source)
    require(chain(base).st_dev==chain(out.parent).st_dev,'Разные тома')
    token=uuid.uuid4().hex
    p=out.parent/('TB-'+token+'.tmp')
    q=p.with_suffix('.link')
    with open(native(p),'xb') as f:f.write(b'TB')
    try:
        ident=stamp(p)
        os.link(native(p),native(q))
        try:require(stamp(q)==ident,'Ссылки недоступны')
        finally:
            if stamp(q)==ident:os.unlink(native(q))
    finally:
        if 'ident' in locals() and stamp(p)==ident:os.unlink(native(p))
    return True

def candidates(data):
    groups=defaultdict(list)
    for r in data:
        if r['note'] not in ('','Выберите версию') or r['why']=='Вручную':continue
        serial=r['kind'] in (s.SHOW,s.TV)
        if r['why']=='Jellyfin' and (not r['note'] or serial):continue
        if not s.safe_name(r['title']) or (serial and not s.review.parse(r['num'])):continue
        path=Path(r['rel'])
        group=path.parent
        if re.fullmatch(r'(?i)(?:season|сезон|s)[ ._-]*\d+',group.name):group=group.parent
        groups[serial,r['title'],str(group) if serial else ''].append(r)
    return groups

def plan(source,data,server,port):
    base,out=s.roots(source)
    token='TB-'+uuid.uuid4().hex
    links=[]
    folders={}
    for (serial,title,_),rows in candidates(data).items():
        kind='tvshows' if serial else 'movies'
        folders[kind]=token+'-'+kind
        for i,r in enumerate(rows[:1] if serial else rows):
            name=title+(' '+r['num'] if serial else (f' - TB{i+1}' if len(rows)>1 else ''))
            path=Path(kind)/title
            if serial:path=path/('Season %02d'%s.review.parse(r['num'])[0])
            dst=path/(name+Path(r['rel']).suffix)
            links.append(dict(dst=str(dst),src=r['rel'],sig=r['sig'],serial=serial,
                              members=[[v['rel'],v['sig']] for v in (rows if serial else [r])]))
    require(links,'Нет подходящих видео. Проверьте разделы и номера серий.')
    require(len({norm(x['dst']) for x in links})==len(links),'Совпадают названия сериалов. Уточните их перед запуском.')
    return dict(token=token,source=str(base),server=server,port=port,links=links,folders=folders)

def paths(session):
    base,out=s.roots(session['source'])
    tag=session['token']
    require(re.fullmatch('TB-[a-f0-9]{32}',tag),'Некорректный номер операции')
    root=out.parent/tag
    require(root!=base,'Конфликт источника')
    entries=[]
    for kind,name in session['folders'].items():
        require(kind in ('movies','tvshows') and name==tag+'-'+kind,'Неверная медиатека')
        entries.append((name,root/kind,kind))
    return base,root,entries

def pair(base,root,x):
    a,b=base/x['src'],root/x['dst']
    require(base in a.parents and root in b.parents and '..' not in a.parts+b.parts
            and all(s.safe_name(v) for v in b.relative_to(root).parts)
            and a.suffix==b.suffix and a.suffix.lower()[1:] in s.core.DEFAULT['extensions'].split(),'Неверный путь')
    return a,b

def stage(api,db,session,cfg,job):
    base,root,entries=paths(session)
    require(identity(api)==session['server'] and not watch.read(db,PENDING,None),'Проверьте сервер и предыдущую операцию')
    libs=libraries(api)
    require(not any(overlap(root,p) for l in libs for p in l.get('Locations',[])),'Временная папка внутри медиатеки')
    for e in entries:require(not check(libs,*e),'Имя уже занято')
    blocked=movies.active(cfg)
    chain(root.parent)
    for x in session['links']:
        a,b=pair(base,root,x)
        require(not any(completion.below(norm(a),p) for p in blocked),'Дождитесь загрузки · '+str(a))
        require(stamp(a)==tuple(x['sig']),'Изменился файл · '+str(a))
    os.mkdir(native(root))
    session['rootid']=list(directory_id(root))
    watch.write(db,PENDING,session)
    for i,x in enumerate(session['links'],1):
        a,b=pair(base,root,x)
        for p in reversed(b.parents):
            if root in p.parents:
                chain(p.parent)
                try:os.mkdir(native(p))
                except FileExistsError:pass
                chain(p)
        require(stamp(a)==tuple(x['sig']),'Источник изменился')
        os.link(native(a),native(b))
        require(stamp(b)==stamp(a),'Ссылка изменилась')
        job.completed.emit(i)
    setup(api,entries,True,True)
    return True

def directory_id(root):
    st=chain(root)
    require(st.st_ino,'Нет идентификатора папки')
    return st.st_dev,st.st_ino

def collect(api,session,job):
    base,root,entries=paths(session)
    require(identity(api)==session['server'],'Другой сервер Jellyfin')
    libs=libraries(api)
    cards=defaultdict(list)
    for name,p,kind in entries:
        item=check(libs,name,p,kind)
        require(item and item.get('ItemId'),'Дождитесь индексации · '+name)
        series=kind=='tvshows'
        for card in api.items('Series' if series else 'Movie',job.progress.emit,job.isInterruptionRequested,
                              parent=item['ItemId'],light=True,fields='Path,Genres,MediaSources,MediaStreams'):
            sources=[card] if series else card.get('MediaSources') or [card]
            for src in sources:
                path=src.get('Path') or (card.get('Path') if len(sources)==1 else None)
                if path:cards[norm(path)].append((card,versions.metadata(src)['video']))
    results={}
    for x in session['links']:
        a,b=pair(base,root,x)
        hits=cards.get(norm(b.parent.parent if x['serial'] else b),[])
        if len(hits)!=1:continue
        c,rate=hits[0]
        if not c.get('Genres') or not c.get('Name'):continue
        title=c['Name']
        year=c.get('ProductionYear')
        if year and not title.endswith(f' ({year})'):title+=f' ({year})'
        title=movies.link_title(title) or title
        if not s.safe_name(title):continue
        animated=s.cartoons.classify(dict(genres=c['Genres']))==1
        kind=(s.SHOW if animated else s.TV) if x['serial'] else (s.CARTOON if animated else s.FILM)
        for rel,sig in x['members']:results[rel]=[sig,title,kind,rate]
    return results

def enrich(rows,results):
    groups=defaultdict(list)
    for r in rows:
        hit=results.get(r['rel'])
        r.pop('rate',None)
        if hit and hit[0]==r['sig'] and r['why']!='Вручную' and r['kind']!=s.SKIP:
            r.update(title=hit[1],kind=hit[2],why='Jellyfin',rate=hit[3])
        if r['kind'] in (s.FILM,s.CARTOON) and not r['warning']:groups[r['kind'],r['title'].casefold()].append(r)
    for group in groups.values():
        if len(group)<2 or not all(r.get('rate') and r['why']=='Jellyfin' for r in group):continue
        high=max(r['rate'] for r in group)
        if sum(r['rate']==high for r in group)!=1:continue
        for r in group:
            r['why']=f"{r['rate']/1000:.0f} кбит/с"
            if r['rate']<high:r['kind']=s.SKIP

def cleanup(api,db,session):
    base,root,entries=paths(session)
    require(identity(api)==session['server'] and watch.read(db,PENDING,None)==session,'Сеанс изменился')
    require(list(directory_id(root))==session['rootid'],'Временная папка изменилась')
    dirs=set()
    pairs=[]
    for x in session['links']:
        a,b=pair(base,root,x)
        dirs.update(p for p in b.parents if root in p.parents)
        try:checked(b)
        except FileNotFoundError:continue
        require(stamp(b)==stamp(a)==tuple(x['sig']) and checked(b).st_nlink>=2,'Проверьте ссылку · '+str(b))
        pairs.append((a,b,tuple(x['sig'])))
    for name,p,kind in entries:
        if check(libraries(api),name,p,kind):
            api.send('DELETE','Library/VirtualFolders',dict(name=name,refreshLibrary='false'))
            require(not check(libraries(api),name,p,kind),'Медиатека ещё подключена. Повторите завершение позже.')
    for a,b,sig in pairs:
        require(stamp(b)==stamp(a)==sig and checked(b).st_nlink>=2,'Ссылка изменилась')
        os.unlink(native(b))
    for p in sorted(dirs,key=lambda p:-len(p.parts)):
        try:chain(p);os.rmdir(native(p))
        except FileNotFoundError:pass
    os.rmdir(native(root))
    watch.write(db,PENDING,None)
    return True

def retry(api,session):
    base,root,entries=paths(session)
    require(identity(api)==session['server'] and list(directory_id(root))==session['rootid'],'Проверьте сервер и временную папку')
    for x in session['links']:
        a,b=pair(base,root,x)
        require(stamp(a)==stamp(b)==tuple(x['sig']),'Не все ссылки готовы. Отмените операцию.')
    setup(api,entries,True)
    return True

def refresh_import(api,sections):
    """Refresh existing libraries by path, without changing their settings."""
    current=libraries(api)
    sent=set()
    messages=[]
    for kind,path in sections.items():
        matches=[lib for lib in current if any(
            completion.below(norm(path),norm(root)) for root in lib.get('Locations') or [] if root)]
        if len(matches)!=1:
            messages.append(f'{kind} — проверьте привязку папки {path} в Jellyfin.')
            continue
        lib=matches[0]
        key=lib.get('ItemId') or ''
        name=lib.get('Name') or kind
        if str(lib.get('CollectionType','')).lower()!=TYPES[kind] or not re.fullmatch('[a-fA-F0-9-]+',key):
            messages.append(f'{name} — проверьте тип и идентификатор медиатеки.')
            continue
        if key in sent:continue
        sent.add(key)
        try:
            api.send('POST',f'Items/{key}/Refresh',dict(recursive='true',metadataRefreshMode='Default',
                imageRefreshMode='Default',replaceAllMetadata='false',replaceAllImages='false'))
        except (OSError,ValueError,http.client.HTTPException) as exc:
            messages.append(f'{name} — запрос не выполнен. {exc}')
        else:messages.append(f'{name} — запрос на сканирование отправлен.')
    return messages
