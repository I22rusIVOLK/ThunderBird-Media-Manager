import os
import sys
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from PySide6.QtCore import Qt, QThread, Signal, QLockFile, QStandardPaths, QUrl
from PySide6.QtGui import QIcon, QPixmap, QDesktopServices, QFontMetrics
from PySide6.QtWidgets import (QApplication, QMainWindow, QPushButton, QLabel, QWidget,
    QVBoxLayout, QHBoxLayout, QLineEdit, QComboBox, QCheckBox, QFileDialog, QDialog,
    QMessageBox, QScrollArea, QPlainTextEdit, QSizePolicy)
from core import DEFAULT, TYPES, inventory, load, save

ROOT = Path(__file__).resolve().parent.parent
from review import Review
from history import History
import sqlite3
from PySide6.QtCore import QSettings, QTimer
import release_ui
import cartoons,offline,movies_ui,versions_ui
import watch,live,desktop,library_ui,collection_ui,inbox_ui,inbox,qbt,qbt_ui
PAGES = ['Главная', 'Проверка', 'Журнал', 'Настройки', 'Серии','Сериалы','Проблемы','Новинки','Мультфильмы','Фильмы','Дубликаты','Уведомления','Коллекции']


def label(text, style='', wrap=False):
    w = QLabel()
    w.setTextFormat(Qt.PlainText)
    w.setText(text)
    w.setObjectName(style)
    w.setWordWrap(wrap)
    return w


def button(text, fn, style=''):
    w = QPushButton(text)
    w.setObjectName(style)
    w.setCursor(Qt.PointingHandCursor)
    w.clicked.connect(lambda: fn())
    w.setAutoDefault(False)
    return w


def box(horizontal=False, style='', margin=0, spacing=10):
    w = QWidget()
    w.setObjectName(style)
    w.setAttribute(Qt.WA_StyledBackground)
    layout = QHBoxLayout(w) if horizontal else QVBoxLayout(w)
    layout.setContentsMargins(margin, margin, margin, margin)
    layout.setSpacing(spacing)
    return w


def add(w, *items):
    for item in items:
        if item is None:
            w.layout().addStretch()
        elif isinstance(item, int):
            w.layout().addSpacing(item)
        else:
            w.layout().addWidget(item)
    return w


def row(*items):
    return add(box(True), *items)


def card(*items):
    return add(box(True, 'card', 16), *items)


def stack(*items):
    return add(box(spacing=4), *items)


def brief(text, width=320):
    w = label('', 'muted')
    w.setText(QFontMetrics(w.font()).elidedText(text, Qt.ElideMiddle, width))
    w.setToolTip(text)
    return w


class Editor(QDialog):
    def __init__(self, owner, initial):
        super().__init__(owner)
        self.setWindowTitle("Папка медиатеки")
        self.setMinimumWidth(570)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(25, 23, 25, 23)
        layout.setSpacing(12)
        layout.addWidget(label("Параметры папки", "title"))
        self.kind = QComboBox()
        self.kind.addItems(TYPES)
        self.kind.setCurrentText(initial.get("kind", TYPES[0]))
        layout.addWidget(self.kind)
        self.paths = []
        for key, title in [('src','Откуда читать видео'), ('dst','Папка для жёстких ссылок · необязательно')]:
            edit = QLineEdit(initial.get(key, ''))
            edit.setPlaceholderText('Укажите путь или нажмите «Выбрать»')
            self.paths.append(edit)
            layout.addWidget(label(title))
            layout.addWidget(row(edit, button("Выбрать", lambda e=edit: self.choose(e))))
        layout.addWidget(label("Выберите отдельную папку на том же томе. Оставьте поле пустым для проверки без сверки. Создание ссылок доступно в разделах «Серии» и «Фильмы» после подтверждения.", "muted", True))
        self.on = QCheckBox('Включить в проверку')
        self.on.setChecked(initial.get('on', True))
        layout.addWidget(self.on)
        layout.addWidget(row(None, button('Отмена',self.reject), button('Сохранить',self.accept,'primary')))

    def choose(self, edit):
        path = QFileDialog.getExistingDirectory(self,'Выберите папку',edit.text())
        if path:
            edit.setText(os.path.normpath(path))

    def data(self):
        src, dst = [e.text().strip().strip('"') for e in self.paths]
        return dict(src=src, dst=dst, on=self.on.isChecked(), kind=self.kind.currentText())


