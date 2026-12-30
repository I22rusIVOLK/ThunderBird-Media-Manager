"""Desktop catalog. Only explicit synchronization talks to the local server."""
from pathlib import Path
import os,re,vault
from PySide6.QtCore import Qt,QSize,QThread,Signal,QTimer,QRect
from PySide6.QtGui import QPixmap,QIcon,QPainter,QColor,QFont,QLinearGradient,QBrush
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QListWidget,QListWidgetItem,QListView,
    QLineEdit,QCheckBox,QComboBox,QSpinBox,QMessageBox,QFileDialog,QPlainTextEdit,QApplication)
from catalog import Client,build,norm
from review import READY,LINKED,CONFLICT,REVIEW,parse
from core import TYPES

class Fetch(QThread):
    progress=Signal(str)
    def __init__(self,client,roots):
        super().__init__()
        self.client,self.roots=client,roots
        self.snapshot=None
        self.error=''
    def run(self):
        try:self.snapshot=self.client.read(self.roots,self.progress.emit,self.isInterruptionRequested)
        except InterruptedError:pass
        except ValueError as exc:self.error=str(exc) if type(exc)==ValueError else 'Ошибка ответа Jellyfin'
        except OSError:self.error='Нет ответа от локального Jellyfin. Проверьте порт и доступность сервера.'
        except Exception:self.error='Не удалось разобрать ответ Jellyfin.'
        finally:self.client=None

class Connect(QDialog):
    def __init__(self,w):
        from app import label,row,button
        super().__init__(w)
        self.worker=None
        self.setWindowTitle('Сверка с Jellyfin')
        self.setMinimumWidth(505)
        lay=QVBoxLayout(self)
        self.port=QSpinBox()
        self.port.setRange(1,65535)
        self.port.setValue(w.ui.value('serverPort',8096,type=int))
        lay.addWidget(row(label('Локальный сервер · 127.0.0.1'),self.port))
        self.secret=QLineEdit()
        self.secret.setEchoMode(QLineEdit.Password)
        self.secret.setPlaceholderText('API-ключ Jellyfin')
        lay.addWidget(self.secret)
        self.remember=QCheckBox('Сохранить API-ключ')
        self.remove=button('Забыть ключ',self.forget,'link')
        lay.addWidget(row(self.remember,None,self.remove))
        self.status=label('','muted',True)
        self.port.valueChanged.connect(self.restore)
        self.restore()
        lay.addWidget(self.status)
        self.run=button('Сверить',self.begin,'primary')
        lay.addWidget(row(button('Отмена',self.reject),None,self.run))
        self.secret.returnPressed.connect(self.begin)

    def restore(self):
        self.secret.setText('')
        self.pending=''
        self.remember.setEnabled(True)
        self.remember.setChecked(False)
        self.remove.hide()
        self.saved=False
        try:
            key=vault.read(self.port.value())
        except (OSError,ValueError):
            self.status.setText('Хранилище Windows недоступно. Введите ключ для одной сверки.')
            self.remember.setEnabled(False)
            return
        self.saved=bool(key)
        self.remove.setVisible(self.saved)
        self.secret.setText(key)
        self.remember.setChecked(self.saved)
        self.status.setText('Снимите галочку для удаления ключа после успешной сверки.' if key else
                            'С отмеченной галочкой ключ сохранится в Windows после успешной сверки.')

    def forget(self):
        try:
            vault.forget(self.port.value())
        except OSError:
            self.status.setText('Не удалось удалить ключ из хранилища Windows.')
            return
        self.restore()

    def begin(self):
        if self.worker:return
        try:client=Client(self.secret.text().strip(),self.port.value())
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.pending=self.secret.text().strip() if self.remember.isChecked() else ''
        self.remember.setDisabled(True)
        self.remove.setDisabled(True)
        self.secret.setText('')
        self.run.setDisabled(True)
        self.port.setDisabled(True)
        self.secret.setDisabled(True)
        self.status.setText('Подключение…')
        self.worker=Fetch(client,self.parent().review.library_roots)
        self.worker.progress.connect(self.status.setText)
        self.worker.finished.connect(self.finish_fetch)
        self.worker.start()

    def finish_fetch(self):
        job=self.worker
        self.worker=None
        job.deleteLater()
        pending,self.pending=self.pending,''
        if job.isInterruptionRequested() or self.property('cancelled'):return super().reject()
        if not job.snapshot:
            if self.saved:self.restore()
            else:self.remember.setEnabled(os.name=='nt')
            self.status.setText(job.error or 'Сверка остановлена')
            for x in (self.run,self.port,self.secret,self.remove):x.setEnabled(True)
            return
        try:
            if pending:vault.save(self.port.value(),pending)
            elif self.saved:vault.forget(self.port.value())
        except OSError:
            QMessageBox.warning(self,'API-ключ','Сверка выполнена. Не удалось изменить ключ в хранилище Windows.')
        self.parent().snapshot=job.snapshot
        self.parent().ui.setValue('serverPort',self.port.value())
        self.accept()

    def reject(self):
        if self.worker:
            self.setProperty('cancelled',True)
            self.worker.requestInterruption()
            self.status.setText('Ожидание завершения запроса…')
        else:super().reject()

