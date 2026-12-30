from pathlib import Path
from uuid import uuid4
from PySide6.QtWidgets import (QCheckBox,QSystemTrayIcon,QMessageBox,QInputDialog)
from PySide6.QtGui import QIcon
import inbox
from collection_ui import table,put
from review import READY,parse

def disarm(w):
    w.ui.remove('autoEpoch')
    w.ui.remove('autoRoot')

def settings(w):
    from library_ui import mode
    auto=QCheckBox('Автоимпорт')
    auto.setChecked(bool(w.ui.value('autoEpoch','') and w.minutes))
    auto.setToolTip(w.ui.value('autoRoot','') or 'Только для готовых загрузок из выбранной папки')
    from app import label
    source=label('', 'blue',True)
    def refresh():
        source.setText('Автоимпорт из '+w.ui.value('autoRoot','') if auto.isChecked() else '')
        source.setVisible(auto.isChecked())
    refresh()
    auto.toggled.connect(refresh)
    notify=QCheckBox('Уведомления Windows')
    notify.setChecked(w.ui.value('notifyNew',True,type=bool))
    notify.toggled.connect(lambda on:w.ui.setValue('notifyNew',on))
    def change(on):
        disarm(w)
        if on:
            roots=[f['src'] for f in w.enabled() if f['kind'] in ('Сериалы','Мультсериалы') and f['dst']]
            if not roots:
                QMessageBox.information(w,'Автоимпорт','Укажите источник и папку жёстких ссылок.')
            else:
                root,ok=QInputDialog.getItem(w,'Автоимпорт','Источник только с завершёнными загрузками',roots,0,False)
                if ok and QMessageBox.question(w,'Включить автоимпорт?',root+
                    '\n\nПосле первой полной проверки новые серии знакомых сериалов будут добавляться без запроса по таймеру. '
                    'Нужны два замера без изменений с интервалом от 10 минут. Приостановленная загрузка тоже может выглядеть готовой. '
                    'Выберите папку, куда попадают только готовые файлы. Откат доступен через журнал.',
                    QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes:
                    w.ui.setValue('autoRoot',root)
                    w.ui.setValue('autoEpoch',uuid4().hex)
                    auto.setToolTip(root)
            if not w.ui.value('autoEpoch',''):auto.setChecked(False)
        refresh()
        w.mode_label.setText(mode(w))
    auto.clicked.connect(change)
    return auto,notify,source

def announce(w,text):
    w.log(text)
    if not w.ui.value('notifyNew',True,type=bool) or not QSystemTrayIcon.isSystemTrayAvailable():return
    from desktop import tray
    t=tray(w)
    if t:t.showMessage('ThunderBird',text,QSystemTrayIcon.Information,8000)

def page(w,body):
    from app import add,label,button,row
    def scan():
        w.next_page=7
        w.start()
    if w.worker:return
    add(body,row(button('Проверить папки',scan,'primary'),None,button('Режим работы',lambda:w.navigate(3),'link')))
    import live
    live.board(w,body)
    if not w.result or w.result[1]:
        add(body,label('Выполните полную проверку без ошибок. Первый проход запоминает уже имеющиеся файлы.','muted',True))
        return
    if any(f['kind']=='Фильмы' for f in w.enabled()):
        import watch
        count=len(watch.read(w.history.path,'inventory',{}).get('movie_new',{}))
        if count:add(body,button('Открыть фильмы →',lambda:w.navigate(9),'link'))
    sets=list(inbox.groups(w.review).values())
    fresh=sum(len(g) for g in sets)
    folders=len({rows[0].group for rows in sets})
    add(body,label(f'Очередь импорта     ·     Папок · {folders}     Групп · {len(sets)}     Файлов · {fresh}     Без изменений от 10 минут · {sum(e.stable for g in sets for e in g)}','blue'))
    if getattr(w.review,'qb_error',''):add(body,label(w.review.qb_error,'muted',True))
    if not sets:
        add(body,label('Очередь пуста. Здесь появятся новые сериалы, сезоны и отдельные серии.','muted',True))
        return
    qb=getattr(w.review,'qb',None)
    grid=table(['Папка','Сезоны','Файлы']+(['При проверке папок'] if qb is not None else [])+['Состояние'])
    grid.setMinimumHeight(137)
    grid.verticalHeader().setDefaultSectionSize(32)
    for i,width in enumerate((245,85,70,200)):grid.setColumnWidth(i,width)
    note=label('','muted',True)
    sets.sort(key=lambda rows:(str(rows[0].group).casefold(),min((parse(x.number) or (9999,)) for x in rows)))
    for rows in sets:
        e=rows[0]
        seasons=sorted({parse(x.number)[0] for x in rows if parse(x.number)})
        state='Проверить вручную'
        if not all(x.stable for x in rows):state='Ждём повторной проверки'
        elif all(x.state==READY for x in rows):state='Готово к проверке'
        progress=[]
        if qb is not None:
            status=qb.get(inbox.bucket(w.review,e))
            progress=[status.text if status else 'Нет данных']
            if not status or not status.ready:state='Импорт заблокирован'
        put(grid,Path(e.src,*e.group[1]).name,', '.join(map(str,seasons)) or '—',str(len(rows)),*progress,state)
        from PySide6.QtGui import QColor
        grid.item(grid.rowCount()-1,grid.columnCount()-1).setForeground(QColor('#ffc57a' if 'заблокирован' in state else '#85e3be' if state.startswith('Готово') else '#c6dbec'))
    def selected():return sets[grid.currentRow()]
    def folder():
        e=selected()[0]
        return Path(e.src,*e.group[1])
    def choose(wizard=False,whole=False):
        target=folder()
        rows=selected()
        if whole:
            extras=qb.extra[inbox.bucket(w.review,rows[0])]
            if QMessageBox.question(w,'Расширить проверку?',f'Включить ранее найденные видео из этой раздачи ({len(extras)})? Создание ссылок подтверждается отдельно.',
                QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
            rows=rows+extras
        w.scope={str(Path(e.src)/e.rel) for e in rows}
        w.query=''
        w.filter_idx=1
        w.navigate(4)
        if wizard:
            from identify_ui import offer
            offer(w,target)
    def hide():
        info=qb.get(inbox.bucket(w.review,selected()[0])) if qb is not None else None
        title=str(folder())+'\n'+(info.detail if info else '')+f'\nВыбрано файлов · {len(selected())}'
        if QMessageBox.question(w,'Убрать из новинок?',title+'\nЭти файлы останутся на диске и в разделе «Серии». Автоимпорт для них отменится.',QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes:
            inbox.dismiss(w.history,selected())
            w.draw()
    def explain(*_):
        if grid.currentRow()<0:return
        rows=selected()
        e=rows[0]
        w.last_group=inbox.bucket(w.review,e)
        issue=next((x.note for x in rows if x.state!=READY),None)
        status=qb.get(inbox.bucket(w.review,e)) if qb is not None else None
        if qb is not None and not (status and status.ready):why='Готовность не подтверждена. Повторите проверку после завершения загрузки.'
        elif issue:why=issue
        elif not all(x.stable for x in rows):why='Нужны два замера непустых файлов без изменений с интервалом от 10 минут.'
        elif e.src!=w.ui.value('autoRoot','') or not all(x.armed for x in rows):
            why='Для этой группы нужен ручной импорт.'
        elif not all(inbox.eligible(w.review,x) for x in rows):
            why='Проверьте название, год и номера. Автоимпорт требует точного совпадения с библиотекой.'
        else:why='На следующей проверке по таймеру программа сверит файлы и журнал перед импортом.'
        waiting=[] if w.monitor.stamp and w.ui.value('live',True,type=bool) else getattr(qb,'waiting',{}).get(e.group,[])
        extra='Другие загрузки в папке без совпавших новинок · '+' / '.join(waiting) if waiting else ''
        key=inbox.bucket(w.review,e)
        count=len(getattr(qb,'extra',{}).get(key,()))
        more.setVisible(bool(count))
        more.setText(f'Проверить ещё {count} вместе с новыми')
        wizard_button.setEnabled(qb is None or bool(status and status.ready))
        note.setText('\n'.join(filter(None,[str(folder()),status.detail if status else "",getattr(qb,"summary",{}).get(key,""),why,getattr(e,'lookup_note',''),extra])))
    wizard_button=button('Проверить оформление',lambda:choose(True),'primary')
    more=button('Включить ранее найденные',lambda:choose(True,True))
    grid.currentCellChanged.connect(explain)
    last=getattr(w,'last_group',None)
    idx=next((i for i,g in enumerate(sets) if inbox.bucket(w.review,g[0])==last),0)
    grid.setCurrentCell(idx,0)
    grid.selectRow(idx)
    grid.cellDoubleClicked.connect(lambda *_:choose())
    add(body,grid,note,row(wizard_button,more,button('Открыть серии',choose),None,button('Убрать из новинок',hide)),
        label('Перед импортом проверьте готовность раздачи и номера серий.','muted',True))