class Scan(QThread):
    status = Signal(str, int)

    def __init__(self, data, history):
        super().__init__()
        self.history=history
        self.data = deepcopy(data)
        self.result = self.error = None
        self.epoch=self.root=''
        self.scheduled=False
        self.scope=None
        self.finished_hashes=set()
        self.movie_paths=[]
        self.directories=[]
        self.checked_count=0
        self.receipts=[]
        self.fresh=0
        self.completed=[]
        self.lookup_port=None
        self.qb_config=None

    def inventory(self):
        ignored=self.history.ignored()
        index=watch.Inventory(self.history.path,self.data,ignored,self.scope)
        if self.directories:
            from catalog import norm
            index.directories=self.directories
            index.scope.update(map(norm,self.directories))
        if self.movie_paths:
            import movies
            movies.manual(index,self.movie_paths)
        if self.finished_hashes:
            import completion
            self.checked_count=completion.prepare(index,self.qb_config,self.finished_hashes,self.isInterruptionRequested)
        self.review=Review()
        self.result=self.review.scan(self.data,self.isInterruptionRequested,self.status.emit,ignored,index.walk)
        self.review.cached=index.cached
        if self.result and not self.result[1] and not self.isInterruptionRequested():
            index.save()
            self.scan_time=index.stamp

    def run(self):
        try:
            self.inventory()
            if self.isInterruptionRequested():
                self.result=None
            if self.result:
                from media_cache import Cache
                Cache(self.history.path.parent).restore(self.review)
                self.history.record(self.review,self.data,not self.result[1],self.epoch)
                self.fresh=sum(getattr(e,'fresh',False) for e in self.review.items)
                if self.qb_config is not None and not self.result[1]:
                    qbt.check(self.review,self.qb_config,self.isInterruptionRequested)
                    if not self.isInterruptionRequested():
                        self.completed=self.history.completed(getattr(self.review.qb,'states',{}))
                if self.scheduled and self.epoch and self.root and not self.result[1]:
                    self.receipts=inbox.auto_apply(self.review,self.history,self.isInterruptionRequested,self.root)
                    if self.receipts:
                        self.inventory()
                        if self.result:
                            Cache(self.history.path.parent).restore(self.review)
                            self.history.record(self.review,self.data,not self.result[1],self.epoch)
                            if self.qb_config is not None and not self.result[1]:
                                qbt.check(self.review,self.qb_config,self.isInterruptionRequested)
                if self.lookup_port and self.result and not self.result[1]:
                    inbox.lookup(self.review,self.lookup_cache,self.lookup_port,self.isInterruptionRequested)
        except Exception as exc:
            self.result=None
            self.error = str(exc)