def sync(w):
    if not w.review.library_roots or w.review.suggestions or w.review.partial:
        QMessageBox.information(w,'Сверка','Проверьте папку для ссылок и подтвердите предложенные пути.')
        return
    dlg=Connect(w)
    if dlg.exec():
        cache_art(w)
        import offline
        offline.save_snapshot(w)
        import watch
        watch.register(w)
        w.log(f'Сверка Jellyfin · сериалов на сервере в выбранных папках — {len(w.snapshot.shows)}')
        w.draw()
    dlg.deleteLater()

def auto_settings(w):
    from app import label,row
    modes=QComboBox()
    modes.addItems(['Вручную','Каждые 15 минут','Каждые 30 минут','Каждый час','Каждые 3 часа'])
    intervals=[0,15,30,60,180]
    modes.addItem('Свой интервал')
    modes.setCurrentIndex(intervals.index(w.minutes) if w.minutes in intervals else 5)
    custom=QSpinBox()
    custom.setRange(1,1440)
    custom.setSuffix(' мин')
    custom.setValue(w.minutes or 5)
    custom.setVisible(modes.currentIndex()==5)
    import inbox_ui
    auto,notify,source=inbox_ui.settings(w)
    auto.setEnabled(bool(w.minutes) and w.ui.value('diskWatch',False,type=bool))
    auto.setObjectName('autoImport')
    def change(i):
        auto.setEnabled(bool(i) and w.ui.value('diskWatch',False,type=bool))
        if not i:
            auto.setChecked(False)
            inbox_ui.disarm(w)
        custom.setVisible(i==5)
        w.minutes=custom.value() if i==5 else intervals[i]
        w.ui.setValue('minutes',w.minutes)
        w.schedule()
        w.mode_label.setText(mode(w))
    modes.currentIndexChanged.connect(change)
    custom.valueChanged.connect(lambda _:change(5) if modes.currentIndex()==5 else None)
    from app import stack
    lookup=QCheckBox('Искать новинки через Jellyfin по таймеру')
    lookup.setChecked(w.ui.value('lookupInbox',False,type=bool))
    lookup.setToolTip('Нужен сохранённый ключ. Сервер может передать название поставщикам метаданных.')
    lookup.toggled.connect(lambda on:w.ui.setValue('lookupInbox',on))
    return stack(row(modes,custom,auto,notify,None),source,lookup,label('Интервал для HDD действует при включённой проверке по таймеру.','muted',True))

def mode(w):
    if not w.ui.value('diskWatch',False,type=bool) or not w.minutes:
        if w.ui.value('onFinish',False,type=bool) and w.ui.value('live',True,type=bool) and w.ui.value('qbEnabled',False,type=bool):return 'HDD · по завершении загрузки'
        return 'HDD · только вручную'
    name='Автоимпорт' if w.ui.value('autoEpoch','') else 'Полуавтоматический'
    return f'{name} · {w.minutes} мин'

