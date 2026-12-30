"""Read-only Jellyfin genre audit. Local decisions never edit server metadata."""
from datetime import datetime
import re, sqlite3
from PySide6.QtCore import Qt, QThread, Signal, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QComboBox,QLineEdit,QInputDialog,QMessageBox,QVBoxLayout
from collection_ui import Wait,table,put
from collection_data import poster
from catalog import Client,norm
import watch,vault

ANIMATION={'animation','анимация','мультфильм','мультфильмы','мультсериал','мультсериалы','мультипликация'}
OPTIONS=['По жанрам Jellyfin','Анимация','Не анимация','На проверку']
FILTERS=['Анимация','Мультфильмы','Мультсериалы','Без жанров','На проверку','Остальные','Ручные решения','Все фильмы и сериалы']

def classify(item,manual=0):
    genres=item['genres']
    if manual:return manual
    if not genres:return 3
    return 1 if any(g.strip().casefold() in ANIMATION for g in genres) else 2

def audit(client,progress,stop):
    rows=[]
    for kind,caption in [('Movie','Фильмы'),('Series','Сериалы')]:
        for it in client.items(kind,lambda s:progress(s.replace(kind,caption)),stop,light=True,fields='Genres,Path'):
            if stop():raise InterruptedError()
            if it.get('Type',kind)!=kind or not re.fullmatch('[a-fA-F0-9-]+',it['Id']):
                raise ValueError('Неожиданный тип или идентификатор карточки.')
            names=list(it.get('Genres') or [])+[x.get('Name') for x in it.get('GenreItems') or []]
            genres=list(dict.fromkeys(x.strip() for x in names if isinstance(x,str) and x.strip()))
            key='/'.join([str(client.port),it.get('ServerId') or '',kind,it['Id']])
            rows.append(dict(key=key,id=it['Id'],kind=kind,name=it.get('Name') or 'Без названия',
                year=str(it.get('ProductionYear') or '—'),original=it.get('OriginalTitle') or '',
                genres=genres,path=it.get('Path') or '',tag=(it.get('ImageTags') or {}).get('Primary') or ''))
    return dict(rows=rows,time=datetime.now().strftime('%d.%m.%Y %H:%M'))

class Fetch(QThread):
    progress=Signal(str)
    def run(self):
        self.data=None
        try:self.data=self.work()
        except ValueError as exc:self.error=str(exc)
        except Exception:self.error='Нет ответа Jellyfin. Проверьте подключение к серверу.'

def connect(w,port):
    try:key=vault.read(port)
    except OSError:key=''
    if not key:
        key,ok=QInputDialog.getText(w,'Jellyfin',f'API-ключ для 127.0.0.1:{port} · на время сеанса',QLineEdit.Password)
        if not ok:return
    try:return Client(key.strip(),port)
    except ValueError as exc:QMessageBox.warning(w,'Jellyfin',str(exc))

