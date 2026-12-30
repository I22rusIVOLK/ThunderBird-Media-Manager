"""Review entire groups even when filtering by their highest bitrate."""
from PySide6.QtWidgets import QComboBox,QLineEdit,QMessageBox,QPlainTextEdit,QFileDialog,QSpinBox
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from collection_ui import table,put
from catalog import norm
from copy import deepcopy
from completion import below,finished
from inspect_ui import reveal
from playback import play
from movies_ui import task,preview
import movies,versions,watch,cartoons,qbt_ui,qbt,vault,diagnostics

def torrents(cfg,rows):
    if not cfg:return {}
    port,user,pw=cfg
    c=qbt.Client(port,user,pw or vault.read(port,'qBittorrent'))
    try:items=c.get('torrents/info')
    finally:c.close()
    result={}
    for e in rows:
        hits=[t for t in items if t.get('content_path') and below(norm(e.src),norm(t['content_path']))]
        if hits:
            result[e.key]=', '.join(qbt.LABELS.get(t.get('state'),t.get('state','—')) for t in hits)
        else:result[e.key]='Нет совпадения пути'
    return result

def page(w,body):
    from app import label,row,button,add
    if w.worker:return
    if not w.result or w.result[1]:
        add(body,label('Для сравнения нужен сохранённый список фильмов.','muted'),button('Открыть фильмы',lambda:w.navigate(9)))
        return
    groups=versions.groups(movies.entries(w,raw=True))
    all_rows=[e for group in groups.values() for e in group]
    if not groups:
        add(body,label('Нет нескольких версий с общим назначением. Проверьте привязку фильмов к Jellyfin.','muted',True),
            row(button('Фильмы',lambda:w.navigate(9)),button('Жанры Jellyfin',lambda:w.navigate(8)),None))
        return
    db=w.history.path
    port=w.ui.value('serverPort',8096,type=int)
    cache='movieStats/'+str(port)
    stats=watch.read(db,cache,{})
    choices=watch.read(db,'movieChoices',{})
    qb={}
    mode=QComboBox()
    mode.addItems(['Битрейт видео','Общий битрейт'])
    filters=QComboBox()
    filters.addItems(['Все группы','Есть максимум','Нет данных','Равный максимум','Без решения','Выбрано'])
    minimum=QSpinBox()
    minimum.setRange(0,1000000)
    minimum.setSuffix(' кбит/с')
    minimum.setSpecialValueText('Любой')
    minimum.setSingleStep(500)
    minimum.setMinimumWidth(132)
    minimum.setToolTip('Группа видна, если хотя бы одна версия достигла порога. Сравниваются все версии.')
    search=QLineEdit()
    search.setPlaceholderText('Название или путь')
    summary=label('','blue',True)
    t=table(['Фильм','кбит/с ↓','Видео','ГиБ','Время','Решение','Источник'])
    for j,width in enumerate([178,101,142,60,78,130]):t.setColumnWidth(j,width)
    t.setMinimumHeight(190)
    t.setAlternatingRowColors(False)
    t.verticalHeader().setDefaultSectionSize(32)
    detail=QPlainTextEdit()
    detail.setReadOnly(True)
    detail.setFixedHeight(94)
    visible=[]
    shown=[]
    def field():return ['video','total'][mode.currentIndex()]
    def rate(e):return versions.num(stats.get(e.key,{}).get(field()))
    def current():
        i=t.currentRow()
        return shown[i] if 0<=i<len(shown) else ([],None)
    def select():
        batch,e=current()
        valid=bool(e and versions.available(batch))
        for b in (play_btn,folder_btn,probe_btn):b.setEnabled(bool(e))
        one.setEnabled(valid)
        both.setEnabled(valid and len({x.uid for x in batch})==len(batch))
        reset.setEnabled(bool(e and versions.key(batch) in choices))
        if not e:
            detail.clear()
            return
        d=stats.get(e.key,{})
        info=' · '.join([d.get('origin','Нажмите «Данные Jellyfin»'),'Видео '+versions.rate(d.get('video')),
            'Общий '+versions.rate(d.get('total'))+' кбит/с','qBittorrent · '+qb.get(e.key,'не проверен')])
        audio=' | '.join(d.get('audio') or []) or 'нет данных'
        warning='' if valid else 'Группа заблокирована. Проверьте журнал и совпадения файлов.\n'
        detail.setPlainText(warning+str(e.src)+'\n'+info+'\nЗвук · '+audio)
    def draw(*_):
        prev=current()[1]
        shown.clear()
        visible.clear()
        t.blockSignals(True)
        t.setRowCount(0)
        q=search.text().strip().casefold()
        pos=0
        count=ready=0
        potential=0
        def ranked(batch):return max(map(rate,batch))
        for batch in sorted(groups.values(),key=lambda g:(-ranked(g),g[0].title.casefold())):
            if not any(q in (x.title+' '+str(x.src)).casefold() for x in batch):continue
            if ranked(batch)<minimum.value()*1000:continue
            chosen=versions.selection(batch,choices)
            best=versions.best(batch,stats,field())
            rates=list(map(rate,batch))
            tie=all(rates) and rates.count(max(rates))>1
            if not [True,best is not None,0 in rates,tie,not chosen,bool(chosen)][filters.currentIndex()]:continue
            visible.append(batch)
            if chosen:count+=1
            if best and not chosen:ready+=1
            for e in sorted(batch,key=rate,reverse=True):
                if prev and prev.key==e.key:pos=len(shown)
                shown.append((batch,e))
                d=stats.get(e.key,{})
                if chosen and e not in chosen and e.uid not in [x.uid for x in chosen]:potential+=d.get('bytes') or 0
                state='Выбрано' if e in chosen else 'Пропуск' if chosen else 'Максимум' if e==best else ''
                if not versions.available(batch):state=e.note if e.note!=versions.DUP else 'Проверить'
                elif not chosen and not best:state='Нет данных' if not rate(e) else 'Равны' if tie and rate(e)==max(rates) else 'Вручную'
                seconds=int(d.get('seconds') or 0)
                duration=f'{seconds//3600}:{seconds//60%60:02}:{seconds%60:02}' if seconds else '—'
                size=f"{d['bytes']/2**30:.2f}" if d.get('bytes') else '—'
                put(t,e.title,versions.rate(rate(e)),' '.join(filter(None,[d.get('resolution'),d.get('codec')])) or '—',size,duration,state,e.src.name)
                t.item(t.rowCount()-1,6).setToolTip(str(e.src))
                if len(visible)%2==0:
                    for col in range(t.columnCount()):t.item(t.rowCount()-1,col).setBackground(QColor('#1b283b'))
                if e in chosen or e==best:t.item(t.rowCount()-1,5).setForeground(QColor('#77e2c5' if e in chosen else '#65ccff'))
        t.blockSignals(False)
        if shown:t.selectRow(pos)
        select()
        summary.setText(f'Групп · {len(visible)} из {len(groups)}    Файлов · {len(shown)}    Решено · {count}    Пропущено по выбору · {potential/2**30:.1f} ГиБ')
        bulk.setText(f'Выбрать максимум ({ready})')
        bulk.setEnabled(bool(ready))
        submit.setEnabled(bool(count))
    def save(updated):
        watch.write(db,'movieChoices',updated)
        choices.clear()
        choices.update(updated)
        if filters.currentIndex()==4 and updated:filters.setCurrentIndex(5)
        draw()
    def choose(action):
        batch,e=current()
        if not e:return
        updated=choices.copy()
        k=versions.key(batch)
        if action=='reset':updated.pop(k,None)
        elif versions.available(batch):updated[k]=[x.key for x in batch] if action=='all' else [e.key]
        save(updated)
    def maximum():
        updated=choices.copy()
        for batch in visible:
            winner=versions.best(batch,stats,field())
            if winner and not versions.selection(batch,choices):updated[versions.key(batch)]=[winner.key]
        save(updated)
    def send():
        picked=[]
        for batch in visible:
            review=deepcopy(batch)
            versions.resolve(review,choices)
            picked.extend(x for x in review if not x.note)
        if picked:preview(w,picked)
    def refresh():
        api=cartoons.connect(w,port)
        if not api:return
        cfg=qbt_ui.config(w)
        def work(job):
            data=versions.fetch(api,all_rows,job)
            try:states=torrents(cfg,all_rows)
            except Exception:states={x.key:'нет ответа' for x in all_rows}
            return data,states
        result=task(w,'Загрузка характеристик Jellyfin…',work)
        if result is None:return
        data,states=result
        qb.clear()
        qb.update(states)
        for e in all_rows:
            if stats.get(e.key,{}).get('origin') not in ('FFprobe','FFprobe + Jellyfin'):
                stats.pop(e.key,None)
                if e.key in data:stats[e.key]=data[e.key]
        watch.write(db,cache,stats)
        draw()
        if not data:QMessageBox.information(w,'Jellyfin','Нет совпадений по путям. Обновите жанры в разделе «Мультфильмы».')
    def scan():
        batch,e=current()
        if not batch:return
        exe=w.ui.value('ffprobe','') or diagnostics.binary()
        if not exe:
            exe,_=QFileDialog.getOpenFileName(w,'Выберите ffprobe.exe','','FFprobe (ffprobe.exe ffprobe)')
            if not exe:return
            w.ui.setValue('ffprobe',exe)
        data=task(w,'Чтение выбранной группы с диска…',lambda job:versions.probe(exe,batch,job))
        if data:
            for k,values in data.items():
                previous=stats.get(k,{})
                for field_name in ('video','total'):
                    if not values.get(field_name) and previous.get(field_name):
                        values[field_name]=previous[field_name]
                        values['origin']='FFprobe + Jellyfin'
            stats.update(data)
            watch.write(db,cache,stats)
            draw()
    bulk=button('Выбрать максимум',maximum,'primary')
    bulk.setToolTip('Сохраняет выбор для видимых групп без решения. Пропускает равные и неизвестные значения.')
    submit=button('Предпросмотр выбранных…',send,'primary')
    one=button('Выбрать эту',lambda:choose('one'))
    both=button('Оставить все версии',lambda:choose('all'))
    reset=button('Сбросить',lambda:choose('reset'),'link')
    probe_btn=button('FFprobe · группа',scan)
    play_btn=button('Смотреть',lambda:play(w,current()[1].src))
    folder_btn=button('В папке',lambda:reveal(w,current()[1].src))
    add(body,row(button('Данные Jellyfin',refresh),mode,label('От'),minimum,None,bulk),
        row(search,filters),summary,t,detail,row(one,both,reset,None,play_btn,folder_btn,probe_btn),
        row(label('Выбор сохраняется локально. Исходные видео остаются на диске.','muted',True),None,submit))
    body.layout().setStretchFactor(t,1)
    t.itemSelectionChanged.connect(select)
    for signal in (mode.currentIndexChanged,filters.currentIndexChanged,minimum.valueChanged,search.textChanged):signal.connect(draw)
    draw()
