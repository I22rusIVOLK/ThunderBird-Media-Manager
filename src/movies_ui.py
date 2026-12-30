"""Film inventory screen. Only an explicit confirmation submits a batch."""
from pathlib import Path
from copy import deepcopy
import sqlite3
from collections import Counter,defaultdict
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QCheckBox,QComboBox,QDialog,QFileDialog,QLineEdit,
    QMessageBox,QProgressBar,QTabWidget,QPlainTextEdit,QTableWidget,QVBoxLayout)
from collection_ui import table,put,Wait
from cartoons import Fetch
import movies,watch,qbt_ui,link_ui

def configure(w):
    from app import Editor
    first=next((f for f in w.enabled() if f['kind']=='Сериалы'),{})
    src=Path(first.get('src') or 'E:/Сериалы').parent/'Фильмы'
    dst=Path(first.get('dst') or str(src.parent/'JellyfinMedia'/'Сериалы')).parent/'Фильмы'
    dlg=Editor(w,dict(kind='Фильмы',src=str(src),dst=str(dst)))
    dlg.kind.setEnabled(False)
    while dlg.exec():
        data=deepcopy(w.data)
        data['folders'].append(dlg.data())
        if w.commit(data,'Добавлена папка фильмов'):break
    dlg.deleteLater()

class BatchWait(Wait):
    cancelled=False
    def reject(self):
        self.cancelled=True
        super().reject()

class ImportJob(Fetch):
    completed=Signal(int)

def task(w,caption,work,can_cancel=True,*,total=0):
    from app import label,button
    dlg=BatchWait(w)
    dlg.setWindowTitle('Медиатека')
    dlg.setMinimumWidth(420)
    layout=QVBoxLayout(dlg)
    dlg.message=label(caption)
    layout.addWidget(dlg.message)
    job=dlg.job=ImportJob(dlg)
    if total:
        bar=QProgressBar()
        bar.setRange(0,total)
        bar.setValue(0)
        bar.setFormat('%v из %m · %p%')
        job.completed.connect(bar.setValue)
        layout.addWidget(bar)
        if can_cancel:layout.addWidget(label('При остановке текущий сериал или группа файлов будут обработаны до конца.','muted',True))
    if can_cancel:layout.addWidget(button('Остановить',dlg.reject))
    def run():
        try:return work(job)
        except (ValueError,OSError,sqlite3.Error) as exc:raise ValueError(str(exc))
        except Exception as exc:raise ValueError('Ошибка операции · '+type(exc).__name__)
    job.work=run
    job.progress.connect(dlg.message.setText)
    job.finished.connect(dlg.accept)
    job.start()
    dlg.exec()
    job.wait()
    dlg.deleteLater()
    if not total and dlg.cancelled:return
    if job.data is None:QMessageBox.warning(w,dlg.windowTitle(),job.error)
    return job.data

