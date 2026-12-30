from pathlib import Path
from datetime import datetime
from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap,QColor,QDesktopServices
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (QFileDialog,QLineEdit,QMessageBox,QDialog,QVBoxLayout,
    QComboBox,QCheckBox,QPlainTextEdit,QHeaderView)
from collection_ui import table,put
from movies_ui import task
from catalog import Client,norm
import release_ui
import simple as s,cartoons,watch,vault,qbt_ui,link_ui,review

def draw(w):
    from app import label,button,add,row,box,ROOT,brief
    db=w.history.path
    port=w.ui.value('serverPort',8096,type=int)
    saved=watch.read(db,s.CACHE,{})
    # Keep background monitoring independent of the screen shown on startup.
    w.simple_source=saved.get('source','')
    source='' if w.simple_welcome else w.simple_source
    import onboarding,onboarding_ui,health_ui
    data=saved.get('files',[])
    w.open_wizard=lambda:onboarding_ui.wizard(w,data)
    root=box(margin=26,spacing=14)
    logo=label('')
    logo.setPixmap(QPixmap(str(ROOT/'assets/bird.png')).scaledToWidth(36,Qt.SmoothTransformation))
    add(root,row(logo,button('ThunderBird',w.about,'brand'),label('  /  Простой режим','muted'),None,
        button("Состояние",lambda:health_ui.dialog(w,True),"link"),
        button('Продолжить распознавание' if watch.read(db,onboarding.PENDING,None) else 'Мастер Jellyfin',w.open_wizard),
        button('Про-режим  →',lambda:w.switch_mode(False),'link'),release_ui.bell(w)))
    w.setCentralWidget(root)
    def show_plan():
        w.simple_welcome=False
        w.draw()
    def analyze(path,extra=None):
        try:
            path=Path(path.strip().strip('"'))
            if extra is None and path.suffix.lower()[1:] in s.core.DEFAULT['extensions'].split() and path.is_file():
                extra=[path]
                path=path.parent
            base,_=s.roots(path)
            s.routes(base,w.data['folders'])
        except ValueError as exc:
            QMessageBox.warning(w,'Папка',str(exc))
            return
        ignored=w.history.ignored()
        if watch.read(db,onboarding.PENDING,None):
            QMessageBox.warning(w,'Мастер','Сначала завершите распознавание в мастере Jellyfin.')
            return
        if any(Path(i)==base or Path(i) in base.parents for i in ignored):
            QMessageBox.warning(w,'Папка','Эта папка исключена в настройках Про-режима.')
            return
        def work(job):
            rows=s.read_files(base,job,extra,ignored)
            snap=None
            warning=''
            try:
                token=getattr(w,'wizard_keys',{}).get(port) or vault.read(port)
                if token:snap=s.metadata(Client(token,port),job)
            except (OSError,ValueError,KeyError):warning='Jellyfin недоступен. Использованы сохранённые данные.'
            return rows,snap,warning
        result=task(w,'Ищем видео в выбранной папке…',work)
        if result is None:return
        rows,snap,warning=result
        if not rows:
            QMessageBox.information(w,'Папка','Видео не найдены. Проверьте папку и исключения.')
            return
        if snap is not None:watch.write(db,'simpleMeta/'+str(port),snap)
        same=w.simple_source and Path(w.simple_source)==base
        combined={r['rel']:r for r in saved['files']} if source and same and extra else {}
        combined.update({r['rel']:r for r in rows})
        combined=dict(sorted(combined.items(),key=lambda x:x[0].casefold()))
        watch.write(db,s.CACHE,dict(source=str(base),files=list(combined.values()),
            edits=saved['edits'] if same else {},stamp=datetime.now().strftime('%d.%m %H:%M'),warning=warning))
        show_plan()
    w.simple_open=analyze
    def choose():
        path=QFileDialog.getExistingDirectory(w,'Где лежат ваши видео?')
        if path:analyze(path)
    if not source:
        hero=box(style='welcome',margin=36,spacing=14)
        entry=QLineEdit()
        entry.setPlaceholderText('Вставьте путь к папке или перетащите её сюда')
        start=button('Выбрать папку',lambda:analyze(entry.text()) if entry.text().strip() else choose(),'primary')
        entry.textChanged.connect(lambda text:start.setText('Показать план' if text.strip() else 'Выбрать папку'))
        entry.returnPressed.connect(start.click)
        add(hero,label('Где лежат ваши видео?','heading'),
            label('Перетащите папку с видео, отдельный сериал, сезон или видеофайл.','muted',True),
            6,row(entry,start),label('Сначала покажем, куда попадёт каждое видео. Оригиналы останутся на месте.','green',True))
        if w.simple_source:
            resume=button('Открыть последний план',show_plan,'link')
            resume.setToolTip(w.simple_source)
            add(hero,row(resume,None))
        add(root,None,hero,10,label('Будущие разделы Jellyfin','title'),row(*[add(box(style='card',margin=18),label(k,'strong')) for k in s.KINDS]),
            label('Используем настроенные папки ссылок. Если их нет, предложим JellyfinMedia рядом с источником.','muted',True),None)
        return
    def welcome():
        w.simple_welcome=True
        w.draw()
    back=button('← Назад',welcome)
    back.setToolTip('Вернуться на главный экран. План останется сохранённым.')
    base,_=s.roots(source)
    try:targets,matched=s.routes(source,w.data['folders'])
    except ValueError as exc:
        add(root,row(back,None),label(str(exc),'muted',True),button('Другая папка',choose),None)
        return
    parents={p.parent for p in targets.values()}
    out=str(next(iter(parents))) if len(parents)==1 else 'Папки по разделам'

    journal=link_ui.journal(w)
    data=saved['files']
    choices=watch.read(db,'animationChoices',{})
    def classify():
        snap=watch.read(db,'simpleMeta/'+str(port),{})
        latest=watch.read(db,'animation/'+str(port),{})
        def date(x):
            try:return datetime.strptime(x.get('time',''),'%d.%m.%Y %H:%M')
            except ValueError:return datetime.min
        if latest and (not snap or date(latest)>date(snap)):
            snap=dict(latest,episodes=snap.get('episodes',{}))
        s.classify(base,data,snap,choices,saved['edits'])
        s.series_context(base,data,matched)
        s.previous_choices(base,data,watch.read(db,'movieChoices',{}))
        onboarding.enrich(data,watch.read(db,'wizard/results/'+norm(source),{}))
        s.preview(source,data,journal,targets)
        data.sort(key=s.plan_order)
    def save():
        clean=[dict(rel=r['rel'],sig=r['sig']) for r in data]
        watch.write(db,s.CACHE,dict(saved,files=clean))
        classify()
        refresh()
    def jelly():
        api=cartoons.connect(w,port)
        if not api:return
        result=task(w,'Получаем жанры из Jellyfin…',lambda job:s.metadata(api,job))
        if result:
            watch.write(db,'simpleMeta/'+str(port),result)
            saved['warning']=''
            save()
    def append():
        paths,_=QFileDialog.getOpenFileNames(w,'Добавить видео',source)
        if paths:analyze(source,paths)
    classify()
    add(root,row(back,label('План медиатеки','heading'),None,button('Другая папка',choose,'link'),
        button('Добавить файлы',append),button('Обновить список',lambda:analyze(source))))
    shown={targets[r['kind']] for r in data if r['kind'] in targets}
    if len(shown)==1:out=str(next(iter(shown)))
    add(root,row(brief(source,360),label(' → ','blue'),brief(str(out),390),None,label('Снимок · '+saved['stamp'],'muted')))
    tiles=[]
    visible=[]
    search=QLineEdit()
    search.setPlaceholderText('Найти по названию или пути')
    filters=QComboBox()
    filters.addItems(['Все видео','К созданию','Без жанра Jellyfin','Требуют решения','Уже добавлены','Пропущены']+list(s.KINDS))
    for k in s.KINDS:
        b=button(k,lambda name=k:filters.setCurrentText('Все видео' if filters.currentText()==name else name),'tile')
        b.setToolTip(str(targets[k]))
        tiles.append(b)
    add(root,row(*tiles),row(search,filters,button('Жанры Jellyfin',jelly,'link')))
    t=table(['Название','Раздел','Серия','Решение','Исходный файл'])
    t.horizontalHeader().setSectionResizeMode(0,QHeaderView.Stretch)
    for i,width in [(1,145),(2,95),(3,184),(4,220)]:t.setColumnWidth(i,width)
    root.layout().addWidget(t,1)
    detail=label('','muted',True)
    detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
    summary=label('','strong')
    def current():
        i=t.currentRow()
        return visible[i] if 0<=i<len(visible) else None
    def select():
        r=current()
        edit.setEnabled(bool(r and r['note']!='В журнале'))
        text='Выберите видео, чтобы увидеть оба пути.'
        if r:text=str(base/r['rel'])+'\n→ '+(r['dst'] or r['note'])
        detail.setText(text)
    def refresh(*args):
        kind=filters.currentText()
        text=search.text().casefold().strip()
        visible.clear()
        t.blockSignals(True)
        t.setUpdatesEnabled(False)
        t.setRowCount(0)
        ready=0
        counts={k:0 for k in s.KINDS}
        for r in data:
            note=r['note']
            why=r['why']
            if r['kind'] in counts:counts[r['kind']]+=1
            if text not in (r['title']+' '+r['rel']).casefold():continue
            show=[True,not note,why in ('По имени','Без жанра') and not note,
                  bool(note and note not in ('В журнале','Пропущено')),note=='В журнале',note=='Пропущено']
            if not (show[filters.currentIndex()] if filters.currentIndex()<6 else kind==r['kind']):continue
            if not note:ready+=1
            visible.append(r)
            put(t,r['title'] or '—',r['kind'],r['num'] or '—',note or why,Path(r['rel']).name)
            t.item(len(visible)-1,3).setForeground(QColor('#9fb2ca' if note=='В журнале' else '#ffcf83' if note or why in ('По имени','Без жанра') else '#63e3bd'))
        for b,k in zip(tiles,s.KINDS):
            b.setText(f'{k}    {counts[k]}')
            b.setChecked(k==kind)
        t.setUpdatesEnabled(True)
        t.blockSignals(False)
        if visible:t.selectRow(0)
        select()
        unknown=s.genre_summary(visible)
        summary.setText(f'Файлов {len(visible)} из {len(data)}'+(f'    ·    Без жанра: {unknown}' if unknown else ''))
        go.setText(f'Создать ссылки ({ready})…')
        go.setEnabled(bool(ready))
    def change():
        r=current()
        if not r or r['note']=='В журнале':return
        dlg=QDialog(w)
        dlg.setWindowTitle('Изменить распределение')
        dlg.resize(480,320)
        lay=QVBoxLayout(dlg)
        combo=QComboBox()
        combo.addItems([*s.KINDS,s.SKIP])
        combo.setCurrentText(r['kind'])
        title=QLineEdit(r['title'])
        num=QLineEdit(r['num'])
        num.setPlaceholderText('Номер серии, например S01E02')
        peers=[v for v in data if v['kind']==r['kind'] and v['title']==r['title'] and v['num'] and v['note']!='В журнале']
        allshow=QCheckBox(f'Применить название и раздел ко всем сериям ({len(peers)})')
        def update():
            serial=combo.currentText() in (s.TV,s.SHOW)
            num.setVisible(serial)
            allshow.setVisible(serial and len(peers)>1 and r in peers and bool(r['title']))
        combo.currentIndexChanged.connect(update)
        update()
        for item in [brief(r['rel'],440),label('Раздел','muted'),combo,label('Название и год','muted'),title,num,allshow]:lay.addWidget(item)
        lay.addWidget(row(button('Сбросить',lambda:dlg.done(2),'link'),None,button('Отмена',dlg.reject),button('Сохранить',dlg.accept,'primary')))
        code=dlg.exec()
        if not code:return
        for v in (peers if allshow.isVisibleTo(dlg) and allshow.isChecked() else [r]):
            if code==2:saved['edits'].pop(v['rel'],None)
            else:saved['edits'][v['rel']]=[v['sig'],combo.currentText(),title.text().strip(),(num.text().strip().upper() if v is r else v['num']) if combo.currentText() in (s.TV,s.SHOW) else '']
        save()
    def scan(sections):
        def work(job):
            token=getattr(w,'wizard_keys',{}).get(port) or vault.read(port)
            if not token:raise ValueError('Ссылки сохранены. Подключите сервер через «Мастер Jellyfin» или запустите сканирование в Jellyfin.')
            return onboarding.refresh_import(onboarding.Server(token,port),sections)
        result=task(w,'Запрашиваем сканирование в Jellyfin…',work,False)
        if result:
            w.log('Jellyfin · '+' '.join(result))
            QMessageBox.information(w,'Jellyfin','\n'.join(result))
    def create():
        if watch.read(db,onboarding.PENDING,None):
            QMessageBox.information(w,'Мастер','Завершите временную индексацию в мастере Jellyfin.')
            return
        plans=[r for r in visible if not r['note']]
        unknown=s.genre_summary(plans)
        dlg=QDialog(w)
        dlg.resize(770,490)
        dlg.setWindowTitle('Все готовые видео')
        lay=QVBoxLayout(dlg)
        lay.addWidget(label(f'Создать {len(plans)} ссылок по текущему списку?','title'))
        lay.addWidget(label('Включены только готовые строки на экране. Исходные видео останутся на месте. Внешние дорожки и субтитры не добавляются.','muted',True))
        listing=QPlainTextEdit()
        listing.setReadOnly(True)
        listing.setPlainText('\n\n'.join(str(base/r['rel'])+'\n→ '+r['dst'] for r in plans))
        lay.addWidget(listing)
        if unknown:lay.addWidget(label('Без жанра Jellyfin: '+unknown,'muted',True))
        ok=QCheckBox('Загрузки завершены, пути проверены'+(', разделы подтверждаю' if unknown else ''))
        lay.addWidget(ok)
        start=button('Создать ссылки',dlg.accept,'primary')
        start.setEnabled(False)
        ok.toggled.connect(start.setEnabled)
        lay.addWidget(row(button('Отмена',dlg.reject),None,start))
        if not dlg.exec():return
        cfg=qbt_ui.config(w)
        result=task(w,'Проверяем файлы…',lambda job:s.apply(source,data,journal,cfg,job,{r['rel'] for r in plans},w.data['folders']),total=len(plans))
        if result is None:return
        receipts,errors=result
        errors.extend(path+' · '+why for state,path,why in receipts if state!='Создано')
        n=sum(state=='Создано' for state,_,_ in receipts)
        msg=f'Создано {n} из {len(plans)}. Осталось {len(plans)-n}.'
        w.log('Простой режим · '+msg)
        boxmsg=QMessageBox(QMessageBox.Information,'Медиатека',msg,QMessageBox.Ok,w)
        if errors:boxmsg.setDetailedText('\n'.join(errors))
        sections=s.created_sections(plans,receipts,targets)
        if sections:
            used=list(dict.fromkeys(sections.values()))
            boxmsg.setInformativeText('Папки для подключения в Jellyfin\n'+ '\n'.join(map(str,used)))
            refresh_button=boxmsg.addButton('Обновить в Jellyfin',QMessageBox.ActionRole)
            op=boxmsg.addButton('Открыть папку',QMessageBox.ActionRole)
        boxmsg.exec()
        if sections and boxmsg.clickedButton()==refresh_button:scan(sections)
        if sections and boxmsg.clickedButton()==op:QDesktopServices.openUrl(QUrl.fromLocalFile(str(used[0])))
        save()
    edit=button('Изменить',change)
    go=button('Создать ссылки…',create,'primary')
    paths=row(detail,edit)
    paths.layout().setStretch(0,1)
    add(root,paths,row(summary,None,go))
    if saved.get('warning'):add(root,label(saved['warning'],'muted'))
    elif any(r['why'] in ('По имени','Без жанра') and not r['note'] for r in data):
        add(root,label('Для анимации нужны жанры Jellyfin. Если карточки нет, выберите видео и нажмите «Изменить».','muted',True))
    for b in tiles:b.setCheckable(True)
    search.textChanged.connect(refresh)
    filters.currentIndexChanged.connect(refresh)
    t.itemSelectionChanged.connect(select)
    t.cellDoubleClicked.connect(lambda *_:change())
    refresh()
