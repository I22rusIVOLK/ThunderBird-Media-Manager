"""Film inventory, explicit routing and verified hard-link plans."""
from pathlib import Path
from dataclasses import dataclass
from collections import defaultdict, Counter
import os,re
import cartoons,watch,completion,qbt,vault
from catalog import norm
from linkops import Plan,require,stamp,chain,checked,native
from core import DEFAULT
from review import LINKED,parse

FILM='Фильмы'
CARTOON='Мультфильмы'
SHOW='Мультсериалы'

@dataclass
class Entry:
    src:Path
    uid:tuple
    category:str
    title:str
    root:Path
    relative:Path
    note:str=''
    new:bool=False

    @property
    def dst(self):return self.root/self.relative

    @property
    def key(self):return str((norm(self.src),self.uid))

def manual(index,paths):
    data,ignored=index.key
    for p in map(Path,paths):
        require(p.is_absolute() and '..' not in p.parts and p.suffix[1:].lower() in data['extensions'].split(),'Выберите видео из настроенной папки фильмов.')
        f=next((x for x in data['folders'] if x['on'] and x['kind']==FILM and Path(x['src']) in p.parents),None)
        require(f and not any(completion.below(norm(p),norm(i)) for i in ignored),'Файл вне активной папки фильмов или исключён.')
        index.exact[norm(p)]=(f['src'],p,stamp(p)[2])

def safe_name(title):
    return bool(title and title==title.strip() and not re.search(r'[<>:"/\\|?*\x00-\x1f]|\.$',title)
                and not re.match(r'(?i)^(con|prn|aux|nul|com\d|lpt\d)(\.|$)',title))

def link_title(title):
    """Keep the original display title and derive a single Windows component."""
    match=re.fullmatch(r'(.+?)\s+\(([0-9]{4})\)',title.strip(),re.S)
    if not match:return ''
    name,year=match.groups()
    if re.search(r'(?:^|[\\/])\s*\.{1,2}\s*(?:[\\/]|$)',name) or re.match(r'^(?:[\\/]|[a-zA-Z]:[\\/])',name):
        return ''
    if safe_name(title) and name.strip(' .-'):return title
    name=re.sub(r'\s*[:/\\|]+\s*',' - ',name)
    name=re.sub(r'[<>"?*\x00-\x1f]','',name)
    name=' '.join(name.split()).strip(' .-')
    if not name:return ''
    result=f'{name} ({year})'
    return result if safe_name(result) else ''

def entries(w,raw=False):
    db=w.history.path
    snapshot=watch.read(db,'inventory',{})
    if snapshot.get('key')!=[w.data,sorted(w.history.ignored())]:return []
    port=w.ui.value('serverPort',8096,type=int)
    audit=watch.read(db,'animation/'+str(port),{})
    choices=watch.read(db,'animationChoices',{})
    edits=watch.read(db,'movieEdits',{})
    by_path=defaultdict(list)
    for x in audit.get('rows',[]):
        if x['path']:by_path[x['kind'],norm(x['path'])].append(x)
    from link_ui import journal
    linked={norm(r['src']):r['dst'] for r in reversed(journal(w).records()) if r['state']=='Создано'}
    out=[]
    for f in w.enabled():
        if f['kind']!=FILM:continue
        root=Path(f['dst']) if f['dst'] else Path(f['src']).parent/'JellyfinMedia'/FILM
        for rel,uid in snapshot['rows'][f['src']]:
            p=Path(f['src'])/rel
            old=linked.get(norm(p))
            cards=by_path['Movie',norm(p)] or (by_path['Movie',norm(old)] if old else [])
            x=cards[0] if len(cards)==1 else None
            state=cartoons.classify(x,choices.get(x['key'],0)) if x else 3
            title=x['name'] if x else ''
            if title and re.fullmatch('[0-9]{4}',x['year']) and not title.endswith(' ('+x['year']+')'):
                title+=' ('+x['year']+')'
            e=Entry(p,tuple(uid),{1:CARTOON,2:FILM}.get(state,''),title,root,Path())
            e.server_id=x.get('id','') if x else ''
            if e.key in edits:e.title,e.category=edits[e.key]
            if e.category==CARTOON:e.root=root.parent/CARTOON
            target=link_title(e.title)
            if not x and e.key not in edits:
                e.note='Несколько карточек' if cards else 'Нет совпадения пути'
            elif e.category not in (FILM,CARTOON):e.note='Уточнить тип'
            elif x and e.key not in edits and not re.fullmatch('[0-9]{4}',x['year']):e.note='Нет года в Jellyfin'
            elif not re.fullmatch(r'.+ \([0-9]{4}\)',e.title.strip(),re.S):e.note='Уточнить название и год'
            elif not target:e.note='Недопустимое имя'
            elif len((target+p.suffix).encode('utf-16-le'))>510:e.note='Слишком длинное имя'
            else:e.relative=Path(target)/(target+p.suffix.lower())
            e.new=norm(p) in snapshot.get('movie_new',{})
            out.append(e)
    if w.result and not w.result[1]:
        for e in w.review.items:
            if e.state!=LINKED or not e.target or not e.dst:continue
            show=Path(e.dst)/e.title
            cards=by_path['Series',norm(show)] or by_path['Series',norm(show.parent.parent/SHOW/show.name)]
            if len(cards)!=1 or cartoons.classify(cards[0],choices.get(cards[0]['key'],0))!=1:continue
            root=Path(e.dst).parent/SHOW
            if root==Path(e.dst):continue
            if show not in Path(e.target).parents:continue
            out.append(Entry(Path(e.src)/e.rel,e.uid,SHOW,e.title,root,Path(e.target).relative_to(e.dst)))
    def destination(x):return norm(x.dst if x.category==SHOW else x.dst.parent)
    counts=Counter(destination(x) for x in out if not x.note)
    ids=Counter(x.uid for x in out)
    local=Counter((destination(x),x.uid) for x in out if x.relative.parts)
    for x in out:
        x.shared_elsewhere=ids[x.uid]>local[destination(x),x.uid]
        if x.note:continue
        if counts[destination(x)]>1 or ids[x.uid]>1:x.note='Возможный дубль'
    if not raw:
        import versions
        versions.resolve(out,watch.read(db,'movieChoices',{}))
    for x in out:
        if x.note and x.note!='Возможный дубль':continue
        old=linked.get(norm(x.src))
        if old and norm(old)==norm(x.dst):x.note='В журнале'
        elif old and x.category!=SHOW:x.note='Есть другая ссылка'
    return sorted(out,key=lambda e:(not e.new,e.title.casefold(),str(e.src)))

