"""Local artwork, backup and read-only episode metadata."""
import hashlib, http.client, json, os, re, sqlite3, tempfile, time
from contextlib import closing
from datetime import datetime, date
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from catalog import build
from review import code, CONFLICT, ERROR

def backup(folder, automatic=False):
    paths=[folder/name for name in ('settings.json','layout.ini','history.sqlite3','links.sqlite3','media.sqlite3') if (folder/name).is_file()]
    if not paths:return
    dest=folder/'backups'
    dest.mkdir(exist_ok=True)
    name='before-1.0.0.zip' if automatic else datetime.now().strftime('ThunderBird-%Y%m%d-%H%M%S-%f.zip')
    if automatic and (dest/name).exists():return
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        out=Path(tmp)/name
        with ZipFile(out,'w',ZIP_DEFLATED) as z:
            for src in paths:
                if src.suffix=='.sqlite3':
                    copy=Path(tmp)/src.name
                    with closing(sqlite3.connect(src.as_uri()+'?mode=ro',uri=True)) as db,closing(sqlite3.connect(copy)) as dst:
                        db.backup(dst)
                    src=copy
                z.write(src,src.name)
        with ZipFile(out) as z:
            if z.testzip():raise ValueError('Ошибка проверки архива')
        os.replace(out,dest/name)
    return dest/name

def poster(w,key):
    return w.config.parent/'posters'/(hashlib.sha256(key.encode()).hexdigest()+'.jpg')

def cache_art(w):
    errors=0
    for key,data in w.snapshot.art.items():
        p=poster(w,key)
        try:
            p.parent.mkdir(exist_ok=True)
            tmp=p.with_suffix('.tmp')
            tmp.write_bytes(data)
            tmp.replace(p)
        except OSError:errors+=1
    if errors:w.log(f'Не удалось сохранить обложек — {errors}')

def shows(w):
    result=build(w.review,w.snapshot)
    for sh in result:
        if not sh.art:
            try:sh.art=poster(w,sh.path).read_bytes()
            except OSError:pass
        if sh.tmdb in w.expected:
            sh.missing=missing(sh,w.expected[sh.tmdb])
    return result

def media(item):
    streams=item.get('MediaStreams') or []
    video=next((x for x in streams if x.get('Type')=='Video' and not x.get('IsAttachedPic')), {})
    h,w=video.get('Height') or 0,video.get('Width') or 0
    quality=('8K' if w>=7400 or h>=4320 else '4K' if w>=3700 or h>=2160 else
             '1080p' if w==1920 or h==1080 else '720p' if w==1280 or h==720 else
             f'{h}p' if h else '—')
    if video.get('IsInterlaced'):quality=quality.replace('p','i')
    audio=[x for x in streams if x.get('Type')=='Audio']
    unknown=not audio
    tracks=[]
    for a in audio:
        lang=(a.get('Language') or '').lower()
        title=(a.get('Title') or '').strip()
        if lang in ('','und','unknown','mul'):unknown=True
        if lang not in ('rus','ru','ru-ru') and not (lang in ('','unknown','und','mul') and re.search(r'(?i)\b(?:rus|ru|russian|русск\w*)\b',title)):continue
        tag='Статус не определён'
        if re.search(r'(?i)\b(?:неофициальн\w*|не официаль\w*|unofficial|любительск\w*|fandub)\b',title):tag='Неофициальная'
        elif re.search(r'(?i)\b(?:официальн\w*|official)\b',title):tag='Официальная'
        tracks.append(tag+(' · '+title if title else ''))
    return quality,tracks,('Есть' if tracks else 'Нет данных' if unknown else 'Нет русской')

def problems(sh):
    result=[('Нумерация',n) for n in sh.gaps]+[('Сверка',x) for x in sh.issues]+[('TMDB',x) for x in sh.missing]
    for e in sh.rows:
        if e.state in (ERROR,CONFLICT):result.append((e.state,str(e.rel)+' · '+e.note))
    for p,item in sh.remote.items():
        if media(item)[2]=='Нет русской':result.append(('Нет русской дорожки',Path(sh.paths.get(p,p)).name))
    return result

def missing(sh,expected):
    result=[]
    for season,nums in sorted(expected.items()):
        have=sh.seasons.get(season,set())
        if not nums:continue
        if not have:result.append(f'Нет сезона {season:02} · вышло серий {len(nums)}')
        elif nums-have:result.append('Нет серий · '+', '.join(code(season,n) for n in sorted(nums-have)))
    return result

class Episodes(dict):
    pass

def fetch_tmdb(series,token,progress,stop):
    if not re.fullmatch('[0-9]{1,12}',series):raise ValueError('Нет TMDB ID. Сначала выполните сверку с Jellyfin.')
    if not re.fullmatch('[a-zA-Z0-9._~-]{12,2048}',token):raise ValueError('Проверьте токен чтения TMDB.')
    def get(suffix):
        if stop():raise InterruptedError()
        c=http.client.HTTPSConnection('api.themoviedb.org',timeout=12)
        try:
            c.request('GET','/3/tv/'+series+suffix,headers={'Authorization':'Bearer '+token})
            r=c.getresponse()
            if r.status!=200:raise ValueError(f'TMDB · HTTP {r.status}')
            return json.loads(r.read(6000000))
        finally:c.close()
    expected=Episodes()
    info=get('')
    expected.status=info.get('status','')
    expected.complete=True
    today=date.today().isoformat()
    for season in info['seasons']:
        n=int(season['season_number'])
        if n<=0:continue
        if (season.get('air_date') or '')>today:
            expected.complete=False
            continue
        progress(f'TMDB · сезон {n}')
        data=get('/season/'+str(n))
        expected[n]={int(e['episode_number']) for e in data['episodes'] if e.get('air_date') and e['air_date']<=today and e['episode_number']>0}
        if not expected[n] or len(expected[n])!=season.get('episode_count') or len(expected[n])!=len(data['episodes']):
            expected.complete=False
    if sum(map(len,expected.values()))!=info.get('number_of_episodes'):expected.complete=False
    if not any(expected.values()):raise ValueError('Нет серий с известной датой выхода.')
    return expected

def track_key(path,track):
    return 'voice/'+hashlib.sha256((path+'\0'+track).encode()).hexdigest()

def annotated(ui,path,tracks):
    result=[]
    for track in tracks:
        override=ui.value(track_key(path,track),'')
        result.append(override+' (вручную)'+track[len(track.split(' · ',1)[0]):] if override else track)
    return result

def targets(sh,path,track,season):
    n=sh.files[path]
    if not season or not n or ' · ' not in track:return [path]
    return [p for p,v in sh.files.items() if v and v[0]==n[0] and track in media(sh.remote.get(p,{}))[1]]
