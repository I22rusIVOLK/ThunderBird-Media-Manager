"""Read-only inventory of library video paths, plus a local Jellyfin snapshot."""
from collections import defaultdict
from pathlib import Path
from dataclasses import dataclass,field
import http.client,json,re,ntpath
from urllib.parse import urlencode
from datetime import datetime
from review import parse,detect,code,LINKED,OMIT,READY

def norm(path):
    return ntpath.normpath(str(path)).casefold()

class Client:
    def __init__(self,token,port=8096):
        if not re.fullmatch('[a-zA-Z0-9._-]{8,256}',token):raise ValueError('Проверьте формат ключа Jellyfin.')
        self.port=port
        self.auth=f'MediaBrowser Client="ThunderBird", Device="Windows", DeviceId="ThunderBird-local", Version="1.0.4", Token="{token}"'

    def get(self,route,**params):
        c=http.client.HTTPConnection('127.0.0.1',self.port,timeout=12)
        try:
            if route=='Items/RemoteSearch/Series':
                c.request('POST','/'+route,body=json.dumps({'SearchInfo':params}).encode(),headers={'Authorization':self.auth,'Content-Type':'application/json'})
            else:
                c.request('GET','/'+route+'?'+urlencode(params),headers={'Authorization':self.auth})
            r=c.getresponse()
            if r.status!=200:raise ValueError(f'Jellyfin · HTTP {r.status} · '+('проверьте API-ключ' if r.status in (401,403) else 'запрос не выполнен'))
            data=r.read(8*1024*1024+1)
            if len(data)>8*1024*1024:raise ValueError('Слишком большой ответ')
            return data if '/Images/' in route else json.loads(data)
        finally:c.close()

    def items(self,kind,progress,stop,parent=None,light=False,fields=None):
        seen=set()
        total=None
        while not stop():
            page=self.get('Items',**({'ParentId':parent} if parent else {}),Recursive='true',IncludeItemTypes=kind,Fields=fields or ('Path,ProviderIds' if kind=='Series' else ('Path' if parent or light else 'Path,MediaStreams')),StartIndex=len(seen),SortBy='SortName',Limit=250 if light else 60,EnableImages='true',EnableTotalRecordCount='true',EnableUserData='false')
            if total is None:total=page['TotalRecordCount']
            for item in page['Items']:
                if item['Id'] in seen:raise ValueError('Список изменился. Повторите сверку.')
                seen.add(item['Id'])
                yield item
            progress(f'{kind} · {len(seen)} из {total}')
            if len(seen)==total and page['TotalRecordCount']==total:return
            if len(seen)>total or not page['Items'] or page['TotalRecordCount']!=total:raise ValueError('Неполный ответ Jellyfin. Повторите сверку.')
        raise InterruptedError()

    def read(self,roots,progress,stop):
        snap=Snapshot()
        snap.port=self.port
        roots={norm(p) for p in roots}
        def match(path):
            return next((r for r in roots if path.startswith(r+'\\')),None)
        for i in self.items('Series',progress,stop):
            path=norm(i.get('Path') or '')
            root=match(path)
            if root:
                snap.roots.add(root)
                snap.shows[path]=i
        for i in self.items('Episode',progress,stop):
            path=norm(i.get('Path') or '')
            root=match(path)
            if root:
                snap.roots.add(root)
                snap.episodes[path]=i
        if not snap.roots:raise ValueError('Пути Jellyfin не совпадают с папками ссылок. Сверьте настройки и дождитесь сканирования сервера.')
        for j,(path,item) in enumerate(snap.shows.items(),1):
            if stop():raise InterruptedError()
            progress(f'Обложки · {j} из {len(snap.shows)}')
            if not (item.get('ImageTags') or {}).get('Primary') or not re.fullmatch('[a-fA-F0-9-]+',item['Id']):continue
            try:snap.art[path]=self.get('Items/'+item['Id']+'/Images/Primary',maxWidth=240,quality=85,format='Jpg')
            except (OSError,ValueError,http.client.HTTPException):snap.failed+=1
        snap.time=datetime.now().strftime('%d.%m.%Y %H:%M')
        return snap