class Window(QMainWindow):
    def __init__(self, config):
        super().__init__()
        self.setAcceptDrops(True)
        self.config = config
        config.parent.mkdir(parents=True,exist_ok=True)
        self.history=History(config.parent/'history.sqlite3')
        self.ui=QSettings(str(config.parent/'layout.ini'),QSettings.IniFormat)
        if not self.ui.contains('diskWatch'):
            self.ui.setValue('diskWatch',False)
            inbox_ui.disarm(self)
        self.data = load(config) if config.exists() else deepcopy(DEFAULT)
        self.worker = self.result = None
        self.page = 0
        self.simple_mode=self.ui.value("simpleMode",True,type=bool)
        self.simple_welcome=self.simple_mode
        self.query = ""
        self.filter_idx = 0
        self.advanced = False
        self.snapshot=None
        self.expected={}
        self.catalog_query=''
        self.catalog_filter=0
        self.scope=self.folder_scope=None
        self.next_page=None
        self.minutes=self.ui.value('minutes',0,type=int)
        if not 0<=self.minutes<=1440:self.minutes=0
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.automatic)
        self.discovery_timer=QTimer(self)
        self.discovery_timer.timeout.connect(lambda:self.automatic(True))
        self.discovery_timer.start(15*60000)
        self.schedule()
        self.lookup_cache={}
        self.arrivals=set()
        self.close_pending=False
        self.events=self.history.events()
        self.monitor=live.Monitor(self)
        self.target=None
        self.exiting=False
        self.setWindowTitle("Media Manager 1.0.4 — ThunderBird")
        self.resize(1170, 770)
        self.setMinimumSize(960, 585)
        if self.ui.contains('geometry'):self.restoreGeometry(self.ui.value('geometry'))
        self.from_cache=False
        self.last_scan=''
        try:offline.restore(self)
        except (ValueError,TypeError,KeyError,IndexError,OSError,sqlite3.Error):pass
        self.draw()
        from PySide6.QtGui import QShortcut, QKeySequence
        self.help_shortcut = QShortcut(QKeySequence('F1'), self)
        self.help_shortcut.activated.connect(self.guide)
        release_ui.init(self)

    def changeEvent(self,event):
        super().changeEvent(event)
        if hasattr(self,'ui'):desktop.hide_minimized(self,event)

    def dragEnterEvent(self,event):
        from batch_import import dropped
        if not self.worker and dropped(event.mimeData()):
            event.setDropAction(Qt.CopyAction)
            event.accept()

    def dropEvent(self,event):
        from batch_import import dropped,choose_many,start
        paths=dropped(event.mimeData())
        if self.worker or not paths:return
        event.setDropAction(Qt.CopyAction)
        event.accept()
        if self.simple_mode:
            if len(paths)!=1:
                QMessageBox.information(self,'Папка','Выберите одну общую папку.')
            else:self.simple_open(str(paths[0]))
            return
        QTimer.singleShot(0,lambda:choose_many(self,paths) if len(paths)>1 else start(self,paths))

    def schedule(self):
        self.timer.stop()
        if self.minutes:self.timer.start(self.minutes*60000)

    def automatic(self,discovery=False):
        if self.worker or not self.enabled() or QApplication.activeModalWidget() or QApplication.activePopupWidget():return
        if self.isActiveWindow() and self.page in (3,4,8,9,10):return
        if self.exiting or not self.minutes or not self.ui.value('diskWatch',False,type=bool):return
        if discovery:
            if not self.ui.value('discover',False,type=bool):return
        elif not watch.targets(self.history.path):return
        self.next_page=self.page
        self.start(scheduled=True,discovery=discovery)

    def catalog_scan(self):
        if not self.enabled():
            self.edit()
            if not self.enabled():return
        self.next_page=5
        self.start()

    def clear_scope(self):
        self.scope=None
        self.draw()

    def log(self, text):
        self.events.insert(0, datetime.now().strftime('%d.%m.%Y %H:%M:%S   ') + text)
        self.events = self.events[:1000]
        try:self.history.events(self.events[0])
        except sqlite3.Error:self.statusBar().showMessage('Не удалось записать событие на диск',5000)
        view=self.findChild(QPlainTextEdit,'eventLog')
        if view is not None:view.setPlainText('\n'.join(self.events))

    def switch_mode(self,simple):
        self.ui.setValue('simpleMode',simple)
        self.simple_mode=simple
        self.page=0
        self.draw()

    def navigate(self, page):
        if not self.worker:self.simple_mode=False
        self.page = page
        self.draw()

    def draw(self):
        if self.simple_mode and not self.worker:
            import simple_ui
            simple_ui.draw(self)
            return
        side = box(style='side', margin=15, spacing=3)
        side.setFixedWidth(213)
        logo = label('')
        logo.setPixmap(QPixmap(str(ROOT/'assets/bird.png')).scaledToWidth(40,Qt.SmoothTransformation))
        add(side,8,row(logo,stack(label('ThunderBird','brand'),label('Media Manager','muted'))),12)
        for i in [0,11,7,9,5,8,12,10,4,6,1,2,3]:
            title = PAGES[i]
            if i==7 and self.result:
                count=len(inbox.groups(self.review))
                if count:title+=f'   ·   {count}'
            b=button(title, lambda j=i: self.navigate(j), 'selected' if i == self.page else 'nav')
            if i==11:
                b.setProperty('noticeNav',True)
                n=release_ui.count(self)
                if n:b.setText(title+f' · {n}')
            add(side,b)
        add(side,None,button('Простой режим',lambda:self.switch_mode(True),'link'),button('О программе',self.about,'nav'),label('  1.0.4    •    GPL v3','muted'),6)
        body = box(margin=23,spacing=8) if self.page in (7,8,9,10) else box(margin=26,spacing=13)
        self.mode_label=label(library_ui.mode(self),'blue')
        add(body,row(label(PAGES[self.page],'heading'),None,self.mode_label),3)
        if self.from_cache and self.result and self.page in (0,1,4,5,6,7,9):
            add(body,label('Сохранённые данные · '+(self.last_scan or 'время проверки неизвестно')+' · без проверки диска','muted'))
        elif self.last_scan and self.page==0 and self.result:
            add(body,label('Последняя проверка · '+self.last_scan,'muted'))
        if self.worker:
            self.status = label('Проверяем имена файлов…','muted',True)
            add(body,card(self.status,None,button('Остановить',self.worker.requestInterruption)))
        [self.home,self.check,self.journal,self.settings,self.series,lambda body:library_ui.catalog(self,body),lambda body:collection_ui.issues(self,body),lambda body:inbox_ui.page(self,body),lambda body:cartoons.page(self,body),lambda body:movies_ui.page(self,body),lambda body:versions_ui.page(self,body),lambda body:release_ui.page(self,body),lambda body:release_ui.collections(self,body)][self.page](body)
        add(body,None)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(body)
        self.setCentralWidget(add(box(True,spacing=0),side,scroll))

    def guide(self):
        path = ROOT/'docs'/'Guide.html'
        if not path.is_file() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            QMessageBox.information(self,'Руководство',str(ROOT/'docs'/'Guide.md'))

    def about(self):
        dlg = QDialog(self)
        dlg.setWindowTitle('О программе')
        dlg.resize(670, 615)
        layout = QVBoxLayout(dlg)
        layout.setContentsMargins(24,22,24,20)
        layout.setSpacing(14)
        logo = label('')
        logo.setPixmap(QPixmap(str(ROOT/'assets/bird.png')).scaledToWidth(60,Qt.SmoothTransformation))
        layout.addWidget(row(logo,stack(label('ThunderBird Media Manager','heading'),
            label('Версия 1.0.4    •    Windows x64    •    GPL v3','blue')),None))
        layout.addWidget(label('Независимый менеджер домашней медиатеки для Jellyfin.','muted',True))
        layout.addWidget(label('Создатели','title'))
        layout.addWidget(card(stack(label('Copyright (c) 2026 Alexander "ThunderBird" (I22rusIVOLK)','strong',True),
            label('Автор идеи и руководитель проекта','muted',True),8,
            label('ChatGPT · OpenAI','strong'),
            label('ИИ-помощник в разработке, тестировании и подготовке документации','muted',True))))
        layout.addWidget(label('ThunderBird — продукт вайбкодинга. По мере возможности будем выпускать обновления и переводить интерфейс на популярные языки. Сейчас интерфейс доступен на русском.','muted',True))
        layout.addWidget(label('Python  •  PySide6 / Qt  •  SQLite','blue'))
        layout.addWidget(label('This product uses the TMDB API but is not endorsed or certified by TMDB.','muted',True))
        profile = button('Открыть папку настроек',lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.config.parent))),'link')
        profile.setToolTip(str(self.config))
        layout.addWidget(row(profile,None))
        close = button('Закрыть',dlg.accept,'primary')
        close.setDefault(True)
        layout.addWidget(row(button('Руководство · F1',self.guide),
            button('Jellyfin ↗',lambda:QDesktopServices.openUrl(QUrl('https://jellyfin.org/')),'link'),None,close))
        dlg.exec()
        dlg.deleteLater()

    def home(self, body):
        total = str(sum(r[1] for r in self.result[0])) if self.result else '—'
        stats = box(True,spacing=34)
        for n,title in [(len(self.data['folders']),'папок'),(len(self.enabled()),'активных'),(total,'видеофайлов')]:
            add(stats,stack(label(str(n),'stat'),label(title)))
        hero = box(style='hero',margin=25)
        add(hero,label('Моя медиатека','strong'), add(stats,None),
            row(button('Проверить папки' if self.enabled() else 'Добавить папку',
                       self.start if self.enabled() else self.edit,'primary'),None))
        add(body,hero,5,row(label('Мои папки','title'),None,button('Управление →',lambda:self.navigate(3),'link')))
        self.folder_list(body,False)
        add(body,5,row(label('Последние события','title'),None,button('Весь журнал →',lambda:self.navigate(2),'link')))
        for line in self.events[:3] or ['Пока нет событий. Проверка запускается вручную.']:
            add(body,label(line,'muted',True))

    def enabled(self):
        return [f for f in self.data['folders'] if f['on']]

    def folder_list(self, body, editing):
        if not self.data['folders']:
            add(body,card(stack(label('Выберите первую папку','strong'),
                label('Например, E:\\Сериалы. Вы сможете добавить и другие диски.', 'muted',True))))
        for i,f in enumerate(self.data['folders']):
            info = stack(label(f['kind'],'strong'),brief(f['src']),brief('→ '+f['dst'] if f['dst'] else 'Только проверка'))
            if editing:
                toggle = QCheckBox('Активна')
                toggle.setChecked(f['on'])
                toggle.clicked.connect(lambda value,j=i:self.toggle(j,value))
                block = box(style='card', margin=15, spacing=12)
                source = stack(label(f['kind'],'strong'),brief(f['src'],285))
                controls = row(source,None,toggle,button('Изменить',lambda j=i:self.edit(j)),button('Убрать',lambda j=i:self.remove(j),'danger'))
                title = 'Изменить папку для жёстких ссылок' if f['dst'] else 'Выбрать папку для жёстких ссылок'
                links = row(button(title,lambda j=i:self.pick_target(j),'link'),None)
                if f['dst']:
                    add(links,button('Отвязать',lambda j=i:self.unlink_target(j),'link'))
                add(block,controls,links,brief(f['dst'] or 'Папка не выбрана · только проверка',590))
                add(body,block)
            else:
                add(body,card(info,None,label('Включена' if f['on'] else 'Отключена','green' if f['on'] else 'muted')))

    def settings(self, body):
        if self.worker:
            add(body,label('Редактирование доступно после остановки проверки.', 'muted'))
            return
        add(body,row(label('Папки для проверки','title'),None,button('+  Добавить папку',self.edit,'primary')))
        self.folder_list(body,True)
        count=len(self.history.ignored())
        if count:add(body,row(button(f'Исключённые папки · {count}',self.ignored_dialog,'link'),None))
        add(body,6,row(label('Режим работы','title'),None,button('qBittorrent · '+('включён' if qbt_ui.config(self) is not None else 'подключить'),lambda:qbt_ui.edit(self))),library_ui.auto_settings(self),desktop.settings(self),live.settings(self))
        add(body,row(button(('−' if self.advanced else '+')+'  Расширенные настройки',self.expand,'link'),None,button('Резервная копия',lambda:collection_ui.save_backup(self))))
        if self.advanced:
            self.ext = QLineEdit(self.data['extensions'])
            add(body,label('Расширения видео через пробел','muted'),row(self.ext,button('Сохранить',self.save_ext)),
                row(button('Экспорт JSON',self.export),button('Импорт JSON',self.restore),
                    button('Папка настроек',lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.config.parent))),'link'),None))

    def pick_target(self, i):
        f = self.data['folders'][i]
        selected = QFileDialog.getExistingDirectory(
            self, 'Папка для жёстких ссылок · '+f['kind'],
            f['dst'] or os.path.dirname(f['src']))
        if selected:
            self.set_target(i,os.path.normpath(selected))

    def unlink_target(self, i):
        if QMessageBox.question(self,'Отвязать папку?',
                self.data['folders'][i]['dst']+'\n\nПапка и все файлы останутся на диске.',
                QMessageBox.Yes | QMessageBox.No,QMessageBox.No)==QMessageBox.Yes:
            self.set_target(i,'')

    def set_target(self,i,path):
        data = deepcopy(self.data)
        f = data['folders'][i]
        f['dst'] = path
        return self.commit(data, 'Папка для жёстких ссылок · '+f['src']+' → '+(path or 'отвязана'))

    def expand(self):
        self.advanced = not self.advanced
        self.draw()
        if self.advanced:
            self.ext.setFocus()

    def save_ext(self):
        data = deepcopy(self.data)
        data['extensions'] = ' '.join(dict.fromkeys(self.ext.text().lower().split()))
        self.commit(data,'Список расширений сохранён')

    def commit(self,data,msg):
        if self.worker:
            return False
        try:
            from core import check_target,validate
            validate(data)
            existing = {(f['src'], f['dst']) for f in self.data['folders']}
            for f in data['folders']:
                if f['dst'] and (f['src'],f['dst']) not in existing:
                    check_target(f['src'],f['dst'])
            save(self.config,data)
        except (ValueError,OSError) as exc:
            QMessageBox.warning(self,'Не удалось сохранить',str(exc))
            return False
        inbox_ui.disarm(self)
        self.data = data
        self.snapshot=None
        watch.write(self.history.path,'serverReview',{})
        self.result = None
        self.log(msg)
        self.draw()
        self.statusBar().showMessage(msg,4000)
        return True

    def edit(self, i=None):
        if self.worker:
            return
        editor = Editor(self,{} if i is None else self.data['folders'][i])
        while editor.exec():
            data = deepcopy(self.data)
            f = editor.data()
            if i is None:
                data['folders'].append(f)
            else:
                if data['folders'][i].get('single'):f['single']=True
                data['folders'][i] = f
            if self.commit(data,'Папка сохранена · '+f['src']):
                break
        editor.deleteLater()

    def toggle(self,i,on):
        data = deepcopy(self.data)
        data['folders'][i]['on'] = on
        if not self.commit(data,('Включена' if on else 'Отключена')+' · '+data['folders'][i]['src']):
            self.draw()

    def remove(self,i):
        data = deepcopy(self.data)
        f = data['folders'].pop(i)
        if QMessageBox.question(self,'Убрать из списка?',f['src']+'\n\nВсе файлы останутся на диске.',
                                QMessageBox.Yes | QMessageBox.No,QMessageBox.No)==QMessageBox.Yes:
            self.commit(data,'Убрана из списка · '+f['src'])

    def export(self):
        name,_ = QFileDialog.getSaveFileName(self,'Экспорт настроек','ThunderBird.json','JSON (*.json)')
        if name:
            try:
                if Path(name).suffix.lower()!='.json':
                    raise ValueError('Выберите файл .json')
                save(Path(name),self.data)
                self.statusBar().showMessage('Экспорт завершён',4000)
            except (OSError,ValueError) as exc:
                QMessageBox.warning(self,'Ошибка экспорта',str(exc))

    def restore(self):
        name,_ = QFileDialog.getOpenFileName(self,'Импорт настроек','','JSON (*.json)')
        if name:
            try:
                data = load(Path(name))
            except (ValueError,OSError) as exc:
                QMessageBox.warning(self,'Ошибка импорта',str(exc))
                return
            if QMessageBox.question(self,'Заменить текущие настройки?',f"Папок в файле — {len(data['folders'])}",
                                    QMessageBox.Yes | QMessageBox.No,QMessageBox.No)==QMessageBox.Yes:
                self.commit(data,'Настройки импортированы')

    def journal(self,body):
        import link_ui
        add(body,row(label('Последние 1 000 событий','muted'),None,button('Журнал импорта и откат',lambda:link_ui.show(self),'primary')))
        view = QPlainTextEdit()
        view.setReadOnly(True)
        view.setObjectName('eventLog')
        view.setPlainText('\n'.join(self.events) or 'Нет событий')
        view.setMinimumHeight(370)
        add(body,view)

    def series(self,body):
        if self.worker:return
        missing=[f['src'] for f in self.enabled() if not f['dst'] and f['kind'] in ('Сериалы','Мультсериалы')]
        if missing:
            warning=button('Не задана папка для жёстких ссылок · Открыть настройки →',lambda:self.navigate(3),'danger')
            warning.setToolTip('\n'.join(missing))
            add(body,warning)
        if not self.result or not self.review.items:
            add(body,label('Выберите источник сериалов и запустите проверку. Исключённые папки можно вернуть в настройках.', 'muted',True),
                row(button('Проверить папки',self.start,'primary'),button('Настройки',lambda:self.navigate(3)),None))
            return
        from preview import FILTERS,Tree,edit,bulk,NEW
        from review import LINKED,READY,OMIT,ERROR
        from history import fields
        review=self.review
        if review.suggestions:
            def confirm_root():
                message='Для предпросмотра выбрана вложенная папка сериалов. Записать новый путь для активных источников и повторить проверку? Видео останутся на месте.\n\n'
                message+='\n'.join(f'{src} → {dst}' for src,dst in review.suggestions.items())
                if QMessageBox.question(self,'Папка для жёстких ссылок',message,QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes:
                    data=deepcopy(self.data)
                    for f in data['folders']:
                        if f['on'] and f['kind'] in ('Сериалы','Мультсериалы') and f['dst'] in review.suggestions:
                            f['dst']=review.suggestions[f['dst']]
                    if self.commit(data,'Уточнена папка для жёстких ссылок'):self.start()
            add(body,button('Обнаружена вложенная папка сериалов · Проверить и сохранить путь',confirm_root,'primary'))
        if self.result[1]:
            add(body,button('Проверка неполная · показать ошибки',lambda:self.navigate(1),'danger'))
        search=QLineEdit(self.query)
        search.setPlaceholderText('Сериал, номер или путь')
        filters=QComboBox()
        filters.addItems(FILTERS)
        filters.setCurrentIndex(self.filter_idx)
        grouped=QCheckBox('По папкам')
        grouped.setChecked(self.ui.value('groups',True,type=bool))
        view=Tree(review,self.ui)
        view.scope=self.scope
        if self.scope is not None:add(body,row(label('Выбор из каталога · '+str(len(self.scope))+' файлов','blue'),None,button('Снять ограничение',self.clear_scope,'link')))
        stats=label('','blue')
        gaps=button('',lambda:self.show_gaps(),'link')
        hint=label('','muted',True)
        def refresh():
            self.query=search.text()
            self.filter_idx=filters.currentIndex()
            self.ui.setValue('groups',grouped.isChecked())
            n=view.apply(filters.currentText(),self.query,grouped.isChecked())
            linked=sum(e.state==LINKED for e in review.items)
            ready=sum(e.state==READY for e in review.items)
            new=sum(e.new and e.state not in (LINKED,OMIT) for e in review.items)
            stats.setText(f'Показано {n} из {len(review.items)}    ·    Добавлено {linked}    ·    Готово {ready}    ·    Новых {new}')
            gaps.setText('Разрывы · '+str(len(review.gaps)))
            if review.initial and not self.result[1]:
                hint.setText('Первая проверка источника. Новые файлы появятся после следующего сравнения.')
            elif self.result[1]:
                hint.setText('Список для сравнения не обновлён из-за ошибок.')
            else:
                hint.setText('Выделяйте строки с Ctrl или Shift. Правки сохраняются локально. Видео не изменяются.')
        def action(reset=False):
            rows=view.selected_entries()
            if not rows:
                self.statusBar().showMessage('Выберите серию или папку',3500)
                return
            old=[(e,fields(e)) for e in review.items]
            if reset:
                for e in rows:
                    if e.state not in (LINKED,ERROR):
                        e.title,e.number,e.excluded=e.original
                review.refresh()
            elif len(rows)==1:
                if not edit(self,review,rows[0]):return
            elif not bulk(self,review,rows):return
            changed=[e for e,prev in old if fields(e)!=prev]
            try:
                self.history.persist(changed)
            except sqlite3.Error as err:
                for e,prev in old:e.title,e.number,e.excluded=prev
                review.refresh()
                QMessageBox.warning(self,'Ошибка сохранения',str(err))
            else:
                self.log('Сохранено правок — '+str(len(changed)))
            refresh()
        def ignore():
            paths=sorted({str(Path(e.src,*e.group[1])) for e in view.selected_entries() if len(e.rel.parts)>1 and not e.single})
            if not paths:
                self.statusBar().showMessage('Выберите папку или серию внутри неё',3500)
                return
            if QMessageBox.question(self,'Исключить папки целиком?',
                    'Пропускать все файлы этих папок, включая скрытые фильтром? Видео останутся на диске. Возврат через настройки. После подтверждения начнётся новая проверка.\n\n'+'\n'.join(paths[:5])+ (f'\nИ ещё {len(paths)-5}' if len(paths)>5 else ''),
                    QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes:
                try:self.history.exclude(paths)
                except sqlite3.Error as err:
                    QMessageBox.warning(self,'Ошибка сохранения',str(err))
                    return
                self.start()
        from inspect_ui import attach,export,compare
        import link_ui,playback
        from inspect_ui import check_season
        attach(self,view,action,ignore)
        view.itemDoubleClicked.connect(lambda item,c:None if item.group else action())
        debounce=QTimer(view)
        debounce.setSingleShot(True)
        debounce.timeout.connect(refresh)
        search.textChanged.connect(lambda:debounce.start(250))
        filters.currentIndexChanged.connect(refresh)
        grouped.toggled.connect(refresh)
        refresh()
        add(body,row(search,filters,grouped),row(stats,None,gaps),row(button('▶ Смотреть',lambda:playback.selected(self,view)),button('Проверить сезон',lambda:check_season(self,view)),button('Сравнить',lambda:compare(self,view),'link'),button('Экспорт',lambda:export(self,view),'link'),None,button('Импорт выбранных…',lambda:link_ui.preview(self,view),'primary')),view,
            row(button('Открыть / изменить',action,'primary'),button('Сбросить правки',lambda:action(True)),
                button('Исключить папку',ignore,'danger'),None,button('Сводка',lambda:self.navigate(1),'link')),hint)
        body.layout().setStretchFactor(view,1)

    def ignored_dialog(self):
        from PySide6.QtWidgets import QListWidget
        dlg=QDialog(self)
        dlg.setWindowTitle('Исключённые папки')
        dlg.resize(660,380)
        layout=QVBoxLayout(dlg)
        choices=QListWidget()
        choices.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        choices.addItems(self.history.ignored())
        layout.addWidget(label('Выберите папки для возврата в следующую проверку.', 'muted'))
        layout.addWidget(choices)
        def restore():
            selected=[i.text() for i in choices.selectedItems()]
            if not selected:return
            try:
                self.history.exclude(selected,True)
                inbox_ui.disarm(self)
            except sqlite3.Error as err:
                QMessageBox.warning(dlg,'Ошибка сохранения',str(err))
                return
            dlg.accept()
        layout.addWidget(row(button('Вернуть выбранные',restore,'primary'),None,button('Закрыть',dlg.reject)))
        if dlg.exec():
            self.result=None
            self.draw()

    def show_gaps(self):
        dlg=QDialog(self)
        dlg.setWindowTitle('Разрывы нумерации внутри сезонов')
        dlg.resize(590,390)
        layout=QVBoxLayout(dlg)
        layout.addWidget(label('Между известными номерами в назначении и готовом списке. Начало и конец сезона не проверяются.', 'muted',True))
        text=QPlainTextEdit()
        text.setReadOnly(True)
        text.setPlainText('\n'.join(self.review.gaps) or 'Разрывов не найдено')
        layout.addWidget(text)
        layout.addWidget(button('Закрыть',dlg.accept))
        dlg.exec()

    def check(self,body):
        add(body,label('Подсчёт видео в исходных папках, включая вложенные. Каждый путь учитывается отдельно.','muted',True))
        if self.worker:
            return
        if not self.enabled():
            add(body,row(button('Выбрать папки',lambda:self.navigate(3),'primary'),None))
            return
        add(body,row(button('Проверить папки',self.start,'primary'),None))
        if not self.result:
            self.folder_list(body,False)
            return
        rows,errors = self.result
        if self.review.items:
            add(body,row(button('Открыть список серий →',lambda:self.navigate(4),'link'),None))
        for path,n,skipped,problems in rows:
            add(body,card(stack(brief(path),label(f'Пропущено ссылок — {skipped}   ·   Ошибок — {problems}','muted')),
                None,label(f'Видео — {n}','title')))
        if errors:
            add(body,label('Неполный результат · ошибки чтения папок и файлов','strong'))
            view = QPlainTextEdit()
            view.setReadOnly(True)
            view.setPlainText('\n'.join(errors))
            add(body,view)

    def start(self,scheduled=False,discovery=False,finished_hashes=None,movie_paths=None,directories=None):
        if self.worker or not self.enabled():
            return
        if not scheduled and not finished_hashes:self.simple_mode=False
        self.worker = Scan(self.data,self.history)
        if scheduled or self.target:
            self.worker.scope=watch.targets(self.history.path,self.target)
            if discovery:self.worker.scope={None}
            self.target=None
        if directories is not None:
            self.worker.scope=set()
            self.worker.directories=directories
        if movie_paths:
            self.worker.scope=set()
            self.worker.movie_paths=movie_paths
        if finished_hashes:
            self.worker.finished_hashes=set(finished_hashes)
            self.worker.scope=set()
            scheduled=False
        self.worker.scheduled=scheduled
        self.worker.qb_config=qbt_ui.config(self)
        if scheduled and self.ui.value('lookupInbox',False,type=bool):
            self.worker.lookup_port=self.ui.value('serverPort',8096,type=int)
            self.worker.lookup_cache=self.lookup_cache
        self.worker.epoch=self.ui.value('autoEpoch','') if self.minutes and self.ui.value('diskWatch',False,type=bool) else ''
        self.worker.root=self.ui.value('autoRoot','')
        self.worker.status.connect(self.progress)
        self.worker.finished.connect(self.done)
        self.navigate(1)
        self.worker.start()

    def progress(self,path,n):
        if self.worker:
            self.status.setText(f'{path} · {n} видео')

    def done(self):
        w = self.worker
        self.worker = None
        if (w.finished_hashes or w.movie_paths) and not w.result:
            if w.movie_paths and w.error:QMessageBox.warning(self,'Фильмы',w.error)
            self.next_page=None
            self.log('Проверка раздачи пропущена · '+(w.error or 'остановлена'))
            w.deleteLater()
            self.navigate(9 if w.movie_paths else getattr(self,'before_check',7))
            if self.exiting:QTimer.singleShot(0,self.close)
            return
        self.result = w.result
        dest,self.next_page=self.next_page,None
        folder,self.folder_scope=self.folder_scope,None
        self.scope=None
        if w.result:
            self.review=w.review
            self.from_cache=False
            if not self.result[1]:
                self.last_scan=w.scan_time
                offline.remember_groups(self)
            if not self.result[1] and not self.review.suggestions:watch.register(self)
            if getattr(self.review,'qb_error',''):self.log(self.review.qb_error)
            if getattr(self.review,'qb_auth',False):self.qb_auth=True
            self.query=""
            self.filter_idx=0
            if self.page==1 and dest is not None:self.page=dest
            elif self.page==1 and self.review.items:self.page=4
            if folder:
                self.page=4
                self.scope={str(Path(e.src)/e.rel) for e in self.review.items if any(f in (Path(e.src)/e.rel).parents for f in (folder if isinstance(folder,list) else [folder]))}
                self.filter_idx=1
            rows, errors = w.result
            msg = ('Выборочно, с учётом сохранённых данных · ' if w.scope is not None else '')+f'Найдено видео — {sum(r[1] for r in rows)} · ошибок — {len(errors)}'
        else:
            msg = w.error or 'Проверка остановлена'
        if w.finished_hashes and w.result:
            msg=f'После загрузки проверено видео · {w.checked_count}. Остальные пути взяты из сохранённого списка.'
        if w.error and self.isVisible() and not self.exiting:QMessageBox.warning(self,'Ошибка проверки',w.error)
        self.log(msg)
        if w.receipts:
            watch.write(self.history.path,'serverReview',{})
            self.snapshot=None
            files=[p for state,p,_ in w.receipts if state=='Создано']
            inbox_ui.announce(self,f'Автоимпорт · создано {len(files)} из {len(w.receipts)}. Подробности в журнале импорта.')
            if files and self.ui.value('checkImports',True,type=bool):
                from arrival import verify
                self.log(verify(self,files)[0])
        if w.completed:
            inbox_ui.announce(self,'Загрузка завершена · '+', '.join(w.completed))
        elif w.fresh and not w.receipts:inbox_ui.announce(self,f'Новых видео · {w.fresh}. Откройте раздел «Новинки».')
        w.deleteLater()
        self.draw()
        self.statusBar().showMessage(msg,6000)
        if self.exiting:
            QTimer.singleShot(0,self.close)
            return
        if folder and self.result:
            from identify_ui import offer
            if isinstance(folder,list):
                from batch_import import review_many
                review_many(self,folder)
            else:offer(self,folder)

    def closeEvent(self,event):
        self.exiting=True
        if getattr(self,'art_job',None):self.art_job.wait()
        if getattr(self,'season_job',None):
            self.season_job.requestInterruption()
            self.season_job.wait()
        self.discovery_timer.stop()
        self.monitor.stop()
        self.timer.stop()
        for job in self.arrivals:job.requestInterruption()
        if self.arrivals and not self.worker:
            self.close_pending=True
            self.timer.stop()
            self.statusBar().showMessage('Завершаем запросы Jellyfin…')
            event.ignore()
            return
        if self.worker:
            self.worker.requestInterruption()
            event.ignore()
            self.statusBar().showMessage('Останавливаем проверку…')
        else:
            self.timer.stop()
            self.ui.setValue('geometry',self.saveGeometry())
            self.ui.sync()
            if hasattr(self,'tray'):self.tray.hide()
            super().closeEvent(event)
            if getattr(self,'primary_instance',False):QTimer.singleShot(0,QApplication.instance().quit)


def setup():
    os.chdir(ROOT)
    desktop.identity()
    app = QApplication(sys.argv)
    app.setApplicationName('ThunderBirdMediaManager')
    app.setApplicationDisplayName('ThunderBird')
    app.setStyle('Fusion')
    from PySide6.QtCore import QTranslator, QLibraryInfo
    from PySide6.QtGui import QPalette, QColor
    tr = QTranslator(app)
    for directory in (ROOT/'runtime/PySide6/translations', Path(QLibraryInfo.path(QLibraryInfo.TranslationsPath))):
        if tr.load(str(directory/'qtbase_ru.qm')):
            app.installTranslator(tr)
            app.translator = tr
            break
    palette = app.palette()
    palette.setColor(QPalette.HighlightedText, QColor('#ffffff'))
    palette.setColor(QPalette.Highlight, QColor('#204463'))
    app.setPalette(palette)
    app.setWindowIcon(QIcon(str(ROOT/'assets/bird.png')))
    app.setStyleSheet((ROOT/'assets/style.qss').read_text(encoding='utf8'))
    return app


def start_window(folder):
    folder.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(folder / 'settings.lock'))
    if not lock.tryLock(0):
        return None
    from collection_data import backup
    backup(folder,automatic=True)
    window = Window(folder / 'settings.json')
    window.settings_lock = lock
    return window


def main():
    app = setup()
    folder = Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation))
    try:
        window = start_window(folder)
        if window is None:
            QMessageBox.warning(None,'ThunderBird','Программа уже запущена или папка настроек недоступна. Проверьте значок ThunderBird в трее.')
            sys.exit(0)
    except (OSError, ValueError, sqlite3.Error) as exc:
        QMessageBox.critical(None,'Ошибка настроек',str(folder)+'\n'+str(exc))
        sys.exit(1)
    app.setQuitOnLastWindowClosed(False)
    window.primary_instance=True
    if '--tray' not in sys.argv or not desktop.tray(window):window.show()
    try:
        sys.exit(app.exec())
    finally:
        window.settings_lock.unlock()
