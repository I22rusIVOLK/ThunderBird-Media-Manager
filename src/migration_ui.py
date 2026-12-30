from copy import deepcopy
from PySide6.QtWidgets import QDialog,QVBoxLayout,QMessageBox,QPlainTextEdit
from app import button,row,label
from collection_ui import table,put
from movies_ui import task
import cartoons,link_ui,migration as m

def manage(w):
    dlg=QDialog(w)
    dlg.setWindowTitle('Мультсериалы · сверка и перенос')
    dlg.resize(1000,655)
    layout=QVBoxLayout(dlg)
    journal=link_ui.journal(w)
    data=deepcopy(w.data)
    api=None
    files={}
    routes={}
    reports={}
    keys=[]
    def chosen():
        i=t.currentRow()
        return keys[i] if 0<=i<len(keys) else None
    def select():
        f=chosen()
        n=len(m.eligible(files,reports,routes))
        bulk.setText(f'Перенести готовые ({n})…')
        bulk.setEnabled(bool(n))
        count=len(m.group(routes,f))
        rollback.setText(f'Откат партии ({count})…')
        rollback.setEnabled(bool(count))
        undo.setEnabled(f in routes)
        move.setEnabled(f in reports and reports[f][0] and f not in routes)
        if not f:
            detail.clear()
            return
        text=[f'Старый каталог · {f}',f'Остаётся · {m.target(f)}']
        if f in reports:
            ok,n,card,found,title,missing=reports[f]
            text.append(f'Карточка в «Сериалах» · {"есть" if card else "нет"}    Файлов по старым путям · {n}')
            if not ok:text.append('Нет одной однозначной карточки или ссылки в Jellyfin. Проверьте индексацию.')
            if missing:text.extend(['Нет однозначного совпадения']+missing)
        if f in routes:text.append('Откат вернёт старые ссылки и прежнее состояние .ignore.')
        detail.setPlainText('\n'.join(text))
    def refresh(focus=None):
        routes.clear()
        routes.update(m.active(journal.path))
        files.clear()
        files.update(m.inventory(journal,data))
        for f,(payload,_) in routes.items():files.setdefault(f,payload['files'])
        keys[:]=sorted(files)
        t.blockSignals(True)
        t.setRowCount(0)
        for f in keys:
            old=new='—'
            state='Нет сверки'
            if f in reports:
                ok,n,card,found,title,missing=reports[f]
                old=str(n)
                new=f'{found} / {len(files[f])}'
                state=('Есть в обеих' if n or card else 'Только в новой') if ok else 'Проверить'
            if f in routes:
                state=('Нужен откат' if routes[f][1]=='pending' else 'Перенесён · '+state)
                if routes[f][1]=='done' and f in reports and ok and (n or card):state='Ожидает обновления'
            put(t,f.name,str(len(files[f])),old,new,state)
        t.blockSignals(False)
        if keys:t.selectRow(keys.index(focus) if focus in keys else 0)
        info.setText(f'По журналу · {len(keys)} сериалов    Файлов · {sum(map(len,files.values()))}    Сверено · {len(reports)}')
        select()
    def scan(reuse=False):
        nonlocal api
        focus=chosen()
        reports.clear()
        refresh(focus)
        if not reuse or api is None:api=cartoons.connect(w,w.ui.value('serverPort',8096,type=int))
        if api is None:return
        report=task(dlg,'Сверка путей в Jellyfin…',lambda job:m.audit(api,files,job.progress.emit,job.isInterruptionRequested))
        if report is not None:reports.update(report)
        refresh(focus)
    def action(revert,many=False):
        f=chosen()
        if f is None:return
        errors=[]
        if revert:
            selected=m.group(routes,f) if many else {f:routes[f][0]}
            plans={p:(v['files'],v) for p,v in selected.items()}
            caption='Восстановить ссылки'
            desc='Вернуть старые ссылки и прежнее состояние .ignore для указанных сериалов?'
        else:
            selection=m.eligible(files,reports,routes) if many else {f:files[f]}
            result=task(dlg,'Проверка ссылок…',lambda job:m.prepare_many(journal,data,selection,job))
            if result is None:return
            plans,errors=result
            caption='Перенести в «Мультсериалы»'
            desc='Убрать старые жёсткие ссылки из «Сериалов», их пустые папки и метки .ignore ThunderBird?'
        if not plans:
            QMessageBox.warning(dlg,'Нет готовых сериалов',chr(10).join(errors) or 'Повторите сверку.')
            return
        total=sum(len(v[0]) for v in plans.values())
        if not many:f=next(iter(plans))
        elif f not in plans:f=next(iter(plans))
        names=[f'{p.name} · {len(v[0])}' for p,v in plans.items()]
        lines=[str(p/r) for p,v in plans.items() for r in v[0]]
        summary=f'Сериалов · {len(plans)}    Ссылок · {total}    Пропущено при проверке · {len(errors)}'
        box=QMessageBox(QMessageBox.Question,caption,summary+'\n'+desc,QMessageBox.Yes|QMessageBox.No,dlg)
        box.setDefaultButton(QMessageBox.No)
        box.setInformativeText(('Список в подробностях' if many else str(f))+'\nОригиналы и ссылки в «Мультсериалах» сохранятся.')
        box.setDetailedText('\n'.join(errors+names+['']+lines))
        if box.exec()!=QMessageBox.Yes:return
        result=task(dlg,caption,lambda job:m.execute_many(journal,data,plans,job,api,undo=revert),total=total)
        reports.clear()
        refresh(f)
        if result is None:return
        done,failed=result
        errors.extend(failed)
        msg=f'{caption} · выполнено {len(done)} из {len(plans)} · ссылок {sum(len(plans[p][0]) for p in done)}'
        if len(done)+len(failed)<len(plans):msg+=' · операция остановлена'
        w.log(msg)
        if api is not None:scan(True)
        if not revert and done:
            confirmed=sum(1 for p in done if reports.get(p,())[:3]==(True,0,False))
            msg+=f'\nТолько в новой медиатеке · {confirmed} из {len(done)}'
            if confirmed<len(done):msg+='\nПосле обновления «Сериалов» повторите сверку.'
        if revert and done:msg+='\nПосле обновления «Сериалов» проверьте восстановленные карточки.'
        if errors:msg+='\nТребуют проверки · '+str(len(errors))+'\n'+'\n'.join(errors[:3])
        resultbox=QMessageBox(QMessageBox.Warning if errors else QMessageBox.Information,'Результат',msg,QMessageBox.Ok,dlg)
        if errors:resultbox.setDetailedText('\n'.join(errors))
        resultbox.exec()
    info=label('','blue')
    layout.addWidget(row(button('Сверить с Jellyfin',scan,'primary'),info,None))
    layout.addWidget(label('Сверка читает журнал и данные сервера. Партия включает только полные совпадения в обеих медиатеках. Откат относится к партии выбранной строки.','muted',True))
    t=table(['Папка мультсериала','Журнал','Сериалы','Мультсериалы','Состояние'])
    for i,width in enumerate([315,90,100,150]):t.setColumnWidth(i,width)
    layout.addWidget(t,1)
    detail=QPlainTextEdit()
    detail.setReadOnly(True)
    detail.setFixedHeight(125)
    layout.addWidget(detail)
    move=button('Проверить и перенести…',lambda:action(False),'primary')
    undo=button('Восстановить…',lambda:action(True))
    bulk=button('Перенести готовые…',lambda:action(False,True),'primary')
    rollback=button('Откат партии…',lambda:action(True,True))
    layout.addWidget(row(button('Закрыть',dlg.reject),None,undo,rollback,move,bulk))
    t.itemSelectionChanged.connect(select)
    refresh()
    dlg.exec()
    dlg.deleteLater()
