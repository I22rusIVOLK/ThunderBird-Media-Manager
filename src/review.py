"""Read-only episode preview. File identity uses os.stat, not DirEntry.stat."""
from recognition import category,season_hint,renumber,match_title,nested_root
import os
import re
from collections import defaultdict, Counter
from dataclasses import dataclass
from pathlib import Path
from core import inventory, describe_error, windows_scan_path

def parse(s):
    m=re.fullmatch(r'S(\d{1,3})E(\d{1,4})(?:-E(\d{1,4}))?',s.strip(),re.I)
    if not m:return
    a,b,c=m.groups()
    a,b,c=int(a),int(b),int(c or b)
    if 0<b<=c<=b+50:return a,b,c
def code(a,b,c=None):return f'S{a:02}E{b:02}'+(f'-E{c:02}' if c and c!=b else '')
def named(p):
    m=re.search(r'(?i)(S\d{1,3}E\d{1,4}(?:-E\d{1,4})?)$',p.stem)
    return parse(m[1]) if m else parse(detect(Path(p.name)))
def detect(p,default=''):
    s=p.stem
    if re.search(r'(?i)(?:^|[\W_])(?:sample|trailer|extras?|bonus|трейлер|сэмпл|бонус)(?:$|[\W_])',str(p)):return ''
    hits=list(re.finditer(r'(?i)(?<!\d)s(\d{1,3})[ ._-]*e(\d{1,4})(?:[ ._-]*e(\d{1,4}))?(?!\d)|(?<!\d)(\d{1,2})x(\d{1,3})(?!\d)',s))
    if len(hits)==1:
        m=hits[0]
        if re.match(r'(?i)^[ ._]*[-+&][ ._]*(?:e|s)?\d',s[m.end():]):return ''
        a,b,c,x,y=m.groups()
        if c and int(c)==0:return ''
        t=code(int(a or x),int(b or y),int(c or 0))
        return t if parse(t) else ''
    if hits:return ''
    seasons=set()
    for part in p.parts[:-1]:
        for x,y in re.findall(r'(?i)(?:^|[\W_])(?:s(?:eason)?|сезон)[ ._-]*(\d{1,2})(?!\d)|(?:^|[\W_])(\d{1,2})\s*сезон',part):
            seasons.add(int(x or y))
    if default:seasons={int(default)}
    elif re.search(r'(?i)s[0-9]{1,2} *[-–] *s?[0-9]',str(p.parent)):return ''
    m=re.fullmatch(r'(?i)(?:e|episode|серия)?[ ._]*(\d{1,3})(?:[ ._-]+(?!\d).*)?',s)
    if len(seasons)==1 and m and int(m[1]) and not re.match(r'^\d+\s*[-+&]\s*\d',s):return code(seasons.pop(),int(m[1]))
    return ''

READY, LINKED, REVIEW, CONFLICT, ERROR, OMIT, DUP = (
    "Готово", "Уже добавлено", "Проверить", "Конфликт", "Ошибка", "Исключено", "Дубль")


def key(title):
    return re.sub(r'[\W_]+', '', title.casefold())


def guess(text):
    text = re.split(r'(?i)(?:^|[\W_])(?:s(?:eason)?[ ._-]*\d{1,2}(?!\d)|\d{1,2}[ ._-]*сезон|сезон|web[ .-]?dl|b[dr]rip|blu[ .-]?ray|(?:720|1080|2160)p|lostfilm|\d{1,2}-\d{1,2}\b)',text)[0]
    text = re.sub(r'[._]+',' ',text).strip(' -')
    return re.sub(r'\s+\[?(19\d\d|20\d\d)\]?$',r' (\1)',text)


def identity(path):
    s = os.stat(path,follow_symlinks=False)
    if not s.st_ino:
        raise OSError('Нет идентификатора файла — '+path)
    return (s.st_dev,s.st_ino)


def relative(path,base):
    return Path(path).relative_to(windows_scan_path(base) if os.name=='nt' else base)


@dataclass
class Entry:
    src: str
    dst: str
    rel: Path
    uid: tuple
    title: str = ''
    number: str = ''
    state: str = ''
    note: str = ''
    target: str = ''
    excluded: bool = False
    problem: str = ''
    new: bool = False
    original: tuple = ()
    hold: str = ''
    hint: str = ''
    single: bool = False

    @property
    def group(self):
        if self.single:return self.src,('.',)
        parts=self.rel.parts
        return self.src, (parts[:2] if len(parts)>2 and parts[0].casefold() in ('мультфильмы','мультсериалы','аниме') else parts[:1])

    def slots(self):
        parsed=parse(self.number)
        if parsed:
            a,b,c=parsed
            for n in range(b,c+1):
                yield (self.dst.casefold(),key(self.title),a,n)