def choose(w):
    path=QFileDialog.getExistingDirectory(w,'Выберите исходную папку одного сериала')
    if not path:return
    from batch_import import start
    start(w,[path])

def prepare(w,path):
    from app import Editor
    from copy import deepcopy
    for f in w.data['folders']:
        root=Path(f['src'])
        if root==path or root in path.parents:
            if not f['on'] or f['kind'] not in TYPES[::2]:
                QMessageBox.information(w,'Источник','В настройках включите исходную папку и укажите тип «Сериалы» или «Мультсериалы».')
                return
            if any(Path(x)==path or Path(x) in path.parents for x in w.history.ignored()):
                QMessageBox.information(w,'Источник','Папка исключена. Верните её в настройках.')
                return
            break
    else:
        dst=next((f['dst'] for f in w.enabled() if f['kind'] in TYPES[::2] and f['dst'] and Path(f['dst']).drive==path.drive),'')
        dlg=Editor(w,dict(src=str(path),dst=dst,single=True))
        dlg.setWindowTitle('Добавить сериал · отдельная папка')
        dlg.paths[0].setReadOnly(True)
        dlg.kind.clear()
        dlg.kind.addItems(TYPES[::2])
        dlg.on.setDisabled(True)
        while dlg.exec():
            f=dlg.data()
            if not f['dst']:
                QMessageBox.information(w,'Ссылки','Выберите папку ссылок для импорта.')
                continue
            data=deepcopy(w.data)
            data['folders'].append(dict(f,single=True))
            if w.commit(data,'Добавлена папка сериала'):
                path=Path(f['src'])
                break
        else:return
    return True

