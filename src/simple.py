"""One mixed source, cached preview, explicit hard-link import."""
from pathlib import Path
from collections import defaultdict, Counter
import os,re
import cartoons,core,review,movies,completion
from catalog import norm
from linkops import native,checked,chain,require,stamp
from movies import FILM,CARTOON,SHOW,MediaPlan,safe_name

TV='Сериалы'
KINDS=(FILM,TV,CARTOON,SHOW)
SKIP='Пропустить'
CACHE='simple/v1'

def roots(source):
    base=Path(source)
    dest=base.parent/'JellyfinMedia'
    require(base.is_absolute() and base!=base.parent and '..' not in base.parts,
            'Выберите папку с видео внутри диска.')
    require(not any(p.name.casefold()=='jellyfinmedia' for p in (base,*base.parents)),
            'Выберите исходную папку вне JellyfinMedia.')
    return base,dest

def overlaps(a,b):
    return a==b or a in b.parents or b in a.parents

def routes(source,folders=()):
    """Select section directories without touching the disk."""
    base,out=roots(source)
    matched=None
    for f in folders:
        src=Path(f['src'])
        if f['dst']:
            require(not overlaps(base,Path(f['dst'])),f"Выберите оригиналы. Папка ссылок уже подключена: {f['dst']}")
        if src==base or src in base.parents:
            require(f['on'],f'Источник отключён. Включите его в настройках: {src}')
            matched=f
            out=src.parent/'JellyfinMedia'
            if f['dst'] and Path(f['dst']).parent.name.casefold()=='jellyfinmedia':
                out=Path(f['dst']).parent
    targets={}
    for kind in KINDS:
        candidates={Path(f['dst']) for f in folders if f['on'] and f['dst']
                    and f['kind']==kind and Path(f['src']).parents[-1]==base.parents[-1]}
        target=out/kind
        if matched and matched['kind']==kind and matched['dst']:
            target=Path(matched['dst'])
        elif len(candidates)==1:
            target=next(iter(candidates))
        elif candidates:
            require(target in candidates,f'Несколько папок для раздела «{kind}». Выберите его исходную папку.')
        require(target.is_absolute() and target!=target.parent and '..' not in target.parts,
                f'Проверьте папку ссылок: {target}')
        for src in [base]+[Path(f['src']) for f in folders]:
            require(not overlaps(src,target),f'Папка ссылок {target} пересекается с источником {src}.')
        for f in folders:
            if f['dst'] and target!=Path(f['dst']):
                require(not overlaps(target,Path(f['dst'])),f"Проверьте вложенные папки ссылок: {target} и {f['dst']}")
        targets[kind]=target
    return targets,matched

def series_context(base,rows,matched):
    if not matched or matched['kind'] not in (TV,SHOW):return
    root=Path(matched['src'])
    for r in rows:
        rel=(base/r['rel']).relative_to(root)
        num=review.detect(rel)
        if r['why']=='По имени':
            r['kind']=matched['kind']
            r['num']=num
            if matched.get('single'):
                r['title']=title(root.name)
            elif len(rel.parts)>1:
                r['title']=title(rel.parts[0])
        elif r['why'] in ('Jellyfin','Без жанра') and r['kind'] in (TV,SHOW) and not r['num']:
            r['num']=num

def read_files(source,job,paths=None,ignored=()):
    base,out=roots(source)
    chain(base)
    rows=[]
    def visit(_,path):
        rel=review.relative(path,str(base))
        p=base/rel
        require(base in p.parents and '..' not in rel.parts and p.suffix.lower()[1:] in core.DEFAULT['extensions'].split(),
                'Выберите видео внутри исходной папки.')
        st=checked(p)
        if st.st_ino and st.st_size:
            rows.append(dict(rel=str(rel),sig=[st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns]))
    if paths is None:
        result=core.inventory(dict(core.DEFAULT,folders=[dict(src=str(base),on=True)]),
            job.isInterruptionRequested,lambda _,n:job.progress.emit(f'Найдено видео · {n}'),visit,ignored)
        if result is None:raise InterruptedError()
        require(not result[1],'Не удалось прочитать папку. '+' '.join(result[1][:2]))
    else:
        for path in paths:
            if job.isInterruptionRequested():raise InterruptedError()
            p=Path(path)
            require(base in p.parents and not any(Path(i) in p.parents for i in ignored),'Файл вне папки или в исключениях.')
            chain(p.parent)
            visit(None,native(p))
    return rows

def metadata(api,job):
    data=cartoons.audit(api,job.progress.emit,job.isInterruptionRequested)
    episodes={}
    for e in api.items('Episode',job.progress.emit,job.isInterruptionRequested,light=True,fields='Path'):
        if not e.get('Path') or not e.get('SeriesId'):continue
        k=norm(e['Path'])
        episodes[k]=[e['SeriesId'],e.get('ParentIndexNumber'),e.get('IndexNumber'),e.get('IndexNumberEnd')] if k not in episodes else []
    data['episodes']=episodes
    return data