class Review:
    def __init__(self):
        self.routes={}
        self.library_files=[]
        self.library_roots=set()
        self.suggestions={}
        self.initial=set()
        self.items=[]
        self.names=defaultdict(set)
        self.links=defaultdict(dict)
        self.taken=set()
        self.occupied=defaultdict(set)
        self.media={}
        self.alerts={}
        self.all_alerts={}
        self.muted={}
        self.partial=set()
        self.gaps=[]

    def scan(self,data,stop=lambda:False,progress=lambda *args:None,ignored=(),walk=inventory):
        dests=sorted({f['dst'] for f in data['folders'] if f['on'] and f['dst'] and f['kind'] in ('Сериалы','Мультсериалы')})
        issues=[]
        def index(f,path,known=None):
            dest=f['src']
            rel=relative(path,dest)
            scanned.append((rel,known or identity(path)))

        def register(dest,rel,uid):
            self.library_files.append((dest,rel))
            self.links[dest][uid]=rel
            if len(rel.parts)>1:
                title=rel.parts[0]
                self.names[dest].add(title)
                number=detect(rel)
                for slot in Entry('',dest,rel,(),title,number).slots():
                    self.taken.add(slot)
                    self.occupied[slot].add(str(Path(dest)/rel))
        routed={}
        inv_store=getattr(walk,'__self__',None)
        if hasattr(inv_store,'path') and hasattr(inv_store,'scope'):
            import migration
            path=Path(inv_store.path).parent/'links.sqlite3'
            routes=migration.active(path)
            if routes:
                from linkops import Journal
                journal=migration.inventory(Journal(path),data)
            for folder,(payload,stage) in routes.items():
                if stage=='done' and folder in journal:
                    self.routes[folder]=migration.target(folder).parent
                saved=dict(journal.get(folder,{})) if stage=='done' else {}
                saved.update(payload['files'])
                for r,(src,sig) in saved.items():
                    routed[folder.parent,Path(src)]=(migration.target(folder)/r,sig,stage)
        moved_paths={(root,Path(*dest.parts[-3:])):sig for (root,_),(dest,sig,stage) in routed.items() if stage=='done'}
        for dest in dests:
            scanned=[]
            progress('Сверка · '+dest,0)
            result=walk(dict(data, folders=[dict(src=dest,on=True)]),stop,progress,index)
            if result is None:return
            if result[1]:
                issues.extend(result[1])
                self.partial.add(dest)
            wrapper=nested_root([p for p,u in scanned])
            effective=dest
            if wrapper:
                effective=str(Path(dest)/wrapper)
                self.suggestions[dest]=effective
                if dest in self.partial:self.partial.add(effective)
            self.library_roots.add(effective)
            for rel,uid in scanned:
                if stop():return
                if wrapper:
                    if rel.parts[0]!=wrapper:continue
                    rel=Path(*rel.parts[1:])
                if moved_paths.get((Path(dest),rel),'').startswith(str(tuple(uid))[:-1]+','):continue
                register(effective,rel,uid)
        aliases=defaultdict(set)

        def collect(f,path,known=None):
            if f['kind'] not in ('Сериалы','Мультсериалы'):return
            e=Entry(f['src'],self.suggestions.get(f['dst'],f['dst']),relative(path,f['src']),None)
            e.single=f.get('single',False)
            self.items.append(e)
            try:
                e.uid=known or identity(path)
            except OSError as err:
                e.problem=describe_error(err)
                raise
            route=routed.get((Path(e.dst),Path(e.src)/e.rel))
            if route:
                dest,sig,stage=route
                if stage!='done' or not sig.startswith(str(tuple(e.uid))[:-1]+','):
                    e.problem='Проверьте перенос мультсериала'
                    return
                if inv_store.scope is None:
                    try:
                        if identity(os.fspath(dest))!=e.uid:raise ValueError()
                    except (OSError,ValueError):
                        e.problem='Проверьте ссылку мультсериала'
                        return
                e.dst=str(dest.parent.parent.parent)
                self.library_roots.add(e.dst)
                register(e.dst,dest.relative_to(e.dst),e.uid)
            linked=self.links[e.dst].get(e.uid)
            if linked is not None:
                e.state=LINKED
                e.target=str(Path(e.dst)/linked)
                e.note='Совпали том и идентификатор файла'
                e.number=detect(linked)
                if len(linked.parts)>1:
                    e.title=linked.parts[0]
                    if e.single or len(e.rel.parts)>1:aliases[e.group].add(e.title)
            else:
                rel=Path(e.src).name/e.rel if e.single else e.rel
                e.number=detect(rel)
                e.hold=category(rel) or season_hint(rel,e.number)
                if e.hold:e.number='' 

        result=walk(data,stop,progress,collect,ignored)
        if result is None:return
        result[1].extend(issues)
        lookup=defaultdict(set)
        for folder in self.routes:
            lookup[str(folder.parent),key(folder.name)].add(folder.name)
            short=re.sub(r'\s*\(\d{4}\)$','',folder.name)
            lookup[str(folder.parent),key(short)].add(folder.name)
        for dest,titles in self.names.items():
            for title in titles:
                lookup[dest,key(title)].add(title)
                lookup[dest,key(re.sub(r'\s*\(\d{4}\)$','',title))].add(title)
        for e in self.items:
            if stop():return
            if e.state==LINKED:continue
            raw=e.group[1][-1] if len(e.rel.parts)>1 else e.rel.stem
            if e.single:raw=Path(e.src).name
            choices=aliases[e.group]
            e.title=next(iter(choices)) if len(choices)==1 else ('' if choices else match_title(raw,e.rel.stem,lookup,e.dst,key,guess))
        renumber(self.items,parse,code)
        self.items.sort(key=lambda e:(e.title.casefold(),e.number,str(e.rel)))
        self.refresh()
        return result

    def refresh(self):
        from playback import findings
        for e in self.items:
            if e.state==LINKED or not e.dst:continue
            base=getattr(e,'route_base',e.dst)
            e.route_base=base
            e.dst=base
            if e.title and Path(e.title).name==e.title:
                routed=self.routes.get(Path(base)/e.title)
                if routed and base not in self.partial:
                    e.dst=str(routed)
        self.all_alerts=findings(self.items,self.media)
        self.alerts=self.all_alerts.copy()
        if self.muted:
            for e in self.items:
                p=str(Path(e.src)/e.rel)
                if self.muted.get(p)==(e.number,self.alerts.get(p)):self.alerts.pop(p,None)
        self.candidates=defaultdict(list)
        self.same=defaultdict(list)
        claimed=Counter()
        ids=Counter()
        seasons=defaultdict(set)
        titles={}
        for d,t,s,n in self.taken:
            seasons[d,t,s].add(n)
        for e in self.items:
            if e.state==LINKED or e.excluded or e.problem:continue
            ids[e.dst,e.uid]+=1
            self.same[e.dst,e.uid].append(e)
            if e.title and e.dst:
                for slot in e.slots():self.candidates[slot].append(e)
            if e.title and e.dst:claimed.update(e.slots())
        for e in self.items:
            if e.state==LINKED:continue
            e.target=''
            e.state=REVIEW
            if e.problem:
                e.state,e.note=ERROR,e.problem
            elif e.excluded:
                e.state,e.note=OMIT,'Исключено вручную'
            elif not e.dst:e.note='Укажите папку для жёстких ссылок'
            elif e.dst in self.partial:e.note='Папка назначения прочитана не полностью'
            elif e.hold and not e.number:e.note=e.hold
            elif not e.title:e.note='Уточните название сериала'
            elif not parse(e.number):e.note='Уточните номер серии'
            else:
                a,b,c=parse(e.number)
                e.target=str(Path(e.dst)/e.title/f'Season {a:02}'/f'{e.title} {e.number}{e.rel.suffix}')
                if any(slot in self.taken for slot in e.slots()):
                    e.state,e.note=CONFLICT,'В назначении этот номер занят другим файлом'
                elif ids[e.dst,e.uid]>1:
                    e.state,e.note=DUP,'Один файл встречается по нескольким путям'
                elif any(claimed[slot]>1 for slot in e.slots()):
                    e.state,e.note=CONFLICT,'На номер претендует несколько файлов'
                elif re.search(r'[<>:"/\\|?*\x00-\x1f]|\.$',e.title):
                    e.note='Уточните имя папки для Windows'
                elif e.title not in self.names[e.dst] and not re.search(r'\(\d{4}\)$',e.title):
                    e.note='Укажите название и год нового сериала'
                else:
                    e.state,e.note=READY,'Предварительное совпадение по имени и номеру'
                    k=(e.dst.casefold(),key(e.title),a)
                    titles[k]=e.title
                    seasons[k].update(range(b,c+1))
            if e.hint and e.number and e.hint.endswith('→ '+e.number):
                e.note+=' · '+e.hint
        self.gaps=[]
        known={(d.casefold(),key(title)):title for d,names in self.names.items() for title in names}
        for k in seasons:
            if k[:2] in known:titles[k]=known[k[:2]]
        for k,nums in sorted(seasons.items()):
            if k not in titles:continue
            for left,right in zip(sorted(nums),sorted(nums)[1:]):
                if right>left+1:
                    self.gaps.append(titles[k]+' · '+code(k[2],left+1,right-1))
