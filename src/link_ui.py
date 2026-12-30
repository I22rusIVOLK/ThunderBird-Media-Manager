from PySide6.QtWidgets import (QDialog,QVBoxLayout,QLabel,QPlainTextEdit,QCheckBox,
    QMessageBox,QTableWidget,QTableWidgetItem,QAbstractItemView)
from PySide6.QtCore import Qt
from linkops import Journal,plan,require
from review import READY
import sqlite3

def journal(w):
    return Journal(w.config.parent/'links.sqlite3')

def result(w,rows,status,check=False):
    n=sum(s==status for s,p,note in rows)
    msg=f'{status} — {n} из {len(rows)}'
    extra=[]
    if n and status=='Создано':
        import watch
        watch.write(w.history.path,'serverReview',{})
        w.snapshot=None
        if check:
            from arrival import verify
            text,extra=verify(w,[p for s,p,note in rows if s==status])
            msg+='\n'+text
    w.log(msg)
    dlg=QMessageBox(w)
    dlg.setWindowTitle('Жёсткие ссылки')
    dlg.setText(msg+'\nПодробности сохранены в журнале импорта.')
    dlg.setDetailedText('\n'.join(extra+[f'{s} · {p} {note}' for s,p,note in rows]))
    dlg.exec()
    from pathlib import Path
    if w.result and not w.result[1]:
        folders=set()
        for state,path,_ in rows:
            p=Path(path)
            for f in w.enabled():
                if f['dst'] and f['kind'] in ('Сериалы','Мультсериалы') and Path(f['dst']) in p.parents:
                    folders.add(Path(f['dst'])/p.relative_to(f['dst']).parts[0])
        if folders:w.start(directories=list(folders))
        else:w.draw()
    else:w.draw()

def preview(w,tree):
    from app import button,row
    try:
        require(not w.worker and not w.result[1] and not tree.review.suggestions,'Сначала устраните ошибки и подтвердите путь в настройках. Повторите проверку.')
        entries=tree.selected_entries()
        require(entries,'Выберите серию или группу в списке.')
        tree.review.refresh()
        from qbt import allowed
        pending=[e for e in entries if e.state==READY and getattr(e,'pending',False)]
        blocked=[e for e in pending if not allowed(tree.review,[e])]
        require(not blocked,'qBittorrent не подтвердил готовность выбранной группы. Обновите проверку папок или уточните соответствие путей.')
        plans=[plan(e) for e in entries if e.state==READY]
        require(plans,'Нет готовых серий. Выберите фильтр «Готово».')
        dlg=QDialog(w)
        dlg.setWindowTitle('Импорт в библиотеку Jellyfin')
        dlg.resize(850,510)
        lay=QVBoxLayout(dlg)
        lay.addWidget(QLabel(f'Жёстких ссылок — {len(plans)}   ·   Пропускаем остальные строки — {len(entries)-len(plans)}'))
        info=QPlainTextEdit()
        info.setReadOnly(True)
        info.setPlainText('\n\n'.join(f'{i}. {p.src}\n→ {p.dst}'+('\n⚠ '+tree.review.alerts[str(p.src)] if str(p.src) in tree.review.alerts else '') for i,p in enumerate(plans,1)))
        lay.addWidget(info)
        note=QLabel('Будут созданы папки и ссылки. Изменения содержимого файла видны по обоим путям. Во время импорта не меняйте файлы и папки.')
        note.setWordWrap(True)
        lay.addWidget(note)
        ok=QCheckBox('Загрузки завершены, названия и номера проверены')
        check=QCheckBox('Проверить появление серий в Jellyfin после импорта · нужен сохранённый ключ')
        check.setChecked(w.ui.value('checkImports',True,type=bool))
        lay.addWidget(ok)
        lay.addWidget(check)
        run=button(f'Создать ссылки ({len(plans)})',dlg.accept,'primary')
        run.setEnabled(False)
        ok.toggled.connect(run.setEnabled)
        lay.addWidget(row(button('Отмена',dlg.reject),None,run))
        if dlg.exec() and ok.isChecked():
            w.ui.setValue('checkImports',check.isChecked())
            result(w,journal(w).apply(plans),'Создано',check.isChecked())
    except (ValueError,OSError,sqlite3.Error) as err:
        QMessageBox.warning(w,'Проверьте импорт',str(err)+'\nПеред повтором проверьте журнал и обновите список.')