def title(raw):
    name=re.sub(r'(?i)(?:^|[ ._-])(?:s\d{1,3}e\d+|\d{1,2}x\d+|season[ ._-]*\d+|сезон[ ._-]*\d+|720p|1080p|2160p|bdrip|web-dl|bluray)\b.*','',raw)
    name=' '.join(re.sub('[._]+',' ',name).strip(' -').split())
    y=re.search(r'(?<!\d)[(\[]?((?:19|20)\d\d)(?!\d)',name)
    if y and y.start()>0:return name[:y.start()].strip(' -')+' ('+y[1]+')'
    return name

def classify(base,rows,snapshot,choices,edits):
    cards=defaultdict(list)
    shows={}
    for c in snapshot.get('rows',[]):
        if c.get('path'):cards[c['kind'],norm(c['path'])].append(c)
        if c['kind']=='Series' and c.get('id'):shows[c['id']]=c
    for r in rows:
        rel=Path(r['rel'])
        p=base/rel
        key=norm(p)
        num=review.detect(rel)
        found=cards.get(('Movie',key),[])
        ep=snapshot.get('episodes',{}).get(key)
        if ep and ep[0] in shows:
            found=found+[shows[ep[0]]]
            a,b,end=ep[1:]
            if type(a)==type(b)==int and (end is None or type(end)==int):
                num=review.code(a,b,end)
        elif not found:
            for parent in p.parents:
                if parent==base.parent:break
                found=cards.get(('Series',norm(parent)),[])
                if found:break
        serial=bool(num or re.search(r'(?i)(?:^|[ /\\._-])(?:season|сезон|s)[ ._-]*\d+',str(rel)))
        name=title(rel.stem)
        if serial and len(rel.parts)>1:
            parent=rel.parent
            if re.fullmatch(r'(?i)(?:сезон|season|s)[ ._-]*\d+',parent.name):parent=parent.parent
            if parent.name and parent.name.casefold() not in ('сериалы','мультсериалы','аниме'):name=title(parent.name)
        state=3
        why='По имени'
        if len(found)==1:
            c=found[0]
            serial=c['kind']=='Series'
            state=cartoons.classify(c,choices.get(c['key'],0))
            year=str(c.get('year',''))
            name=c['name']
            if re.fullmatch(r'\d{4}',year) and not name.endswith(' ('+year+')'):name+=' ('+year+')'
            name=movies.link_title(name) or name
            why='Jellyfin' if state!=3 else 'Без жанра'
        kind=(SHOW if serial else CARTOON) if state==1 else (TV if serial else FILM)
        if not serial:num=''
        warning=''
        if len(found)>1 or ep==[]:warning='Несколько карточек'
        if re.search(r'(?i)\b(sample|trailer|extras?|bonus|трейлер|сэмпл|бонус)\b',str(rel).replace('_',' ')):warning='Доп. материал'
        edit=edits.get(r['rel'])
        if edit and edit[0]==r['sig']:
            kind,name,num=edit[1:]
            why='Вручную'
            warning=''
        r.update(kind=kind,title=name,num=num,why=why,warning=warning)

def destination(out,r):
    kind,name,num=r['kind'],r['title'],r['num']
    require(kind in KINDS and safe_name(name),'Уточнить название')
    ext=Path(r['rel']).suffix.lower()
    folder=(out[kind] if isinstance(out,dict) else out/kind)/name
    if kind in (TV,SHOW):
        parsed=review.parse(num)
        require(parsed,'Уточнить серию')
        return folder/f'Season {parsed[0]:02}'/(name+' '+review.code(*parsed)+ext)
    return folder/(name+ext)

def preview(source,rows,journal,targets=None):
    base,out=roots(source)
    linked={}
    for x in journal.records():
        if x['state']=='Создано':linked.setdefault(norm(x['src']),x)
    counts=Counter()
    for r in rows:
        r.update(dst='',note=r['warning'])
        if r['kind']==SKIP:r['note']='Пропущено'
        elif norm(base/r['rel']) in linked:
            record=linked[norm(base/r['rel'])]
            r['note']='В журнале' if record['sig']==str(tuple(r['sig'])) else 'Источник изменён'
            r['dst']=record['dst']
            path=Path(r['dst'])
            for folder in path.parents:
                if targets and folder in targets.values():
                    r['kind']=next(k for k,v in targets.items() if v==folder)
                    r['title']=path.relative_to(folder).parts[0]
                    break
                if folder.name in KINDS and folder.parent.name=='JellyfinMedia':
                    r['kind']=folder.name
                    r['title']=path.relative_to(folder).parts[0]
                    if folder.name in (TV,SHOW):r['num']=review.detect(path.relative_to(folder))
                    break
            continue
        try:r['dst']=str(destination(targets or out,r))
        except ValueError as exc:
            if not r['note']:r['note']=str(exc)
        if r['note']:continue
        path=Path(r['dst'])
        slots=[('id',*r['sig'][:2])]
        if r['kind'] in (TV,SHOW):
            a,b,c=review.parse(r['num'])
            slots.extend((norm(path.parent),a,i) for i in range(b,c+1))
        else:slots.append((norm(path.parent),))
        r['slots']=slots
        counts.update(slots)
    for r in rows:
        if not r['note'] and any(counts[s]>1 for s in r['slots']):r['note']='Выберите версию'

