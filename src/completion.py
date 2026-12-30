"""One-shot, read-only check of selected media reported by the local client."""
from pathlib import Path
import re,ntpath
import qbt,vault,watch
from linkops import stamp
from catalog import norm

def below(path,root):
    return path==root or path.startswith(root.rstrip('\\')+'\\')

def finished(t):
    return t.get('progress')==1 and t.get('amount_left')==0 and t.get('state') in qbt.DONE

def selected(client,hashes,data,blocked,stop):
    roots=[Path(f['src']) for f in data['folders'] if f['on'] and f['kind'] in ('Сериалы','Мультсериалы','Фильмы')]
    extensions={'.'+x.lower() for x in data['extensions'].split()}
    output={}
    for t in client.get('torrents/info'):
        h=t.get('hash','')
        if h not in hashes or not re.fullmatch(r'(?:[\da-fA-F]{40}|[\da-fA-F]{64})',h) or not finished(t):continue
        if stop():raise InterruptedError()
        base=Path(t['save_path'])
        content=norm(t.get('content_path') or base)
        if not base.is_absolute() or '..' in base.parts:continue
        files=[f for f in client.get('torrents/files?hash='+h) if f['priority']>0]
        if not files or any(f['progress']!=1 for f in files):continue
        for f in files:
            parts=f['name'].replace('\\','/').split('/')
            if any(not x or ':' in x or x.endswith(('.', ' ')) or ntpath.isabs(x) for x in parts):continue
            p=base.joinpath(*parts)
            key=norm(p)
            if p.suffix.lower() not in extensions or not below(key,content):continue
            if any(below(key,b) for b in blocked):continue
            for root in roots:
                if root in p.parents:
                    if key in output:raise ValueError('Совпали пути разных файлов раздачи.')
                    output[key]=(str(root),p,f['size'])
                    break
    return output

def prepare(index,config,hashes,stop):
    path=index.path
    rules=watch.read(path,'rules',{})
    blocked=set(map(norm,index.key[1]))
    for r in rules.values():
        if r['mode']==2 or (not r['mode'] and r['status']=='Архив'):
            blocked.update(map(norm,r['folders']))
    port,user,pw=config
    client=qbt.Client(port,user,pw or vault.read(port,'qBittorrent'))
    try:files=selected(client,hashes,index.key[0],blocked,stop)
    finally:client.close()
    if not files:raise ValueError('Нет доступных завершённых видео вне архива и исключений.')
    for _,p,size in files.values():
        if stop():raise InterruptedError()
        if stamp(p)[2]!=size:raise ValueError('Размер видео изменился. Проверьте вручную.')
    index.exact=files
    return len(files)
