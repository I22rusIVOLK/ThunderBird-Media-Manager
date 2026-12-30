"""Catalog drilldown and library diagnostics."""
import sqlite3
from pathlib import Path
from PySide6.QtCore import Qt,QThread,Signal
from PySide6.QtWidgets import (QApplication,QCheckBox,QComboBox,QDialog,QHeaderView,QInputDialog,QLineEdit,
    QMenu,QMessageBox,QPlainTextEdit,QTableWidget,QTableWidgetItem,QTabWidget,QVBoxLayout)
from collection_data import track_key,annotated,targets,backup,shows,media,problems,fetch_tmdb,missing
from review import parse,code
from playback import play
from inspect_ui import reveal

def save_backup(w):
    w.ui.sync()
    try:
        dest=backup(w.config.parent)
        QMessageBox.information(w,'Резервная копия',str(dest or 'Нет настроек для копирования'))
    except (OSError,ValueError,sqlite3.Error) as exc:QMessageBox.warning(w,'Ошибка копирования',str(exc))

def table(columns):
    t=QTableWidget(0,len(columns))
    t.setHorizontalHeaderLabels(columns)
    t.verticalHeader().hide()
    t.setSelectionBehavior(QTableWidget.SelectRows)
    t.setSelectionMode(QTableWidget.SingleSelection)
    t.setEditTriggers(QTableWidget.NoEditTriggers)
    t.setShowGrid(False)
    t.setAlternatingRowColors(True)
    t.setStyleSheet('QTableWidget {background:#131b29;alternate-background-color:#192434;border:0} QHeaderView::section{background:#243148;color:white;padding:7px;border:0}')
    t.horizontalHeader().setStretchLastSection(True)
    t.verticalHeader().setDefaultSectionSize(38)
    return t

def put(t,*values):
    i=t.rowCount()
    t.insertRow(i)
    for j,value in enumerate(values):
        cell=QTableWidgetItem(value)
        cell.setToolTip(value)
        t.setItem(i,j,cell)

class Lookup(QThread):
    progress=Signal(str)
    def run(self):
        try:self.data=fetch_tmdb(self.series,self.token,self.progress.emit,self.isInterruptionRequested)
        except Exception as exc:
            self.error=str(exc) if type(exc)==ValueError else 'Не удалось получить данные TMDB. Проверьте подключение и повторите.'
        finally:self.token=''

class Wait(QDialog):
    def reject(self):
        if self.job.isRunning():
            self.job.requestInterruption()
            self.message.setText('Ожидание завершения запроса…')
        else:super().reject()

def check_tmdb(w,parent,sh):
    from app import label,button
    token,ok=QInputDialog.getText(parent,'TMDB · '+sh.name,
        'Сверка по TMDB ID '+sh.tmdb+' · только вышедшие серии.\nВведите API Read Access Token от TMDB. Токен не сохраняется.\nНе вводите ключ Jellyfin.',QLineEdit.Password)
    if not ok:return False
    dlg=Wait(parent)
    dlg.setMinimumWidth(390)
    layout=QVBoxLayout(dlg)
    dlg.message=label('Запрос к TMDB…')
    layout.addWidget(dlg.message)
    layout.addWidget(button('Остановить',dlg.reject))
    job=dlg.job=Lookup(dlg)
    job.series,job.token,job.data=sh.tmdb,token.strip(),None
    job.progress.connect(dlg.message.setText)
    job.finished.connect(dlg.accept)
    job.start()
    dlg.exec()
    job.wait()
    if job.isInterruptionRequested():return False
    if not job.data:
        QMessageBox.warning(parent,'TMDB',job.error)
        return False
    w.expected[sh.tmdb]=job.data
    import offline
    offline.save_expected(w)
    sh.missing=missing(sh,job.data)
    return True

def open_rows(w,sh,s=None):
    w.scope={str(Path(e.src)/e.rel) for e in sh.rows if s is None or (parse(e.number) and parse(e.number)[0]==s)}
    w.query=''
    w.filter_idx=1
    w.navigate(4)

def open_web(w,sh):
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtCore import QUrl
    if sh.web_url and not QDesktopServices.openUrl(QUrl(sh.web_url)):
        QMessageBox.warning(w,'Jellyfin','Не удалось открыть браузер.')

