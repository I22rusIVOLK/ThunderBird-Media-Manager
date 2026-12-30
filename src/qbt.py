"""Loopback HTTP only. Read torrent status and exact file paths, never change jobs."""
import http.client
from http.cookies import SimpleCookie
from urllib.parse import urlencode
import json,ntpath,re
from pathlib import Path
from dataclasses import dataclass
import vault
from catalog import norm
from inbox import groups

class ApiError(Exception):pass
class LoginError(ApiError):pass

def explain(exc):
    if isinstance(exc,ApiError):
        return str(exc) or 'Вход отклонён. Проверьте способ входа и данные.'
    return 'Ошибка обработки ответа · '+type(exc).__name__

def stage(route):
    return {'auth/login':'Вход','torrents/info':'Список раздач','auth/logout':'Выход'}.get(route,'Список файлов')


class Client:
    def __init__(self,port,user,password):
        self.port=int(port)
        self.cookie=''
        self.token=''
        if user is None:
            if not re.fullmatch(r'qbt_[a-zA-Z0-9]{28}',password or ''):
                raise LoginError('Введите ключ qBittorrent из 32 символов с префиксом qbt_.')
            self.token=password
            return
        if not user or not password:raise LoginError()
        data=urlencode(dict(username=user,password=password))
        raw=self.request('auth/login',data).strip()
        if raw==b'Fails.':raise LoginError('Вход отклонён. Проверьте логин и пароль.')
        if raw.startswith(b'<'):raise ApiError('Вход · получена HTML-страница. Проверьте порт qBittorrent.')
        if not self.cookie:raise LoginError('Вход · сервер не выдал cookie. Попробуйте API-ключ.')

    def request(self,route,data=None):
        c=http.client.HTTPConnection('127.0.0.1',self.port,timeout=10)
        headers={'Referer':f'http://127.0.0.1:{self.port}/'}
        step=stage(route)
        if self.token:headers['Authorization']='Bearer '+self.token
        if self.cookie:headers['Cookie']=self.cookie
        if data is not None:headers['Content-Type']='application/x-www-form-urlencoded'
        try:
            c.request('POST' if data is not None else 'GET','/api/v2/'+route,data,headers)
            res=c.getresponse()
            if res.status in (401,403):
                raise LoginError(f'{step} · HTTP {res.status}. Доступ отклонён. Проверьте авторизацию и блокировку клиента.')
            if res.status!=200:raise ApiError(f'{step} · HTTP {res.status}. Проверьте порт и веб-интерфейс.')

            if data is not None:
                cookies=SimpleCookie()
                for k,v in res.getheaders():
                    if k.lower()=='set-cookie':cookies.load(v)
                self.cookie='; '.join(f'{k}={v.coded_value}' for k,v in cookies.items())
            limit=16*1024*1024
            raw=res.read(limit+1)
            if len(raw)>limit:raise ApiError(step+' · ответ больше 16 МиБ.')
            return raw
        except ConnectionRefusedError:
            raise ApiError(f'{step} · 127.0.0.1:{self.port} отклонил соединение. Примените настройки веб-интерфейса.')
        except TimeoutError:
            raise ApiError(f'{step} · нет ответа за 10 секунд на порту {self.port}.')
        except (OSError,http.client.HTTPException) as exc:
            code=getattr(exc,'winerror',None) or getattr(exc,'errno',None)
            raise ApiError(f'{step} · {type(exc).__name__}'+(f' ({code})' if code else ''))
        finally:c.close()

    def get(self,route):
        raw=self.request(route)
        try:values=json.loads(raw)
        except (ValueError,UnicodeError):
            raise ApiError(stage(route)+' · '+('получена HTML-страница. Проверьте порт.' if raw.lstrip().startswith(b'<') else 'некорректный JSON.'))
        if not isinstance(values,list):raise ApiError(stage(route)+' · неожиданный формат данных.')
        return values

    def close(self):
        if self.token:
            self.token=""
            return
        try:self.request('auth/logout','')
        except Exception:pass
        self.cookie=''

@dataclass(frozen=True)
class Status:
    ready:bool
    text:str
    detail:str

DONE={'uploading','stalledUP','forcedUP','pausedUP','stoppedUP','queuedUP'}
LABELS={'downloading':'Загрузка','forcedDL':'Загрузка','stalledDL':'Нет передачи',
        'pausedDL':'Пауза','stoppedDL':'Остановлена','queuedDL':'В очереди',
        'checkingDL':'Проверка','checkingUP':'Проверка','missingFiles':'Нет файлов',
        'error':'Ошибка','moving':'Перемещение','allocating':'Выделение места',
        'stoppedUP':'Остановлена','pausedUP':'Пауза','queuedUP':'Очередь отдачи',
        'uploading':'Раздача','forcedUP':'Раздача','stalledUP':'Ожидание пиров'}

def pct(n):
    if not 0<=n<=1:raise ValueError()
    return '100%' if n==1 else f'{int(n*1000)/10:g}%'.replace('.',',')

class Statuses(dict):
    def __init__(self):
        super().__init__()
        self.keys_by_path={}
        self.waiting={}
        self.states={}
        self.hashes={}
        self.members={}
        self.extra={}
        self.summary={}