def show(w):
    from app import button,row
    try:
        require(not w.worker,'Дождитесь завершения проверки.')
        db=journal(w)
        records=db.records()
        dlg=QDialog(w)
        dlg.resize(980,540)
        dlg.setWindowTitle('Журнал импорта')
        lay=QVBoxLayout(dlg)
        lay.addWidget(QLabel('Для возврата номера выберите одну строку «Новый номер». Для отмены импорта выберите строки «Создано».'))
        t=QTableWidget(len(records),4)
        t.setHorizontalHeaderLabels(['Дата и время','Пакет','Статус','Путь в библиотеке'])
        t.setSelectionBehavior(QAbstractItemView.SelectRows)
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.setStyleSheet('QTableWidget{background:#151c29;selection-background-color:#204463;gridline-color:#283445} QHeaderView::section{background:#233044;color:#c7d6ef;padding:6px}')
        for i,width in enumerate([175,95,165,490]):t.setColumnWidth(i,width)
        for i,r in enumerate(records):
            for j,key in enumerate(('ts','batch','state','dst')):
                t.setItem(i,j,QTableWidgetItem(r[key][:8] if j==1 else (r[key][8:10]+'.'+r[key][5:7]+'.'+r[key][:4]+' '+r[key][11:] if j==0 else r[key])))
        lay.addWidget(t)
        details=QPlainTextEdit()
        details.setReadOnly(True)
        details.setMaximumHeight(110)
        lay.addWidget(details)
        def selected():return [records[x.row()] for x in t.selectionModel().selectedRows()]
        def recheck():
            from arrival import verify
            batch=selected()[0]['batch']
            paths=[r['dst'] for r in records if r['batch']==batch and r['state']=='Создано']
            text,_=verify(w,paths,manual=True)
            w.log(text)
            w.statusBar().showMessage(text,10000)
            dlg.reject()
        check_batch=button('Проверить пакет в Jellyfin',recheck)
        check_batch.setEnabled(False)
        def update():
            check_batch.setEnabled(len(selected())==1 and selected()[0]['state']=='Создано')
            details.setPlainText('\n'.join(f"{r['src']}\n→ {r['dst']}\n{r['note']}" for r in selected()))
            renaming=len(selected())==1 and selected()[0]['state']=='Новый номер'
            undo.setText('Вернуть прежний номер' if renaming else 'Откатить выбранные')
            undo.setEnabled(renaming or bool(selected()) and all(r['state']=='Создано' for r in selected()))
        undo=button('Откатить выбранные',dlg.accept,'danger')
        undo.setEnabled(False)
        t.itemSelectionChanged.connect(update)
        lay.addWidget(row(button('Закрыть',dlg.reject),check_batch,None,undo))
        if dlg.exec() and selected():
            items=selected()
            if len(items)==1 and items[0]['state']=='Новый номер':
                import correction
                item=items[0]
                msg='Вернуть прежнее имя ссылки?\n\nСейчас · '+item['dst']+'\n'+item['note']
                if QMessageBox.question(w,'Откат номера',msg,QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes:
                    result(w,correction.undo(db,item['id']),'Отменено')
                return
            confirm=QMessageBox(QMessageBox.Question,'Откат импорта',f'Удалить выбранные ссылки из библиотеки ({len(items)})? Исходники сохранятся.',QMessageBox.Yes|QMessageBox.No,w)
            confirm.setDetailedText('\n'.join(r['dst'] for r in items))
            confirm.setDefaultButton(QMessageBox.No)
            if confirm.exec()==QMessageBox.Yes:result(w,db.undo([r['id'] for r in items]),'Отменено')
    except (ValueError,OSError,sqlite3.Error) as err:QMessageBox.warning(w,'Журнал импорта',str(err))