def detail(w,sh):
    from app import label,button,row
    dlg=QDialog(w)
    dlg.setWindowTitle(sh.name)
    dlg.resize(950,630)
    lay=QVBoxLayout(dlg)
    pick=QComboBox()
    pick.addItem('Все сезоны',None)
    for s in sorted(set(sh.seasons)|{parse(e.number)[0] for e in sh.rows if parse(e.number)}):
        pick.addItem(f'Сезон {s:02}  ·  {len(sh.seasons.get(s,()))} эп.',s)
    web=button('Открыть в Jellyfin',lambda:open_web(dlg,sh))
    web.setEnabled(bool(sh.web_url))
    if not sh.web_url:web.setToolTip('Нажмите «Сверить с Jellyfin» в разделе «Сериалы». Нужна карточка сериала на сервере.')
    lay.addWidget(row(label(sh.name,'title',True),None,web,pick))
    lay.addWidget(label(f'Исходников {len(sh.rows)}    ·    Файлов в библиотеке {len(sh.files)}    ·    Jellyfin '+(str(len(sh.remote)) if sh.synced else 'нет сверки'),'blue'))
    import watch as tracking
    rule=tracking.update(w,sh)
    modes=QComboBox()
    modes.addItems(tracking.MODES)
    modes.setCurrentIndex(rule['mode'])
    status=label(tracking.describe(rule),'blue',True)
    def change_mode(i):
        status.setText(tracking.describe(tracking.update(w,sh,i)))
    modes.currentIndexChanged.connect(change_mode)
    def now():
        dlg.done(8)
    scan=button('Проверить сейчас',now)
    scan.setEnabled(bool(tracking.folders(sh) and not w.review.suggestions))
    lay.addWidget(row(label('Наблюдение'),modes,status,None,scan))
    tabs=QTabWidget()
    tabs.setStyleSheet('QTabWidget::pane{border:0} QTabBar::tab{padding:10px 18px;background:#1a2535;color:white} QTabBar::tab:selected{background:#205072;color:white}')
    t=table(['Номер','Серия или файл','Видео','Русская озвучка · по меткам'])
    for j,width in enumerate((125,265,90)):t.setColumnWidth(j,width)
    tabs.addTab(t,'Эпизоды')
    info=QPlainTextEdit()
    info.setReadOnly(True)
    tabs.addTab(info,'Сезоны и сверка')
    lay.addWidget(tabs)
    note=label('','muted',True)
    lay.addWidget(note)
    paths=[]
    keys=[]
    def change_voice():
        idx=t.currentRow()
        if idx<0:return
        p=keys[idx]
        tracks=media(sh.remote.get(p,{}))[1]
        if not tracks:return
        sub=QDialog(dlg)
        sub.setWindowTitle('Статус русской озвучки')
        sub.setMinimumWidth(420)
        box=QVBoxLayout(sub)
        audio=QComboBox()
        audio.addItems(list(dict.fromkeys(tracks)))
        state=QComboBox()
        state.addItems(['По метке файла','Официальная','Неофициальная','Статус не определён'])
        season=QCheckBox('Для таких же дорожек этого сезона')
        def update():
            saved=w.ui.value(track_key(p,audio.currentText()),'')
            state.setCurrentIndex(max(0,state.findText(saved)))
            season.setChecked(False)
            season.setEnabled(' · ' in audio.currentText() and bool(sh.files[p]))
        audio.currentIndexChanged.connect(update)
        update()
        for widget in (label('Дорожка по данным Jellyfin','muted'),audio,state,season):
            box.addWidget(widget)
        box.addWidget(row(button('Отмена',sub.reject),None,button('Сохранить',sub.accept,'primary')))
        if sub.exec():
            for key in targets(sh,p,audio.currentText(),season.isChecked()):
                setting=track_key(key,audio.currentText())
                if state.currentIndex():w.ui.setValue(setting,state.currentText())
                else:w.ui.remove(setting)
            w.ui.sync()
            fill()
            t.selectRow(idx)
        sub.deleteLater()
    voice=button('Озвучка…',change_voice)
    def watch():
        if 0<=t.currentRow()<len(paths):play(dlg,paths[t.currentRow()])
    def compare():
        if check_tmdb(w,dlg,sh):
            change_mode(modes.currentIndex())
            summary()
            tabs.setCurrentIndex(1)
    tm=button('Проверить по TMDB',compare)
    tm.setEnabled(sh.tmdb.isdigit())
    tm.setToolTip('Сначала нужна сверка с Jellyfin и TMDB ID сериала' if not tm.isEnabled() else 'Проверить сезоны и серии по дате выхода')
    start=button('▶ Смотреть',watch)
    edit=button('Открыть серии',dlg.accept,'primary')
    lay.addWidget(row(start,voice,tm,None,button('Закрыть',dlg.reject),edit))
    def summary():
        lines=[sh.title,sh.path,'']
        for s,nums in sorted(sh.seasons.items()):
            lines.append(f'Сезон {s:02}    ·    эпизодов {len(nums)}    ·    номера {min(nums)}–{max(nums)}')
        lines+=['','Пропуски до последнего номера на диске','   '.join(sh.gaps) or 'Нет выявленных пропусков','','Сверка путей и номеров']
        lines+=sh.issues or (['Расхождений не найдено'] if sh.synced else ['Нет сверки с Jellyfin'])
        lines+=['','TMDB · вышедшие эпизоды']+(sh.missing or ['Пропусков нет' if sh.tmdb in w.expected else 'Проверка не выполнялась'])
        info.setPlainText('\n'.join(lines))
    def select():
        i=t.currentRow()
        start.setEnabled(0<=i<len(paths) and tabs.currentIndex()==0)
        voice.setEnabled(start.isEnabled() and bool(media(sh.remote.get(keys[i],{}))[1]))
        if i>=0 and tabs.currentIndex()==0:
            note.setText(t.item(i,3).text()[:200]+'\n'+paths[i])
        else:note.setText('Данные о видео и звуке доступны после сверки с Jellyfin.')
    def fill():
        s=pick.currentData()
        t.blockSignals(True)
        t.setRowCount(0)
        paths.clear()
        keys.clear()
        for p,n in sorted(sh.files.items(),key=lambda x:x[1] or (9999,0,0)):
            if s is not None and (not n or n[0]!=s):continue
            item=sh.remote.get(p,{})
            quality,tracks,status=media(item)
            tracks=annotated(w.ui,p,tracks)
            keys.append(p)
            paths.append(sh.paths[p])
            put(t,code(*n) if n else '—',item.get('Name') or Path(paths[-1]).name,quality,'  /  '.join(tracks) or status)
        if paths:t.selectRow(0)
        t.blockSignals(False)
        edit.setEnabled(any(s is None or (parse(e.number) and parse(e.number)[0]==s) for e in sh.rows))
        select()
    summary()
    if not sh.files:tabs.setCurrentIndex(1)
    t.itemSelectionChanged.connect(select)
    t.cellDoubleClicked.connect(lambda *_:watch())
    tabs.currentChanged.connect(select)
    pick.currentIndexChanged.connect(fill)
    fill()
    action=dlg.exec()
    if action==8:
        w.target=sh.path
        w.next_page=5
        w.start()
    elif action:open_rows(w,sh,pick.currentData())
    elif w.page==6:w.draw()
    dlg.deleteLater()