def apply(source,rows,journal,cfg,job,visible=None,folders=()):
    base,out=roots(source)
    targets,matched=routes(source,folders)
    chain(base)
    blocked=movies.active(cfg)
    expected=[r.get('dst') for r in rows]
    preview(source,rows,journal,targets)
    if any(old and old!=r['dst'] for old,r in zip(expected,rows) if not r['note']):
        return [],['Пути изменились. Откройте план заново.']
    plans=[]
    errors=[]
    for r in rows:
        if job.isInterruptionRequested():return [],['Проверка остановлена']
        if r['note'] or (visible is not None and r['rel'] not in visible):continue
        try:
            src=base/r['rel']
            require(base in src.parents and '..' not in src.parts and src.suffix.lower()[1:] in core.DEFAULT['extensions'].split(),'Проверьте путь')
            require(not any(completion.below(norm(src),p) for p in blocked),'Загрузка ещё не завершена')
            dst=destination(targets,r)
            sig=stamp(src)
            require(sig==tuple(r['sig']),'Файл изменился')
            anchor=targets[r['kind']]
            while True:
                try:root=chain(anchor);break
                except FileNotFoundError:
                    if anchor==anchor.parent:raise
                    anchor=anchor.parent
            require(root.st_dev==sig[0],'Нужен один том')
            plan=MediaPlan(src,dst,anchor,sig,r['num'] if r['kind'] in (TV,SHOW) else 'movie',(root.st_dev,root.st_ino))
            plan.verify_media(False)
            plans.append(plan)
        except (ValueError,OSError) as exc:errors.append(f"{r['rel']} · {exc}")
    if not plans or job.isInterruptionRequested():return [],errors
    if not matched and all(targets[k]==out/k for k in KINDS):
        for p in [out,*targets.values()]:
            chain(p.parent)
            try:os.mkdir(native(p))
            except FileExistsError:pass
            chain(p)
    receipts=journal.apply(plans,stop=job.isInterruptionRequested,progress=job.completed.emit)
    return receipts,errors

def completed(client,source,hashes,history,stop):
    """Only newly completed torrents. Leave excluded or archived folders asleep."""
    import watch
    base,_=roots(source)
    blocked=set(map(norm,history.ignored()))
    for rule in watch.read(history.path,'rules',{}).values():
        if rule['mode']==2 or (rule['mode']==0 and rule['status']=='Архив'):
            blocked.update(map(norm,rule['folders']))
    selected=completion.selected(client,hashes,dict(core.DEFAULT,folders=[dict(src=source,on=True,kind=FILM)]),blocked,stop)
    rows=[]
    for _,p,size in selected.values():
        if stop():break
        sig=stamp(p)
        if sig[2]==size:rows.append(dict(rel=str(p.relative_to(base)),sig=list(sig)))
    return rows

def append_finished(db,source,rows):
    import watch
    saved=watch.read(db,CACHE,{})
    if not rows or saved.get('source')!=source:return 0
    files={r['rel']:r for r in saved['files']}
    changes={r['rel']:r for r in rows if files.get(r['rel'])!=r}
    if changes:
        files.update(changes)
        saved['files']=list(files.values())
        watch.write(db,CACHE,saved)
    return len(changes)

def previous_choices(base,rows,choices):
    import json
    ids={str((norm(base/r['rel']),tuple(r['sig'][:2]))):r for r in rows}
    for group,selected in choices.items():
        try:_,members=json.loads(group)
        except (ValueError,TypeError):continue
        if not selected or not set(selected)<=set(members) or not set(members)<=ids.keys():continue
        for key in set(members)-set(selected):
            r=ids[key]
            if r['why']!='Вручную':
                r.update(kind=SKIP,why='Выбор в Про',warning='Пропущено')

def plan_order(r):
    number=review.parse(r['num']) or (1000,0,0)
    return (r['title'].casefold(),r['kind'],number,r['rel'].casefold())

def genre_summary(rows):
    shows=set()
    movies=0
    for r in rows:
        if r['note'] or r['why'] not in ('По имени','Без жанра'):continue
        if r['kind'] in (TV,SHOW):
            shows.add((r['kind'],r['title'].casefold()))
        else:movies+=1
    parts=[]
    if shows:parts.append(f'сериалов — {len(shows)}')
    if movies:parts.append(f'фильмов — {movies}')
    return ', '.join(parts)

def created_sections(plans,receipts,targets):
    created={norm(path) for state,path,_ in receipts if state=='Создано'}
    return {r['kind']:targets[r['kind']] for r in plans if norm(r['dst']) in created}
