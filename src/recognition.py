"""Conservative local naming rules; no files are renamed."""
import re
from collections import defaultdict
from pathlib import Path

SEASON = re.compile(r'^(?:season|сезон|s)[ ._-]*(\d{1,3})(?:$|\s+.*$)', re.I)


def nested_root(paths):
    parents=set()
    for rel in paths:
        parts=rel.parts
        if len(parts)>=3 and SEASON.fullmatch(parts[1]):
            return None
        if len(parts)>=4 and SEASON.fullmatch(parts[2]):
            parents.add(parts[0])
    if len(parents)==1:
        name=next(iter(parents))
        if name.casefold() in ('сериалы','мультсериалы','series','shows','tv','tv shows','tvshows'):
            return name
    return None


def category(p):
    for part in p.parts[:-1]:
        if re.fullmatch(r'(?i)video_ts',part):return 'DVD · части диска'
        if re.match(r'(?i)^(bonus|extras?|бонусы|допы)(?:$|[ ._-])',part):return 'Допматериалы'
        if re.fullmatch(r'(?i)specials?|спецвыпуски',part):return 'Спецвыпуски'
    if re.search(r'(?i)(?:^|[\W_])(?:sample|сэмпл|трейлер|trailer|заставка)(?:$|[\W_])',p.stem):
        return 'Трейлер, сэмпл или заставка'
    if re.search(r'(?i)s\d+[ ._-]*e0+(?!\d)|se0e0',p.stem):return 'Нулевая серия · уточните номер'
    return ''


def season_hint(p, number):
    if not number:return ''
    for part in reversed(p.parts[1:-1]):
        if re.match(r'(?i)^сезон\s*\d+[,.]\d',part):
            return 'Нестандартный сезон · проверьте мини-сериал отдельно'
        m=SEASON.fullmatch(part)
        if m:
            if int(m[1])!=int(number.split('E')[0][1:]):
                return f'В папке сезон {int(m[1])}, в имени {number} · проверьте номер'
            break
    return ''


def renumber(entries,parse,code):
    groups=defaultdict(lambda:defaultdict(list))
    for e in entries:
        n=parse(e.number)
        if n and n[0]>0 and not e.hold:
            groups[e.group][n[0]].append((n[1],n[2],e))
    for seasons in groups.values():
        if len(seasons)<2 or sorted(seasons)!=list(range(1,max(seasons)+1)):continue
        proposed=[]
        previous=0
        for season in sorted(seasons):
            rows=sorted(seasons[season],key=lambda x:x[0])
            if len(rows)<2 or rows[0][0]!=previous+1:break
            offset=previous
            for b,c,e in rows:
                if b!=previous+1:break
                if offset:proposed.append((e,code(season,b-offset,c-offset)))
                previous=c
            else:continue
            break
        else:
            for e,new in proposed:
                if not e.state:
                    e.hint='Сквозная нумерация · '+e.number+' → '+new
                    e.number=new


def match_title(raw,stem,lookup,dst,key,guess):
    aliases={'докторхаус':'House (2004)','шоуфраяилори':'A Bit of Fry and Laurie (1989)',
        'аватарлегендаобаанге2005г':'Avatar The Last Airbender (2005)',
        'маркополо2014г':'Marco Polo (2014)'}
    text=guess(raw)
    alias=aliases.get(key(text))
    if alias and lookup.get((dst,key(alias))):return alias
    choices=lookup.get((dst,key(text)),set())
    if not choices:
        prefix=re.split(r'(?i)(?<!\d)s\d{1,3}[ ._-]*e\d+',stem,1)[0].strip(' ._-')
        if prefix and prefix!=stem:
            choices=lookup.get((dst,key(prefix)),set())
    return next(iter(choices)) if len(choices)==1 else ('' if choices else text)