def menu(w,grid,pos,items):
    item=grid.itemAt(pos)
    if not item:return
    sh=items[item.data(Qt.UserRole)]
    m=QMenu(grid)
    m.addAction('Сезоны и эпизоды',lambda:detail(w,sh))
    if sh.web_url:m.addAction('Открыть в Jellyfin',lambda:open_web(w,sh))
    m.addAction('Открыть серии',lambda:open_rows(w,sh)).setEnabled(bool(sh.rows))
    if sh.paths:
        path=next(iter(sh.paths.values()))
        m.addAction('Показать файл в библиотеке',lambda:reveal(w,path))
    if sh.rows:
        e=sh.rows[0]
        m.addAction('Показать исходный файл',lambda:reveal(w,str(Path(e.src)/e.rel)))
    m.addAction('Копировать название',lambda:QApplication.clipboard().setText(sh.name))
    m.exec(grid.viewport().mapToGlobal(pos))
    m.deleteLater()

def issues(w,body):
    import health_ui
    from app import add,label,button,row
    if w.worker:return
    add(body,row(button('Сверить с Jellyfin',lambda:health_ui.dialog(w),'primary'),label('Без обхода папок с видео','muted'),None))
    if not w.result:
        add(body,label('Для отдельного отчёта по диску проверьте настроенные папки.'),row(button('Проверить папки',w.catalog_scan,'primary'),None))
        return
    entries=[(sh,kind,text) for sh in shows(w) for kind,text in problems(sh)]
    pick=QComboBox()
    pick.addItems(['Все категории']+sorted({k for _,k,_ in entries}))
    count=label('','blue')
    add(body,row(count,None,pick))
    add(body,label('Проверка по диску. Дорожки и сверка путей требуют данных Jellyfin. TMDB учитывается для проверенных вручную сериалов.','muted',True))
    if w.result[1]:add(body,label('Есть ошибки сканирования. Подробности в разделе «Проверка».','blue'))
    t=table(['Сериал','Категория','Подробности'])
    t.setColumnWidth(0,225)
    t.setColumnWidth(1,190)
    t.setMinimumHeight(285)
    add(body,t)
    body.layout().setStretchFactor(t,1)
    visible=[]
    def render():
        t.setRowCount(0)
        visible.clear()
        for sh,k,desc in entries:
            if pick.currentIndex() and k!=pick.currentText():continue
            visible.append(sh)
            put(t,sh.name,k,desc)
        count.setText(f'Замечаний · {len(visible)} из {len(entries)}')
    pick.currentIndexChanged.connect(render)
    t.cellDoubleClicked.connect(lambda i,j:detail(w,visible[i]))
    add(body,label('Дважды нажмите на строку, чтобы открыть карточку сериала.','muted'))
    render()