def page(w,body):
    from app import label,row,button,add,box
    port=w.ui.value('serverPort',8096,type=int)
    db=w.history.path
    cache='animation/'+str(port)
    saved=watch.read(db,cache,{})
    choices=watch.read(db,'animationChoices',{})
    stamp=label('','blue')
    summary=label('','muted',True)
    search=QLineEdit()
    search.setPlaceholderText('Название, год или жанр')
    filters=QComboBox()
    filters.addItems(FILTERS)
    t=table(['Название','Год','Результат','Жанры'])
    for j,width in enumerate([190,62,143]):t.setColumnWidth(j,width)
    t.setMinimumHeight(340)
    image=label('','muted')
    image.setFixedSize(196,206)
    image.setAlignment(Qt.AlignCenter)
    detail=label('','',True)
    detail.setMaximumWidth(205)
    decision=QComboBox()
    decision.addItems(OPTIONS)
    visible=[]
    timer=QTimer(body)
    timer.setSingleShot(True)
    client=None

    def selected():
        i=t.currentRow()
        if 0<=i<len(visible):return visible[i]

    def render(data):
        pix=QPixmap()
        if pix.loadFromData(data):
            image.setPixmap(pix.scaled(image.size(),Qt.KeepAspectRatio,Qt.SmoothTransformation))
            return True

    def load_art():
        x=selected()
        if not x or not x['tag']:return
        path=poster(w,'animation/'+x['key']+'/'+x['tag'])
        try:
            if render(path.read_bytes()):return
        except OSError:pass
        if not client:
            image.setText('Обложка не загружена')
            art.show()
            return
        if getattr(w,'art_job',None):
            timer.start(200)
            return
        image.setText('Загрузка…')
        job=w.art_job=Fetch(w)
        job.work=lambda:client.get('Items/'+x['id']+'/Images/Primary',maxWidth=240,quality=85,format='Jpg',tag=x['tag'])
        def finished():
            w.art_job=None
            job.deleteLater()
            if job.data:
                try:
                    path.parent.mkdir(exist_ok=True)
                    path.write_bytes(job.data)
                except OSError:pass
            if w.centralWidget() and w.centralWidget().findChild(type(image),'animationPoster') is image and selected() is x:
                if not job.data or not render(job.data):image.setText('Обложка недоступна')
        job.finished.connect(finished)
        job.start()

    image.setObjectName('animationPoster')
    timer.timeout.connect(load_art)
    def request_art():
        nonlocal client
        client=connect(w,port)
        if client:
            art.hide()
            load_art()
    art=button('Загрузить обложку',request_art,'link')

    def show():
        timer.stop()
        art.hide()
        x=selected()
        image.setText('Нет обложки' if x else '')
        decision.setEnabled(bool(x))
        apply.setEnabled(bool(x))
        detail.setText('')
        if not x:
            image.setText('Нет совпадений' if saved else 'Здесь появится обложка')
            detail.setText('Выберите другой фильтр или измените поиск.' if saved else 'Нажмите «Проверить через Jellyfin», чтобы получить список.')
            return
        decision.setCurrentIndex(choices.get(x['key'],0))
        title=x['name']+' ('+x['year']+')'
        detail.setText(title+'\n'+(', '.join(x['genres']) or 'Жанры не указаны'))
        detail.setToolTip(x['path'])
        if x.get('tag'):timer.start(250)
        elif x['kind']=='Series' and x['path']:
            try:render(poster(w,norm(x['path'])).read_bytes())
            except OSError:pass

    def refresh():
        previous=selected()
        visible.clear()
        t.blockSignals(True)
        t.setRowCount(0)
        query=search.text().strip().casefold()
        f=filters.currentIndex()
        counts=[0]*8
        pos=0
        for x in saved.get('rows',[]):
            manual=choices.get(x['key'],0)
            state=classify(x,manual)
            movie=x['kind']=='Movie'
            flags=[state==1,state==1 and movie,state==1 and not movie,not x['genres'],state==3,state==2,bool(manual),True]
            for j,flag in enumerate(flags):counts[j]+=flag
            genres=', '.join(x['genres'])
            if not flags[f] or query not in ' '.join([x['name'],x.get('original',''),genres,x['year']]).casefold():continue
            if x is previous:pos=len(visible)
            visible.append(x)
            result=['','Мультфильм' if movie else 'Мультсериал','Фильм' if movie else 'Сериал','Проверить'][state]
            put(t,x['name'],x['year'],result+(' *' if manual else ''),genres or '—')
        t.blockSignals(False)
        if visible:t.selectRow(pos)
        show()
        stamp.setText('Снимок · '+saved['time'] if saved else 'Запросите жанры из Jellyfin')
        summary.setText(f'Мультфильмы · {counts[1]}     Мультсериалы · {counts[2]}     Без жанров · {counts[3]}     Показано {len(visible)} из {counts[7]}')

    def save():
        x=selected()
        if not x:return
        new=choices.copy()
        if decision.currentIndex():new[x['key']]=decision.currentIndex()
        else:new.pop(x['key'],None)
        try:watch.write(db,'animationChoices',new)
        except sqlite3.Error:
            QMessageBox.warning(w,'ThunderBird','Не удалось сохранить решение.')
            return
        choices.clear()
        choices.update(new)
        refresh()

    def scan():
        nonlocal client
        api=connect(w,port)
        if not api:return
        dlg=Wait(w)
        dlg.setWindowTitle('Жанры Jellyfin')
        layout=QVBoxLayout(dlg)
        dlg.message=label('Запрашиваем карточки фильмов и сериалов…')
        layout.addWidget(dlg.message)
        layout.addWidget(button('Остановить',dlg.reject))
        job=dlg.job=Fetch(dlg)
        job.work=lambda:audit(api,job.progress.emit,job.isInterruptionRequested)
        job.progress.connect(dlg.message.setText)
        job.finished.connect(dlg.accept)
        job.start()
        dlg.exec()
        job.wait()
        dlg.deleteLater()
        if job.isInterruptionRequested():return
        if not job.data:
            QMessageBox.warning(w,'Jellyfin',job.error)
            return
        try:watch.write(db,cache,job.data)
        except sqlite3.Error:
            QMessageBox.warning(w,'ThunderBird','Не удалось сохранить список.')
            return
        client=api
        saved.update(job.data)
        refresh()

    apply=button('Сохранить решение',save)
    panel=add(box(spacing=7),image,art,detail,decision,apply,None)
    panel.setFixedWidth(210)
    area=row(t,panel)
    area.layout().setStretch(0,1)
    run=button('Проверить через Jellyfin',scan,'primary')
    run.setEnabled(not w.worker)
    from exclusions_ui import manage
    manage_button=button('Исключения мультсериалов',lambda:manage(w))
    manage_button.setEnabled(not w.worker)
    from migration_ui import manage as migrate
    transfer=button('Сверка и перенос',lambda:migrate(w),'primary')
    transfer.setEnabled(not w.worker)
    add(body,row(run,stamp,None,transfer,manage_button),summary,row(search,filters),area,
        label('* Решение сохранено только в ThunderBird. Для сброса выберите «По жанрам Jellyfin».','muted',True))
    body.layout().setStretchFactor(area,1)
    search.textChanged.connect(refresh)
    filters.currentIndexChanged.connect(refresh)
    t.itemSelectionChanged.connect(show)
    refresh()
