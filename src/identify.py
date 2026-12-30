"""Suggestions for one selected download. Does not write to the filesystem."""
from pathlib import Path
import re
from review import key,parse,detect,LINKED,ERROR
from recognition import SEASON

MARK=re.compile(r'(?i)(?:^|[\W_])(?:s(?:eason)?[ ._-]*\d{1,3}(?:[ ._-]*e\d+)?|\d{1,2}x\d+|сезон[ ._-]*\d+|\d{1,2}[ ._-]*сезон|\d{1,2}[-–]\d{1,2}|web[ ._-]?(?:dl|rip)|b[dr]rip|bdremux|blu[ ._-]?ray|(?:480|720|1080|2160)[pi]|lostfilm|hevc|x26[45]|h[ .]?26[45])(?=$|[\W_])')
YEAR=re.compile(r'(?<!\d)((?:19|20)\d\d)(?!\d)')

def clean(text):
    dates=re.search(r'(?<=\D)[(\[]?((?:19|20)\d{2})\s*[-–—]\s*((?:19|20)\d{2})(?!\d)',text)
    if dates and dates[1]<=dates[2]:
        head=text[:dates.start()].rstrip(' ._-([')
        if head and not MARK.search(head):
            return re.sub(r'[ ._]+',' ',head),dates[1]
    raw=MARK.split(text,1)[0].strip(' .-_([{')
    m=re.search(r'(?i)[ ._\[(]+((?:19|20)\d\d)(?:г\.?)?[)\]]?$',raw)
    if m and m.start()>0:raw=raw[:m.start()]
    return re.sub(r'[ ._]+',' ',raw).strip(' -'), m[1] if m and m.start()>0 else ''

def title_parts(title):
    m=re.fullmatch(r'(.+?) \(((?:19|20)\d\d)\)',title)
    return m.groups() if m else (title,'')

def filename_title(stem):
    match=re.search(r'(?i)(?<!\d)(?:s\d{1,3}[ ._-]*e\d+|\d{1,2}x\d+)',stem)
    return clean(stem[:match.start()]) if match else ('','')

def suggest(folder,rows,names):
    raw=folder.parent.name if SEASON.fullmatch(folder.name) else folder.name
    base,year=clean(raw)
    stems={filename_title(e.rel.stem) for e in rows if not e.hold}
    stems.discard(('',''))
    identifiers={key(name) for name,_ in stems}
    years={y for _,y in stems if y}
    if year:years.add(year)
    linked={e.title for e in rows if e.state==LINKED}
    if len(identifiers)>1 or len(years)>1 or len(linked)>1:
        return '', 'Разные названия или годы. Выберите папку одного сериала или проверьте серии вручную.'
    year=next(iter(years),'')
    identifiers.add(key(base))
    matched={name for name in names if key(title_parts(name)[0]) in identifiers and (not year or title_parts(name)[1]==year)}
    if linked:
        name=next(iter(linked))
        if (matched and name not in matched) or (year and title_parts(name)[1]!=year):
            return '', 'Год или название расходится с уже добавленными файлами.'
        return name,'По ранее добавленным сериям'
    if len(matched)==1:return next(iter(matched)),'Найдено в библиотеке'
    if matched:return '', 'Есть одноимённые сериалы. Выберите папку с нужным годом.'
    name=sorted(stems)[0][0] if stems else base
    return (f'{name} ({year})' if name and year else name),'По имени папки и файлов'

def search(client,name):
    text,year=title_parts(name.strip())
    if not text:raise ValueError('Введите название для поиска.')
    query={'Name':text}
    if year:query['ProductionYear']=int(year)
    result=client.get('Items/RemoteSearch/Series',**query)
    if not isinstance(result,list):raise ValueError('Неверный ответ Jellyfin')
    found=[]
    for item in result:
        title=re.sub(r'[<>:"/\\|?*\x00-\x1f]+',' ',str(item.get('Name') or ''))
        title=' '.join(title.split()).strip('. ')
        y=str(item.get('ProductionYear') or '')
        if title and YEAR.fullmatch(y):
            full=Choice(f'{title} ({y})')
            raw=str(item.get('OriginalTitle') or item.get('OriginalName') or '')
            full.original=' '.join(re.sub(r'[<>:"/\\|?*\x00-\x1f]+',' ',raw).split()).strip('. ')
            if full not in found:found.append(full)
    return found

def editable(e):
    return not (e.state in (LINKED,ERROR) or e.excluded or e.hold or e.problem or
                (e.original and (e.title,e.number,int(e.excluded))!=e.original))

def proposed(e,season):
    if e.number or not season or not editable(e):return e.number
    if not re.fullmatch(r'(?i)(?:e|серия|episode)?[ ._]*\d{1,3}(?:[ ._-]+(?!\d).*)?',e.rel.stem):return ''
    if re.search(r'(?i)(?:season|сезон|\bs)[ ._-]*\d+|\d+[ ._-]*сезон',str(e.rel.parent)):return ''
    return detect(e.rel,str(season))

def folder_title(choice,rows,folder,names,original):
    """Reuse an existing folder first. Never translate text by guessing."""
    name,year=title_parts(choice)
    if not year:return choice,'Уточните год премьеры'
    existing={e.title for e in rows if e.state==LINKED}
    if len(existing)==1:return next(iter(existing)),'Сохранена папка добавленных серий'
    stems={filename_title(e.rel.stem)[0] for e in rows if not e.hold}
    stems.discard('')
    local=clean(folder.name)[0] if not SEASON.fullmatch(folder.name) else ''
    aliases={key(t) for t in (name,local,*stems) if t}
    matches=[n for n in names if title_parts(n)[1]==year and key(title_parts(n)[0]) in aliases]
    if choice in matches:return choice,'Найдено в библиотеке'
    if len(matches)==1:return matches[0],'Найдено в библиотеке'
    if original:
        source=getattr(choice,'original','')
        if not source and len(stems)==1:
            raw=next(iter(stems))
            if re.search('[a-zA-Z]',raw):source=raw
        if source:return f'{source} ({year})','Оригинал из метаданных или имени файла · проверьте название'
        return str(choice),'Оригинал не найден · проверьте название'
    if re.search('[а-яА-ЯёЁ]',name):return str(choice),'Русское название'
    if re.search('[а-яА-ЯёЁ]',local):return f'{local} ({year})','Название из исходной папки · проверьте совпадение'
    return str(choice),'Русское название не найдено · уточните через Jellyfin'

class Choice(str):
    pass
