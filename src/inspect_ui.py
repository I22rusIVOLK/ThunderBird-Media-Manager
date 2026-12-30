from pathlib import Path
from media_cache import Cache
import sqlite3
from playback import play,season
import os
import subprocess
from PySide6.QtCore import QThread,Signal,QUrl,Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QApplication,QDialog,QDialogButtonBox,QFileDialog,QLabel,QMenu,
    QMessageBox,QPlainTextEdit,QPushButton,QVBoxLayout,QHBoxLayout,QComboBox,QTableWidget,QTableWidgetItem)
from diagnostics import source,peers,probe,binary,report,write_reports,describe


def reveal(parent,path):
    try:
        if os.name=='nt':
            explorer=Path(os.environ['SystemRoot'])/'explorer.exe'
            subprocess.Popen([str(explorer),'/select,',str(path)])
        elif not QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent))):
            raise OSError('Не удалось открыть папку')
    except OSError as err:
        QMessageBox.warning(parent,'Проводник',str(err))


def export(parent,tree):
    review=tree.review
    displayed=[e for i in range(tree.topLevelItemCount()) for e in tree.topLevelItem(i).entries]
    groups=[('По фильтру',displayed),('Выделенные строки',tree.selected_entries()),('Все серии',review.items)]
    dlg=QDialog(parent)
    dlg.setWindowTitle('Экспорт · JSON + HTML')
    layout=QVBoxLayout(dlg)
    choice=QComboBox()
    for title,items in groups:choice.addItem(f'{title} · {len(items)}')
    layout.addWidget(choice)
    layout.addWidget(QLabel('Включены полные пути и уже прочитанные свойства видео.\nОшибки и разрывы приводятся для всей проверки.\nОтчёты сохраняются локально.'))
    buttons=QDialogButtonBox(QDialogButtonBox.Save|QDialogButtonBox.Cancel)
    buttons.button(QDialogButtonBox.Save).setText('Выбрать папку')
    buttons.button(QDialogButtonBox.Cancel).setText('Отмена')
    buttons.accepted.connect(dlg.accept)
    buttons.rejected.connect(dlg.reject)
    layout.addWidget(buttons)
    if not dlg.exec():return
    title,entries=groups[choice.currentIndex()]
    if not entries:
        QMessageBox.information(parent,'Экспорт','Нет строк для выбранного варианта.')
        return
    folder=QFileDialog.getExistingDirectory(parent,'Куда сохранить JSON и HTML?',parent.ui.value('reportdir',''))
    if not folder:return
    try:
        files=write_reports(folder,report(review,entries,title,parent.result[1]))
    except (OSError,ValueError) as err:
        QMessageBox.warning(parent,'Не удалось записать отчёт',str(err))
        return
    parent.ui.setValue('reportdir',folder)
    parent.log(f'Экспортировано строк — {len(entries)}')
    if QMessageBox.question(parent,'Сохранены два отчёта','\n'.join(map(str,files))+'\n\nПоказать JSON в папке?')==QMessageBox.Yes:
        reveal(parent,files[0])


class Reader(QThread):
    read=Signal(str,dict)
    def __init__(self,exe,paths,cache,force):
        self.cache,self.force=cache,force
        super().__init__()
        self.exe,self.paths=exe,paths

    def run(self):
        for p in self.paths:
            if self.isInterruptionRequested():return
            try:m=self.cache.read(p,lambda path:probe(self.exe,path),self.force)
            except (OSError,sqlite3.Error) as err:m={'error':str(err)}
            self.read.emit(p,m)