def cover(show):
    pic=QPixmap(148,210)
    pic.fill(QColor('#1b2b40'))
    painter=QPainter(pic)
    if show.art:
        image=QPixmap()
        image.loadFromData(show.art)
    else:image=None
    if image and not image.isNull():
        scaled=image.scaled(pic.size(),Qt.KeepAspectRatioByExpanding,Qt.SmoothTransformation)
        painter.drawPixmap((148-scaled.width())//2,(210-scaled.height())//2,scaled)
    else:
        colors=['#26789d','#454f9d','#176e6e','#703d81','#355b82','#226b87']
        base=QColor(colors[sum(map(ord,show.title))%len(colors)])
        gradient=QLinearGradient(0,0,125,180)
        gradient.setColorAt(0,base)
        gradient.setColorAt(1,QColor('#10182e'))
        painter.fillRect(pic.rect(),QBrush(gradient))
        painter.setPen(Qt.NoPen)
        for i in range(4):
            painter.setBrush(QColor(119,204,255,16))
            painter.drawEllipse(38+i*15,-107+i*9,175,175)
        bird=QPixmap(str(Path(__file__).resolve().parent.parent/'assets/bird.png'))
        painter.drawPixmap(12,13,28,28,bird)
        title=re.sub(r' \(\d{4}\)$','',show.name)
        painter.setPen(QColor('#edf7ff'))
        painter.setFont(QFont('Segoe UI',11 if len(title)<30 else 9,QFont.Bold))
        painter.drawText(QRect(12,46,124,96),Qt.AlignLeft|Qt.AlignVCenter|Qt.TextWordWrap,title[:54])
        painter.setPen(QColor('#93dcff'))
        painter.setFont(QFont('Segoe UI',10))
        painter.drawText(QRect(12,145,124,22),Qt.AlignLeft,show.name[len(title):].strip(' ()'))
    painter.fillRect(0,177,148,33,QColor(11,17,28,229))
    painter.setFont(QFont('Segoe UI',9))
    painter.setPen(QColor('#8edfff'))
    total=sum(map(len,show.seasons.values()))
    painter.drawText(QRect(0,177,148,33),Qt.AlignCenter,f'{len(show.seasons)} сез.  ·  {total} эп.' if total else 'К проверке')
    painter.end()
    return QIcon(pic)

from collection_ui import detail,menu
from collection_data import shows as make_shows,cache_art

def catalog(w,body):
    from app import label,button,row,add
    if w.worker:return
    from batch_import import choose_many
    toolbar=row(button('+ Добавить сериал',lambda:choose(w),'primary'),button('Несколько…',lambda:choose_many(w)),button('Проверить папки',w.catalog_scan),None)
    add(body,toolbar)
    if not w.result:
        add(body,label('Выберите папку одного сериала или проверьте настроенные источники. Для обложек подключите Jellyfin после проверки.','muted',True))
        return
    add(toolbar,button('Сверить с Jellyfin',lambda:sync(w)))
    shows=make_shows(w)
    import watch
    rules=watch.read(w.history.path,'rules',{})
    if w.result[1]:add(body,label('Сканирование неполное. Список ошибок доступен в разделе «Проверка».','muted'))
    search=QLineEdit(w.catalog_query)
    search.setPlaceholderText('Поиск по названию или папке')
    filters=QComboBox()
    filters.addItems(['Все сериалы','В библиотеке','Есть новые файлы','Готовы к импорту','Требуют проверки','Пропуски номеров','Расхождения','Без сверки','Архив','Только вручную','Продолжаются','Всегда наблюдать'])
    filters.setCurrentIndex(w.catalog_filter)
    add(body,row(search,filters))
    stats=label('','blue',True)
    add(body,stats)
    grid=QListWidget()
    grid.setViewMode(QListView.IconMode)
    grid.setResizeMode(QListView.Adjust)
    grid.setMovement(QListView.Static)
    grid.setIconSize(QSize(148,210))
    grid.setGridSize(QSize(172,262))
    grid.setMinimumHeight(285)
    grid.setUniformItemSizes(True)
    grid.setStyleSheet('QListWidget{background:#0e1119;border:0} QListWidget::item{padding:5px;border-radius:8px} QListWidget::item:hover{background:#1d3043} QListWidget::item:selected{background:#204867}')
    def render():
        w.catalog_query=search.text()
        w.catalog_filter=filters.currentIndex()
        grid.clear()
        for idx,sh in enumerate(shows):
            if w.catalog_query.casefold() not in (sh.name+' '+sh.path).casefold():continue
            rule=rules.get(sh.path,{'mode':0,'status':'Статус неизвестен'})
            state=watch.describe(rule)
            checks=[True,sh.files,any(e.new and e.state!=LINKED for e in sh.rows),any(e.state==READY for e in sh.rows),
                any(e.state not in (READY,LINKED) or str(Path(e.src)/e.rel) in w.review.alerts for e in sh.rows),
                sh.gaps,sh.issues,not sh.synced,state=='Архив',rule['mode']==2,state=='Продолжается',rule['mode']==1]
            if not checks[w.catalog_filter]:continue
            title=grid.fontMetrics().elidedText(sh.name,Qt.ElideRight,148)
            item=QListWidgetItem(cover(sh),title)
            item.setData(Qt.UserRole,idx)
            item.setToolTip(state+'\n'+sh.name+'\n'+sh.path+f'\nПропусков (диапазоны) · {len(sh.gaps)}   Расхождений · {len(sh.issues)}')
            grid.addItem(item)
        stamp='Jellyfin · нет сверки'
        if w.snapshot:stamp=f'Снимок Jellyfin · {w.snapshot.time}   Без сверки · {sum(not x.synced for x in shows)}   Ошибок обложек · {w.snapshot.failed}'
        stats.setText(f'Показано {grid.count()} из {len(shows)}    ·    В библиотеке {sum(bool(x.files) for x in shows)}    ·    '+stamp)
    grid.setContextMenuPolicy(Qt.CustomContextMenu)
    grid.customContextMenuRequested.connect(lambda pos:menu(w,grid,pos,shows))
    grid.itemClicked.connect(lambda i:detail(w,shows[i.data(Qt.UserRole)]))
    grid.itemActivated.connect(lambda i:detail(w,shows[i.data(Qt.UserRole)]) if QApplication.mouseButtons()==Qt.NoButton else None)
    search.textChanged.connect(render)
    filters.currentIndexChanged.connect(render)
    render()
    add(body,grid)
    body.layout().setStretchFactor(grid,1)
