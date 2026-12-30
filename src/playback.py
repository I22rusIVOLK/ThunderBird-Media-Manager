"""Explicit playback of local videos and advisory episode checks."""
from collections import defaultdict
from pathlib import Path
from statistics import median
import os
import re
from core import DEFAULT,windows_scan_path
from review import parse,code,OMIT,ERROR

def launch(path):
    p=Path(path)
    if not p.is_absolute() or p.suffix.lower()[1:] not in DEFAULT['extensions'].split() or ':' in p.name:
        raise ValueError('Выберите один видеофайл поддерживаемого формата.')
    actual=str(p)
    if os.name=='nt' and (len(actual)>=260 or any(x.endswith(('.',' ')) for x in p.parts)):
        actual=windows_scan_path(actual)
    if not os.path.isfile(actual):raise ValueError('Файл недоступен — '+str(p))
    if os.name=='nt':
        os.startfile(actual,'open')
    else:
        from PySide6.QtGui import QDesktopServices
        from PySide6.QtCore import QUrl
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(actual)):
            raise ValueError('Не удалось запустить проигрыватель.')

def play(parent,path):
    from PySide6.QtWidgets import QMessageBox
    try:launch(path)
    except (OSError,ValueError) as err:
        QMessageBox.warning(parent,'Просмотр видео',str(err)+'\nПроверьте доступ к файлу и приложение по умолчанию.')

def selected(parent,tree):
    rows=tree.selected_entries()
    if len(rows)!=1:
        parent.statusBar().showMessage('Выберите одну серию для просмотра',3500)
        return
    play(parent,Path(rows[0].src)/rows[0].rel)

def season(e):
    if e.state in (OMIT,ERROR):return
    n=parse(e.number)
    if n and n[0]:return e.group,e.title.casefold(),n[0]
    if not e.number and e.hold.startswith('Нулевая'):
        m=re.search(r'(?i)s(\d+)[ ._-]*e0+(?!\d)',e.rel.stem)
        if m and int(m[1]):return e.group,e.title.casefold(),int(m[1])

def findings(entries,media):
    from diagnostics import source
    groups=defaultdict(list)
    for e in entries:
        k=season(e)
        if k:groups[k].append(e)
    out={}
    for (_,_,s),rows in groups.items():
        numbers=set()
        durations=defaultdict(list)
        for e in rows:
            n=parse(e.number)
            if not n:continue
            numbers.update(range(n[1],n[2]+1))
            sec=media.get(source(e),{}).get('seconds')
            if n[1]==n[2] and sec and sec>0:durations[n[1]].append(sec)
        for e in rows:
            n=parse(e.number)
            path=source(e)
            if not n:
                out[path]='Нулевая серия. '+('Проверьте '+code(s,1) if 1 not in numbers and 2 in numbers else 'Возможно, спецвыпуск.')
                continue
            if n[1]!=n[2]:continue
            sec=media.get(path,{}).get('seconds')
            other=[median(v) for i,v in durations.items() if i!=n[1]]
            if not sec or len(other)<3:continue
            typical=median(other)
            if not 1.7<=sec/typical<=2.4:continue
            if sum(abs(t-typical)<=typical*.25 for t in other)<len(other)*.65:continue
            nextnum=n[1]+1
            if nextnum in numbers:
                reason='Следующий номер уже есть. Возможен длинный выпуск.'
            else:
                clue='Пропуск в сезоне' if nextnum+1 in numbers else 'Возможный двойной финал'
                reason=f'{clue}. Проверьте {code(s,n[1],nextnum)}.'
            out[path]=f'{sec/60:.0f} мин при обычных {typical/60:.0f}. '+reason
    return out