class Comparison(QDialog):
    def __init__(self,parent,review,paths):
        super().__init__(parent)
        self.review,self.paths=review,paths
        self.reader=None
        self.cache=Cache(parent.config.parent)
        self.setWindowTitle('Сравнение файлов' if len(paths)>1 else 'Свойства видео')
        self.resize(930,480)
        layout=QVBoxLayout(self)
        self.note=QLabel('Выберите строку, чтобы увидеть путь и причину. FFprobe запускается по кнопке.')
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        t=self.table=QTableWidget(len(paths),7)
        t.setHorizontalHeaderLabels(['Файл','Размер, МиБ','Длительность','Разрешение','Кодек','кбит/с','Аудиодорожки'])
        t.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        t.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        t.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        t.setStyleSheet('QTableWidget{background:#151c29;selection-background-color:#204463;gridline-color:#283445} QHeaderView::section{background:#233044;color:#c7d6ef;border:0;padding:6px}')
        for i,width in enumerate([240,105,110,105,80,75,240]):t.setColumnWidth(i,width)
        layout.addWidget(t)
        self.detail=QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setMaximumHeight(110)
        layout.addWidget(self.detail)
        self.indices={path:i for i,path in enumerate(paths)}
        for path in paths:self.fill(path,review.media.get(path,{}))
        t.currentCellChanged.connect(self.details)
        t.setCurrentCell(0,0)
        bar=QHBoxLayout()
        self.start=QPushButton('Прочитать свойства · FFprobe')
        self.start.clicked.connect(lambda:self.scan(True))
        bar.addWidget(self.start)
        for text,fn in [('▶ Смотреть',lambda:play(self,self.current())),('Показать в папке',lambda:reveal(self,self.current())),('Закрыть',self.reject)]:
            b=QPushButton(text)
            b.clicked.connect(fn)
            bar.addWidget(b)
        layout.addLayout(bar)
        self.pref=None

    def choices(self,e,tree):
        from uuid import uuid5,NAMESPACE_URL
        self.pref='versions/'+uuid5(NAMESPACE_URL,str(sorted(e.slots()))).hex
        self.preferred=QLabel()
        self.preferred.setWordWrap(True)
        self.preferred.setTextFormat(Qt.PlainText)
        self.layout().addWidget(self.preferred)
        def update():
            saved=self.parent().ui.value(self.pref,'')
            self.preferred.setText('Предпочтительно · '+saved if saved else 'Выберите версию. Файлы в библиотеке останутся на месте.')
        update()
        def choose():
            import sqlite3
            if self.reader and self.reader.isRunning():return
            path=self.current()
            others=[x for x in self.review.items if source(x) in self.paths and source(x)!=path and set(x.slots())==set(e.slots()) and not x.excluded and x.state=='Конфликт']
            occupied=any(self.review.occupied.get(k) for k in e.slots())
            incoming=any(source(x)==path and x.state=='Конфликт' for x in self.review.items)
            if occupied and incoming:
                others=[]
                msg='Номер занят в библиотеке. Сохранить предпочтение без замены? Конфликт останется до освобождения номера.'
            elif others:
                msg=f'Исключить из импорта остальные исходники с этим номером ({len(others)})? Вернуть их можно через «Сбросить правки».'
            else:msg='Сохранить отметку без изменения файлов?'
            if QMessageBox.question(self,'Предпочтительная версия',msg+'\n\n'+path,QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
            for x in others:x.excluded=True
            try:self.parent().history.persist(others)
            except sqlite3.Error as err:
                for x in others:x.excluded=False
                QMessageBox.warning(self,'Ошибка сохранения',str(err))
                return
            self.parent().ui.setValue(self.pref,path)
            self.review.refresh()
            update()
            self.changed=True
            self.accept()
        b=QPushButton('Предпочесть выбранную версию')
        b.clicked.connect(choose)
        self.layout().addWidget(b)

    def current(self):
        return list(self.paths)[self.table.currentRow()]

    def details(self,*args):
        path=self.current()
        self.detail.setPlainText((self.review.alerts.get(path,'')+'\n' if path in self.review.alerts else '')+path+'\n'+self.paths[path]+'\n'+describe(self.review.media.get(path)))

    def fill(self,path,m):
        if m:self.review.media[path]=m
        if self.reader and m:
            self.completed+=1
            self.note.setText(f'Чтение свойств · {self.completed} из {len(self.paths)}')
        size=m.get('bytes')
        sec=m.get('seconds')
        val='—'
        if sec is not None:
            h,rem=divmod(round(sec),3600)
            val=f'{h}:{rem//60:02}:{rem%60:02}'
        cells=[Path(path).name,f'{size/1048576:.2f}' if size is not None else '—',
               'Ошибка' if m.get('error') else val,m.get('resolution') or '—',m.get('codec') or '—',str(m.get('bitrate') or '—'),', '.join(m.get('audio',[])) or '—']
        for c,text in enumerate(cells):
            item=QTableWidgetItem(text)
            item.setToolTip(path+'\n'+self.paths[path])
            self.table.setItem(self.indices[path],c,item)
        if self.table.currentRow()>=0:self.details()

    def scan(self,force=False):
        if self.reader and self.reader.isRunning():
            self.reader.requestInterruption()
            self.note.setText('Остановка после текущего файла…')
            return
        exe=self.parent().ui.value('ffprobe','') or binary()
        if not exe or not Path(exe).is_file():
            exe,_=QFileDialog.getOpenFileName(self,'Выберите ffprobe.exe из каталога Jellyfin','','FFprobe (ffprobe.exe ffprobe)')
            if not exe:return
            self.parent().ui.setValue('ffprobe',exe)
        self.completed=0
        self.reader=Reader(exe,list(self.paths),self.cache,force)
        self.reader.read.connect(self.fill)
        self.reader.finished.connect(self.finished_read)
        self.start.setText('Остановить')
        self.note.setText(f'Чтение свойств · файлов {len(self.paths)}')
        self.reader.start()
        if hasattr(self,"controls"):self.controls.update()

    def finished_read(self):
        self.start.setText('Обновить · FFprobe')
        self.review.refresh()
        self.highlight()
        if hasattr(self,'controls'):self.controls.update()
        self.changed=True

    def highlight(self):
        from PySide6.QtGui import QColor
        flagged=[p for p in self.paths if p in self.review.alerts]
        for p,i in self.indices.items():
            item=self.table.item(i,0)
            item.setText(('⚠ ' if p in flagged else '')+Path(p).name)
            item.setForeground(QColor('#ffca77' if p in flagged else '#eef6ff'))
            item.setToolTip(self.review.alerts.get(p,'')+'\n'+p)
        missing=sum(not self.review.media.get(p,{}).get('seconds') for p in self.paths)
        self.note.setText(f'Файлов — {len(self.paths)}   ·   Без длительности — {missing}   ·   Требуют внимания — {len(flagged)}. Номера не менялись.')
        if flagged:self.table.setCurrentCell(self.indices[flagged[0]],0)
        self.details()

    def reject(self):
        if self.reader and self.reader.isRunning():
            self.reader.requestInterruption()
            self.note.setText('Дождитесь завершения текущего файла и закройте окно.')
            return
        super().reject()


def compare(parent,tree):
    rows=tree.selected_entries()
    if not rows:
        parent.statusBar().showMessage('Выберите файл или группу',3000)
        return
    paths={}
    for e in rows:
        paths.setdefault(source(e),e.state+' · '+e.note)
        for path,reason in peers(tree.review,e):
            paths.setdefault(path,reason)
    if len(paths)>100:
        QMessageBox.information(parent,'Сравнение','Выберите до 100 файлов с учётом конфликтующих строк.')
        return
    dlg=Comparison(parent,tree.review,paths)
    if len(rows)==1 and rows[0].state=='Конфликт' and len(paths)>1:
        dlg.choices(rows[0],tree)
    dlg.exec()
    if getattr(dlg,'changed',False):parent.draw()
    dlg.deleteLater()


def attach(parent,tree,action,ignore):
    def menu(pos):
        item=tree.itemAt(pos)
        if not item:return
        if not item.isSelected():
            tree.clearSelection()
            tree.setCurrentItem(item)
        e=item.entries[0]
        path=str(Path(e.src,*e.group[1])) if item.group else source(e)
        popup=QMenu(tree)
        if not item.group:popup.addAction('▶ Смотреть',lambda:play(parent,source(e)))
        popup.addAction('Проверить сезон…',lambda:check_season(parent,tree))
        popup.addAction('Открыть / изменить',lambda:action())
        popup.addAction('Свойства и сравнение…',lambda:compare(parent,tree))
        popup.addAction('Показать в Проводнике',lambda:reveal(parent,path))
        popup.addAction('Копировать путь',lambda:QApplication.clipboard().setText(path))
        popup.addSeparator()
        popup.addAction('Экспорт отчёта…',lambda:export(parent,tree))
        popup.addAction('Исключить папку…',ignore)
        popup.exec(tree.viewport().mapToGlobal(pos))
        popup.deleteLater()
    tree.setContextMenuPolicy(Qt.CustomContextMenu)
    tree.customContextMenuRequested.connect(menu)


def check_season(parent,tree):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QInputDialog
    keys=list(dict.fromkeys(season(e) for e in tree.selected_entries() if season(e)))
    if not keys:
        QMessageBox.information(parent,'Проверка сезона','Выберите серию с номером сезона или папку сериала.')
        return
    key=keys[0]
    if len(keys)>1:
        labels=[f'{i+1}. {title} · сезон {s} · {Path(group[0],*group[1])}' for i,(group,title,s) in enumerate(keys)]
        value,ok=QInputDialog.getItem(parent,'Проверка сезона','Выберите сезон',labels,0,False)
        if not ok:return
        key=keys[labels.index(value)]
    rows=sorted((e for e in tree.review.items if season(e)==key),key=lambda e:e.number)
    paths={source(e):f'{e.title} · {e.number or e.hold}' for e in rows}
    dlg=Comparison(parent,tree.review,paths)
    dlg.setWindowTitle(f'Проверка сезона {key[2]} · {rows[0].title}')
    from season_ui import Controls
    dlg.controls=Controls(dlg,rows)
    timer=QTimer(dlg)
    timer.setSingleShot(True)
    timer.timeout.connect(dlg.scan)
    timer.start(0)
    dlg.exec()
    timer.stop()
    if getattr(dlg,'rescan',False):
        parent.result=None
        parent.start()
    elif getattr(dlg,'changed',False):parent.draw()
    dlg.deleteLater()