@dataclass
class Snapshot:
    shows:dict=field(default_factory=dict)
    episodes:dict=field(default_factory=dict)
    art:dict=field(default_factory=dict)
    roots:set=field(default_factory=set)
    failed:int=0
    time:str=''

@dataclass
class Show:
    title:str
    path:str
    root:str
    rows:list=field(default_factory=list)
    files:dict=field(default_factory=dict)
    remote:dict=field(default_factory=dict)
    seasons:dict=field(default_factory=lambda:defaultdict(set))
    gaps:list=field(default_factory=list)
    issues:list=field(default_factory=list)
    name:str=''
    art:bytes=b''
    synced:bool=False
    paths:dict=field(default_factory=dict)
    tmdb:str=''
    missing:list=field(default_factory=list)
    web_url:str=''

def series_url(item,port):
    args={}
    for key,field_name in [('id','Id'),('serverId','ServerId')]:
        value=item.get(field_name)
        if isinstance(value,str) and re.fullmatch('[a-fA-F0-9-]+',value):args[key]=value
    if 'id' not in args or not isinstance(port,int) or not 1<=port<=65535:return ''
    return f'http://localhost:{port}/web/index.html#/details?'+urlencode(args)


def build(review,snap=None):
    shows={}
    def get(root,title):
        path=norm(ntpath.join(root,title))
        if path not in shows:shows[path]=Show(title,path,norm(root))
        return shows[path]
    for e in review.items:
        if e.state==OMIT:continue
        title=e.title or e.group[1][-1]
        get(e.dst or e.src,title).rows.append(e)
    for root,rel in review.library_files:
        if len(rel.parts)<2:continue
        show=get(root,rel.parts[0])
        path=norm(Path(root)/rel)
        n=parse(detect(rel))
        show.files[path]=n
        show.paths[path]=str(Path(root)/rel)
        if n:
            s,a,b=n
            show.seasons[s].update(range(a,b+1))
        else:show.issues.append('Не определён номер · '+rel.name)
    roots={norm(d) for d in review.library_roots}
    if snap:
        for path,item in snap.episodes.items():
            root=next((r for r in roots if path.startswith(r+'\\')),None)
            if root:
                title=path[len(root)+1:].split('\\')[0]
                get(root,title).remote[path]=item
        for path,item in snap.shows.items():
            if ntpath.dirname(path) in roots:get(ntpath.dirname(path),ntpath.basename(path))
    for sh in shows.values():
        sh.name=sh.title
        for s,nums in sorted(sh.seasons.items()):
            if not s:continue
            prev=0
            for n in sorted(nums):
                if n>prev+1:sh.gaps.append(code(s,prev+1,n-1))
                prev=n
        if snap and sh.root in snap.roots and sh.root in roots:
            sh.synced=True
            sh.web_url=series_url(snap.shows.get(sh.path,{}),getattr(snap,'port',8096))
            sh.tmdb=str((snap.shows.get(sh.path,{}).get('ProviderIds') or {}).get('Tmdb') or '')
            sh.name=snap.shows.get(sh.path,{}).get('Name') or sh.title
            sh.art=snap.art.get(sh.path,b'')
            for path in sorted(sh.files.keys()-sh.remote.keys()):sh.issues.append('Нет в ответе Jellyfin · '+path)
            for path in sorted(sh.remote.keys()-sh.files.keys()):sh.issues.append('Нет в сканировании диска · '+path)
            for path in sorted(sh.remote.keys()&sh.files.keys()):
                i=sh.remote[path]
                n=i.get('IndexNumber')
                actual=(i.get('ParentIndexNumber'),n,i.get('IndexNumberEnd') or n)
                if sh.files[path] and sh.files[path]!=actual:sh.issues.append(f'Номер в Jellyfin {actual} · '+path)
    return sorted(shows.values(),key=lambda x:x.name.casefold())