def snapshot(client,sets,stop):
    torrents=client.get('torrents/info')
    paths={norm(Path(e.src)/e.rel) for rows in sets.values() for e in rows}
    if not paths:return {},len(torrents)
    index={}
    members={}
    for t in torrents:
        if stop():raise InterruptedError()
        content=norm(t.get('content_path') or '')
        base=norm(t['save_path'])
        if not any(p==content or p.startswith((content if content!='.' else base).rstrip('\\')+'\\') for p in paths):continue
        h=t['hash']
        if not re.fullmatch('[a-fA-F0-9]{40}|[a-fA-F0-9]{64}',h):raise ValueError()
        files=client.get('torrents/files?hash='+h)
        selected=[f for f in files if f['priority']>0]
        complete=sum(f['progress']==1 for f in selected)
        ok=(t['state'] in DONE and t['progress']==1 and t['amount_left']==0 and
            bool(selected) and complete==len(selected))
        for f in files:
            name=f['name']
            if ntpath.isabs(name) or ntpath.splitdrive(name)[0] or '..' in name.replace('\\','/').split('/'):continue
            p=norm(ntpath.join(base,name))
            if f['priority']>0:members.setdefault(h,{})[p]=f['size']
            index.setdefault(p,[]).append((t,f,ok,complete,len(selected)))
    result=Statuses()
    for k,rows in sets.items():
        partitions={}
        for e in rows:
            path=norm(Path(e.src)/e.rel)
            hits=index.get(path,[])
            torrent=hits[0][0]['hash'] if len(hits)==1 else None
            partitions.setdefault(torrent,[]).append((path,e,hits))
        for torrent,items in partitions.items():
            bucket=k if len(partitions)==1 else (k,torrent)
            for path,_,_ in items:result.keys_by_path[path]=bucket
            if torrent is None:
                absent=sum(not hits for _,_,hits in items)
                result[bucket]=Status(False,'Нет точной связи',
                    f'Нет совпадения · {absent}. Несколько совпадений · {len(items)-absent}. Проверьте пути в qBittorrent.')
                continue
            t,_,ok,n,total=items[0][2][0]
            result.hashes[bucket]=torrent
            if ok or t['progress']<1:result.states[torrent]=(t['name'],ok)
            result.members[bucket]={p:size for p,size in members.get(torrent,{}).items() if len(index[p])==1}
            ready=ok
            for _,e,hits in items:
                f=hits[0][1]
                if f['priority']<=0 or f['progress']!=1 or getattr(e,'observed',(0,0,None))[2]!=f['size']:
                    ready=False
            state=LABELS.get(t['state'],'Уточнить статус')
            if ok and not ready:state='Проверьте файлы'
            short='Готово' if ready else state
            result[bucket]=Status(ready,pct(t['progress'])+' · '+short,
                f"qBittorrent · {t['name']} · готово выбранных файлов {n} из {total} · {state}")
        # A season may contain only temporary files. Report it without adding importable rows.
        first=rows[0]
        if isinstance(k,tuple) and len(k)==2:
            folder=norm(Path(first.src,*first.group[1])).rstrip('\\')+'\\'
            for t in torrents:
                content=norm(t.get('content_path') or '')
                if (content.startswith(folder) and t['hash'] not in partitions
                    and t['progress']<1 and t['state'] not in DONE):
                    result.states[t['hash']]=(t['name'],False)
                    result.waiting.setdefault(k,[]).append(f"{t['name']} · {pct(t['progress'])}")
    return result,len(torrents)

def read(config,sets,stop):
    port,user,password=config
    client=Client(port,user,password or vault.read(port,'qBittorrent'))
    try:return snapshot(client,sets,stop)
    finally:client.close()

def compare(review,stop):
    # The persistent inbox and the automatic plan always retain their original scope.
    from identify import editable
    from linkops import stamp
    from review import LINKED
    qb=review.qb
    by_path={}
    for e in review.items:
        path=norm(Path(e.src)/e.rel)
        by_path[path]=e if path not in by_path else None
    for key,rows in groups(review).items():
        if key not in qb.members:continue
        matched=[by_path.get(p) for p in qb.members[key]]
        videos=[e for e in matched if e and e.group==rows[0].group]
        extras=[]
        for e in videos:
            if stop():raise InterruptedError()
            if getattr(e,'pending',False) or not qb[key].ready or not editable(e):continue
            path=Path(e.src)/e.rel
            if str(path) in getattr(review,'cached',set()):continue
            try:sig=stamp(path)
            except (OSError,ValueError):continue
            if sig[:2]==e.uid and sig[2]==qb.members[key][norm(path)]:extras.append(e)
        qb.extra[key]=extras
        linked=sum(e.state==LINKED for e in videos)
        qb.summary[key]=f'В очереди · {len(rows)}     Видео раздачи в папке · {len(videos)}     Уже добавлено · {linked}     Можно включить вручную · {len(extras)}'

def check(review,config,stop):
    review.qb={}
    review.qb_error=''
    review.qb_auth=False
    sets=groups(review)
    if not sets:return
    try:
        if config is False:raise LoginError()
        review.qb,_=read(config,sets,stop)
        if isinstance(review.qb,Statuses):compare(review,stop)
    except LoginError as exc:
        review.qb_auth=True
        review.qb_error='qBittorrent · '+explain(exc)+' Повторный вход приостановлен.'
    except Exception as exc:
        review.qb={}
        review.qb_error='qBittorrent · '+explain(exc)+' Автоимпорт приостановлен.'

def allowed(review,rows):
    if not hasattr(review,'qb'):return True
    from inbox import bucket
    return bool(rows) and all((status:=review.qb.get(bucket(review,e))) and status.ready for e in rows)