def preview(w,rows):
    from app import label,row,button
    cfg=qbt_ui.config(w)
    data=deepcopy(w.data)
    journal=link_ui.journal(w)
    def collect(job):
        from dataclasses import replace
        blocked=movies.active(cfg)
        checked=[]
        groups=defaultdict(list)
        for i,e in enumerate(rows):
            if job.isInterruptionRequested():return [],[]
            if i%10==0:job.progress.emit(f'Проверка выбранных файлов · {i+1} из {len(rows)}')
            plan,reason=None,e.note
            if not reason:
                try:plan=movies.prepare(e,data,blocked)
                except (OSError,ValueError) as exc:reason=str(exc)
            checked.append((e,plan,reason))
            if getattr(e,'version',False):groups[e.dst.parent].append((e,plan,reason))
        ready,errors=[],[]
        for item in checked:
            e=item[0]
            batch=groups.pop(e.dst.parent,[]) if getattr(e,'version',False) else [item]
            incomplete=any(p is None for _,p,_ in batch)
            for entry,p,reason in batch:
                category=entry.category or 'Не определён'
                if incomplete:
                    errors.append((category,entry.src,reason or 'Неполная группа версий'))
                else:
                    if len(batch)>1:
                        p=replace(p,siblings=tuple((q.dst.name,q.signature) for _,q,_ in batch if q is not p))
                    ready.append((category,p))
        return ready,errors
    result=task(w,'Проверка путей и готовности…',collect)
    if not result:return
    ready,errors=result
    dlg=QDialog(w)
    dlg.setWindowTitle('Предпросмотр · жёсткие ссылки')
    dlg.resize(920,625)
    layout=QVBoxLayout(dlg)
    counts=Counter(c for c,_ in ready)
    categories=[movies.FILM,movies.CARTOON,movies.SHOW]
    layout.addWidget(label('Готово по разделам     '+'      '.join(f'{c} · {counts[c]}' for c in categories)))
    section=QComboBox()
    section.addItem('Все разделы')
    section.addItems(categories)
    if any(c=='Не определён' for c,_,_ in errors):section.addItem('Не определён')
    layout.addWidget(row(label('Раздел для импорта'),section,None,label(f'Всего выбрано · {len(rows)}')))
    tabs=QTabWidget()
    text,skips=QPlainTextEdit(),QPlainTextEdit()
    text.setObjectName('readyPaths')
    for box in (text,skips):
        box.setReadOnly(True)
        tabs.addTab(box,'')
    layout.addWidget(tabs)
    plans=[]
    layout.addWidget(label('Создаются только ссылки на видео. Внешние субтитры и звуковые дорожки остаются в источнике. Старые пути и настройки Jellyfin сохраняются.','muted',True))
    ok=QCheckBox('Загрузки завершены, названия и пути проверены')
    layout.addWidget(ok)
    go=button(f'Создать ссылки ({len(plans)})',dlg.accept,'primary')
    go.setEnabled(False)
    ok.toggled.connect(lambda v:go.setEnabled(v and bool(plans)))
    layout.addWidget(row(button('Отмена',dlg.reject),None,go))
    def refresh():
        category=section.currentText() if section.currentIndex() else None
        plans[:]=[p for c,p in ready if not category or c==category]
        excluded=[(src,r) for c,src,r in errors if not category or c==category]
        tabs.setTabText(0,f'Готово · {len(plans)}')
        tabs.setTabText(1,f'Пропуск · {len(excluded)}')
        text.setPlainText('\n\n'.join(f'{p.src}\n→ {p.dst}' for p in plans) or 'Нет файлов для импорта')
        reasons=Counter(r for _,r in excluded)
        summary='\n'.join(f'{r} · {n}' for r,n in reasons.most_common())
        details='\n\n'.join(f'{r}\n{src}' for src,r in sorted(excluded,key=lambda pair:pair[1]))
        skips.setPlainText(summary+'\n\n'+details if excluded else 'Пропусков нет')
        ok.setChecked(False)
        ok.setEnabled(bool(plans))
        go.setText(f'Создать ссылки ({len(plans)})')
        tabs.setCurrentIndex(0 if plans else 1)
    section.currentIndexChanged.connect(refresh)
    refresh()
    confirm=dlg.exec()
    dlg.deleteLater()
    if not confirm or not plans or not ok.isChecked():return
    def execute(job):
        blocked=movies.active(cfg)
        if any(movies.completion.below(movies.norm(p.src),b) for p in plans for b in blocked):
            raise ValueError('Состояние загрузок изменилось. Повторите предпросмотр.')
        return journal.apply(plans,stop=job.isInterruptionRequested,progress=job.completed.emit)
    receipts=task(w,'Создание ссылок с записью в журнал…',execute,total=len(plans))
    if receipts is not None:
        count=sum(state=='Создано' for state,_,_ in receipts)
        rest=len(plans)-len(receipts)
        status='Импорт остановлен' if rest else 'Импорт завершён'
        msg=(f'{status} · создано {count} из {len(plans)} · пропусков {sum(r[0]=="Пропуск" for r in receipts)}'
             f' · проверить {sum(r[0]=="Проверить" for r in receipts)} · не обработано {rest}. Подробности и откат доступны в журнале.')
        w.log(msg)
        QMessageBox.information(w,'Результат',msg)
    w.draw()

