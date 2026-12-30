"""Read-only comparison of Jellyfin, the active link journal and optional TMDB data."""
from collections import defaultdict
from datetime import date, datetime
from pathlib import PureWindowsPath
import re
from catalog import norm
from onboarding import identity
from releases import tid, temporary, complete
from linkops import Journal
import migration

def journal(path):
    if not path.is_file():
        return {}
    moved = {norm(f) for f, (_, stage) in migration.active(path).items() if stage == 'done'}
    result = {}
    for row in Journal(path).records():
        if row['state'] != 'Создано':
            continue
        dest = PureWindowsPath(row['dst'])
        if not any(norm(d) in moved for d in dest.parents):
            result[norm(dest)] = row['dst']
    return result

def compact(values):
    ranges = []
    for n in sorted(values):
        if ranges and n == ranges[-1][1]+1:
            ranges[-1][1] = n
        else:
            ranges.append([n,n])
    return ', '.join(str(a) if a == b else f'{a}–{b}' for a,b in ranges)

def audit(api, expected, job, get=None, today=None):
    today = today or date.today()
    sid = identity(api)
    findings = []
    shows, paths = {}, set()
    seasons = defaultdict(lambda: defaultdict(lambda: defaultdict(set)))
    counts = {}
    skipped = 0

    def flag(name, category, detail, simple=True):
        findings.append([name,category,detail,simple])

    def audio(row,name):
        nonlocal skipped
        tracks = [x for x in row.get('MediaStreams') or [] if x.get('Type')=='Audio']
        langs = {(x.get('Language') or '').lower().split('-')[0] for x in tracks}
        if langs.intersection({'ru','rus'}):
            return
        if not tracks or langs.intersection({'','und','unk','mul'}):
            skipped += 1
            return
        flag(name,'Нет русского звука',', '.join(sorted(langs))+' · '+row['Path'],False)

    for kind in ('Series','Movie','Episode'):
        fields = {'Series':'Path,ProviderIds,Overview','Movie':'Path,ProviderIds,Overview,MediaStreams,MediaSources','Episode':'Path,MediaStreams'}[kind]
        counts[kind] = 0
        for row in api.items(kind, job.progress.emit, job.isInterruptionRequested, fields=fields):
            if job.isInterruptionRequested():
                raise InterruptedError()
            path = row.get('Path')
            if not path or temporary(row) or row.get('LocationType')=='Virtual':
                continue
            counts[kind] += 1
            name = row.get('Name') or PureWindowsPath(path).name
            if kind in ('Movie','Series'):
                if kind=='Series':
                    shows[row['Id']] = row
                if not (row.get('ImageTags') or {}).get('Primary'):
                    flag(name,'Нет постера',path,False)
                if not (row.get('Overview') or '').strip():
                    flag(name,'Нет описания',path,False)
                if not any((row.get('ProviderIds') or {}).values()):
                    flag(name,'Проверить распознавание','Нет внешнего ID · '+path)
                year = row.get('ProductionYear')
                years = re.findall(r'\(((?:19|20)\d\d)\)',PureWindowsPath(path).stem)
                if years and year and abs(int(years[-1])-int(year))>1:
                    flag(name,'Расходится год',f'Jellyfin {year} · {path}')
                if kind=='Series':
                    continue
            paths.add(norm(path))
            for source in row.get('MediaSources') or []:
                if source.get('Path'):
                    paths.add(norm(source['Path']))
            if kind=='Movie':
                audio(row,name)
                continue
            key = row.get('SeriesId')
            n,a = row.get('ParentIndexNumber'),row.get('IndexNumber')
            b = row.get('IndexNumberEnd') or a
            if key not in shows or n==0:
                continue
            name = shows[key]['Name']
            if not (type(n)==type(a)==type(b)==int and 0<n<10000 and 0<a<=b<=10000 and b-a<500):
                flag(name,'Проверить нумерацию',path)
                continue
            audio(row,f'{name} S{n:02}E{a:02}')
            for i in range(a,b+1):
                seasons[key][n][i].add(norm(path))

    if not paths and expected:
        raise ValueError('Jellyfin не вернул пути видео. Проверьте доступ и завершение индексации.')
    for path in sorted(expected.keys()-paths):
        flag(PureWindowsPath(expected[path]).stem,'Нет в Jellyfin',expected[path])
    for key,row in shows.items():
        local = seasons[key]
        name = row['Name']
        full = {}
        if get and tid(row):
            job.progress.emit('TMDB · '+name)
            info = get('tv/'+tid(row))
            for item in info.get('seasons',[]):
                n = item.get('season_number')
                if not n or not item.get('air_date') or item['air_date']>=today.isoformat():
                    continue
                total = item.get('episode_count')
                if not total or (n in local and set(range(1,total+1))<=local[n].keys()):
                    continue
                details = get(f'tv/{tid(row)}/season/{n}')
                later = any(x['season_number']>n and x.get('air_date') and x['air_date']<today.isoformat() for x in info['seasons'])
                if complete(item,details,today,later):
                    full[n] = total
        if not local and not full:
            flag(name,'Нет обычных серий',row['Path'],False)
            continue
        gaps = set(range(min(local),max(local))) - local.keys() if local else set()
        for n in sorted(gaps | (full.keys()-local.keys())):
            flag(name,'Нет сезона',f'Сезон {n} · '+(f'TMDB, серий {full[n]}' if n in full else 'пропуск в нумерации'))
        for n,eps in local.items():
            missing = set(range(1,max(max(eps),full.get(n,0))+1))-eps.keys()
            if missing:
                flag(name,'Пропущены серии',f'Сезон {n} · '+compact(missing))
            for i,files in eps.items():
                if len(files)>1:
                    flag(name,'Возможный дубль',f'S{n:02}E{i:02} · '+' | '.join(sorted(files)))
    return dict(server=sid, stamp=datetime.now().strftime('%d.%m.%Y %H:%M'), counts=counts,
                skipped=skipped, tmdb=bool(get), rows=sorted(findings,key=lambda x:(not x[3],x[1],x[0])))