def active(config):
    if config is None:return []
    require(config,'Проверьте вход в qBittorrent.')
    port,user,pw=config
    c=qbt.Client(port,user,pw or vault.read(port,'qBittorrent'))
    try:
        return [norm(t.get('content_path') or t['save_path']) for t in c.get('torrents/info') if not completion.finished(t)]
    finally:c.close()

@dataclass(frozen=True)
class MediaPlan(Plan):
    siblings:tuple=()
    def verify_media(self,create):
        require(stamp(self.src)==self.signature,'Источник изменился')
        d=chain(self.root)
        require((d.st_dev,d.st_ino)==self.rootid,'Папка назначения изменилась')
        for part in self.dst.relative_to(self.root).parts[:-1]:
            require(safe_name(part),'Недопустимый путь')
        for folder in reversed(self.dst.parents):
            if self.root not in folder.parents:continue
            if create:
                try:os.mkdir(native(folder))
                except FileExistsError:pass
            try:checked(folder,True)
            except FileNotFoundError:
                if not create:return
                raise
        if self.number=='movie':
            siblings=dict(self.siblings)
            for name in os.listdir(native(self.dst.parent)):
                if Path(name).suffix[1:].lower() not in DEFAULT['extensions'].split():continue
                require(name in siblings and stamp(self.dst.parent/name)==siblings[name],'В папке уже есть видео')
        else:
            from review import detect
            a,b,c=parse(self.number)
            for name in os.listdir(native(self.dst.parent)):
                if Path(name).suffix[1:].lower() not in DEFAULT['extensions'].split():continue
                n=parse(detect(Path(self.dst.parent.name)/name))
                require(not (n and n[0]==a and n[1]<=c and b<=n[2]),'Серия уже есть в папке')
        require(not os.path.lexists(native(self.dst)),'Назначение занято')

def prepare(e,data,blocked):
    from review import detect
    require(not e.note,'Сначала устраните замечания')
    require(not any(completion.below(norm(e.src),p) for p in blocked),'Загрузка ещё не завершена')
    require(e.category in (FILM,CARTOON,SHOW),'Не определён раздел')
    require(e.root.is_absolute() and e.root!=e.root.parent and '..' not in e.root.parts,'Проверьте папку назначения')
    require(e.root in e.dst.parents and all(safe_name(s) for s in e.relative.parts),'Недопустимое имя файла')
    require(e.src.suffix.lower()==e.dst.suffix.lower() and e.src.suffix[1:].lower() in DEFAULT['extensions'].split(),'Неподдерживаемое видео')
    require(any(f['on'] and Path(f['src']) in e.src.parents for f in data['folders']),'Проверьте источник')
    for f in data['folders']:
        for name in [f['src'],f['dst']]:
            if not name or (name==f['dst'] and f['kind']==FILM and Path(name)==e.root and e.category==FILM):continue
            require(not completion.below(norm(e.root),norm(name)) and not completion.below(norm(name),norm(e.root)),'Папки пересекаются')
    anchor=e.root
    while True:
        try:d=chain(anchor);break
        except FileNotFoundError:
            if anchor==anchor.parent:raise
            anchor=anchor.parent
    sig=stamp(e.src)
    require(sig[:2]==e.uid and sig[0]==d.st_dev,'Файл заменён или находится на другом томе')
    number=detect(e.relative) if e.category==SHOW else 'movie'
    require(number=='movie' or parse(number),'Проверьте номер серии')
    p=MediaPlan(e.src,e.dst,anchor,sig,number,(d.st_dev,d.st_ino))
    p.verify_media(False)
    return p