def page(w,body):
    from app import add,label,button,row
    def scan():
        w.next_page=9
        w.start()
    def manual():
        paths,_=QFileDialog.getOpenFileNames(w,'Выберите видео в папке фильмов',sources[0]['src'],'Видео ('+' '.join('*.'+x for x in w.data['extensions'].split())+')')
        if paths:
            w.next_page=9
            w.start(movie_paths=paths)
    sources=[f for f in w.enabled() if f['kind']==movies.FILM]
    if w.worker:return
    add(body,row(button('+ Папка фильмов',lambda:configure(w)),button('Проверить папки',scan,'primary') if w.enabled() else None,
                 None,button('Жанры Jellyfin →',lambda:w.navigate(8),'link')))
    if not sources:
        add(body,label('Добавьте папку фильмов. Затем один раз проверьте папки фильмов и сериалов.','muted',True))
        return
    if not w.result or w.result[1]:
        add(body,label('Для первого списка нажмите «Проверить папки». После успешной проверки список сохранится в профиле.','muted',True))
        return
    records=movies.entries(w)
    search=QLineEdit()
    search.setPlaceholderText('Название или путь')
    filters=QComboBox()
    filters.addItems(['Все видео','Новые фильмы','Фильмы','Мультфильмы','Мультсериалы','Проверить','В журнале'])
    reasons=QComboBox()
    reasons.setObjectName("movieReasons")
    summary=label('','blue',True)
    t=table(['Название или файл','Раздел','Состояние','Исходный файл'])
    t.setSelectionMode(QTableWidget.ExtendedSelection)
    t.setMinimumHeight(285)
    for i,size in enumerate([256,143,190]):t.setColumnWidth(i,size)
    detail=QPlainTextEdit()
    detail.setReadOnly(True)
    detail.setFixedHeight(81)
    visible=[]
    def chosen():return [visible[index.row()] for index in t.selectionModel().selectedRows()]
    def select():
        rows=chosen()
        edit.setEnabled(len(rows)==1 and rows[0].category!=movies.SHOW)
        run.setEnabled(bool(rows))
        if len(rows)!=1:detail.setPlainText(f'Выбрано · {len(rows)}');return
        x=rows[0]
        detail.setPlainText(str(x.src)+'\n→ '+(str(x.dst) if x.relative.parts else x.note)+('\n'+x.note if x.relative.parts and x.note else ''))
    def refresh():
        t.blockSignals(True)
        visible.clear()
        t.setRowCount(0)
        q=search.text().casefold().strip()
        subset=[]
        for e in records:
            if not [True,e.new and e.note!='В журнале',e.category==movies.FILM,e.category==movies.CARTOON,
                    e.category==movies.SHOW,bool(e.note and e.note not in ('В журнале','Другая версия выбрана')),e.note=='В журнале'][filters.currentIndex()]:continue
            if q not in (e.title+' '+str(e.src)).casefold():continue
            subset.append(e)
        from collections import Counter
        notes=Counter(e.note for e in subset if e.note and e.note not in ('В журнале','Другая версия выбрана'))
        current=reasons.currentData()
        reasons.blockSignals(True)
        reasons.clear()
        reasons.addItem('Все состояния','')
        reasons.addItem(f'Нужно уточнить · {sum(notes.values())}','*')
        for note,count in sorted(notes.items()):reasons.addItem(f'{note} · {count}',note)
        if current:reasons.setCurrentIndex(max(0,reasons.findData(current)))
        reasons.blockSignals(False)
        reason=reasons.currentData()
        for e in subset:
            if reason=='*' and e.note not in notes:continue
            if reason not in ('','*') and e.note!=reason:continue
            visible.append(e)
            put(t,e.title or e.src.stem,e.category or 'Не определён',e.note or ('Новое' if e.new else 'К предпросмотру'),e.src.name)
        issues=sum(e.note in notes for e in visible)
        summary.setText(f'Всего файлов · {len(records)}     Показано · {len(visible)}     Из них уточнить · {issues}     К предпросмотру · {sum(not e.note for e in visible)}')
        t.blockSignals(False)
        select()
    def change():
        e=chosen()[0]
        dlg=QDialog(w)
        dlg.setWindowTitle('Фильм · локальная правка')
        layout=QVBoxLayout(dlg)
        layout.addWidget(label(e.src.name,'muted',True))
        name=QLineEdit(e.title or e.src.stem)
        name.setMinimumWidth(460)
        layout.addWidget(label('Название (год)'))
        layout.addWidget(name)
        kind=QComboBox()
        kind.addItems(['По данным Jellyfin',movies.FILM,movies.CARTOON])
        kind.setCurrentText(e.category)
        layout.addWidget(kind)
        layout.addWidget(row(button('Отмена',dlg.reject),None,button('Сохранить',dlg.accept,'primary')))
        if dlg.exec():
            edits=watch.read(w.history.path,'movieEdits',{})
            if kind.currentIndex():edits[e.key]=[name.text().strip(),kind.currentText()]
            else:edits.pop(e.key,None)
            watch.write(w.history.path,'movieEdits',edits)
            records[:]=movies.entries(w)
            refresh()
        dlg.deleteLater()
    edit=button('Изменить',change)
    run=button('Предпросмотр выбранных…',lambda:preview(w,chosen()),'primary')
    add(body,row(search,filters,reasons,button('+ Добавить файлы',manual)),summary,t,detail,
        row(edit,button('Выбрать все видимые',t.selectAll),None,run),
        label('Жанры берутся из раздела «Мультфильмы». Мультсериалы показаны по сериям. Предпросмотр обращается к выбранным файлам.','muted',True))
    body.layout().setStretchFactor(t,1)
    t.itemSelectionChanged.connect(select)
    reasons.currentIndexChanged.connect(refresh)
    filters.currentIndexChanged.connect(refresh)
    search.textChanged.connect(refresh)
    refresh()
