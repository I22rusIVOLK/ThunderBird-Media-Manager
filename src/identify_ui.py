"""Review a scoped import before passing it to the existing link confirmation."""
from copy import copy
from pathlib import Path
import sqlite3
from PySide6.QtCore import QThread,QTimer
from PySide6.QtWidgets import (QDialog,QCheckBox,QVBoxLayout,QMessageBox,QSpinBox,QComboBox,
    QInputDialog,QLineEdit,QPlainTextEdit)
from history import fields
from review import READY,LINKED,parse
from catalog import Client
from identify import editable,proposed,suggest,search,title_parts,folder_title
import link_ui,vault

class Search(QThread):
    def run(self):
        self.choices=[]
        self.error=''
        try:self.choices=search(self.client,self.text)
        except Exception as exc:
            self.error=str(exc) if type(exc)==ValueError else 'Поиск недоступен. Проверьте Jellyfin или укажите год вручную.'
        finally:self.client=None

class Wizard(QDialog):
    def __init__(self,w,folder,rows):
        from app import label,row,button
        super().__init__(w)
        self.w=w
        self.job=None
        self.rows=rows
        self.change=[e for e in rows if editable(e)]
        self.dest=self.change[0].dst
        self.review=w.review
        self.setWindowTitle('Добавить сериал · проверка оформления')
        self.resize(925,610)
        lay=QVBoxLayout(self)
        lay.addWidget(label(str(folder),'title',True))
        names=self.review.names[self.dest]
        title,reason=suggest(folder,rows,names)
        self.folder=folder
        self.choice=title
        self.language=QComboBox()
        self.language.addItems(['Как выбрано','Русское','Оригинальное'])
        self.language.setCurrentIndex(w.ui.value('titleLanguage',0,type=int))
        if self.language.currentIndex() and title_parts(title)[1] and title not in names:
            title,reason=folder_title(title,rows,folder,names,self.language.currentIndex()==2)
        self.name=QComboBox()
        self.name.setEditable(True)
        self.name.setInsertPolicy(QComboBox.NoInsert)
        self.name.setMinimumContentsLength(27)
        self.name.addItems(sorted(names))
        self.name.setCurrentIndex(-1)
        self.name.setEditText(title)
        self.name.lineEdit().setPlaceholderText('Название (год)')
        self.status=label(reason,'blue',True)
        lay.addWidget(self.status)
        self.lookup=button('Найти через Jellyfin',self.begin)
        self.lookup.setToolTip('Поиск по названию и году через поставщиков метаданных сервера')
        lay.addWidget(row(label('Сериал'),self.name,self.lookup))
        auto=QCheckBox('В следующий раз искать год через Jellyfin автоматически, если ключ сохранён')
        auto.setChecked(w.ui.value('autoSeriesLookup',False,type=bool))
        auto.setToolTip('Название нового сериала передаётся локальному серверу и его поставщикам метаданных.')
        auto.toggled.connect(lambda enabled:w.ui.setValue('autoSeriesLookup',enabled))
        lay.addWidget(row(label('Название папки'),self.language,None))
        self.language.currentIndexChanged.connect(self.change_language)
        lay.addWidget(auto)
        self.season=QSpinBox()
        self.season.setRange(0,999)
        self.season.setSpecialValueText('Пропустить')
        self.season.setMinimumWidth(128)
        self.season.setEnabled(any(proposed(e,1) and not e.number for e in self.change))
        lay.addWidget(row(label('Сезон для файлов без метки, например 01.mkv'),self.season,None))
        lay.addWidget(label(self.dest,'muted',True))
        self.stats=label('','blue',True)
        lay.addWidget(self.stats)
        self.info=QPlainTextEdit()
        self.info.setReadOnly(True)
        lay.addWidget(self.info)
        lay.addWidget(label('Сохраняются только предложенные правки. Существующие ссылки и ручные правки пропускаются. Создание ссылок подтверждается отдельно.','muted',True))
        self.go=button('К импорту…',self.accept,'primary')
        self.save=button('Сохранить правки',lambda:self.done(2))
        lay.addWidget(row(button('Отмена',self.reject),None,self.save,self.go))
        self.delay=QTimer(self)
        self.delay.setSingleShot(True)
        self.delay.timeout.connect(self.render)
        self.name.editTextChanged.connect(self.queue_render)
        self.season.valueChanged.connect(self.render)
        self.render()

        candidate=getattr(rows[0],'candidate',None)
        if candidate and title not in names:
            self.choice=candidate
            self.change_language()
            self.status.setText('Предложение Jellyfin · проверьте название и год')
        elif auto.isChecked() and title and title not in names and not title_parts(title)[1]:
            self.begin(True)

    def change_language(self):
        index=self.language.currentIndex()
        self.w.ui.setValue('titleLanguage',index)
        value=self.choice
        if not title_parts(value)[1]:value=self.name.currentText()
        if not index:
            self.name.setEditText(value)
            self.status.setText('Название из выбранного результата')
        elif title_parts(value)[1]:
            title,reason=folder_title(value,self.rows,self.folder,self.review.names[self.dest],index==2)
            self.name.setEditText(title)
            self.status.setText(reason)

    def queue_render(self):
        if len(self.review.items)<1000:return self.render()
        self.go.setDisabled(True)
        self.save.setDisabled(True)
        self.delay.start(220)

    def render(self):
        self.delay.stop()
        title=self.name.currentText().strip()
        draft=copy(self.review)
        clones={id(e):copy(e) for e in self.change}
        for e in self.change:
            c=clones[id(e)]
            c.title=title
            c.number=proposed(e,self.season.value())
        draft.items=[clones[id(e)] if id(e) in clones else copy(e) for e in self.review.items]
        draft.refresh()
        self.changes=[(e,clones[id(e)]) for e in self.change]
        self.ready=[e for e,c in self.changes if c.state==READY]
        self.stats.setText(f'Всего {len(self.rows)}    ·    Готово {len(self.ready)}    ·    Проверить {len(self.change)-len(self.ready)}    ·    Пропущено {len(self.rows)-len(self.change)}')
        lines=[]
        for e in self.rows:
            c=clones.get(id(e))
            if not c:lines.append(f'Пропуск · {e.rel} · {e.hold or e.note or e.state}')
            else:
                result=c.target if c.state==READY else c.note
                lines.append(f'{c.state} · {e.rel}\n   → {result}'+(' · '+c.hint if c.hint else ''))
        self.info.setPlainText('\n\n'.join(lines))
        self.go.setEnabled(bool(self.ready) and not self.job)
        self.save.setEnabled(bool(self.ready) and not self.job)

    def begin(self,automatic=False):
        if self.job:return
        port=self.w.ui.value('serverPort',8096,type=int)
        try:key=vault.read(port)
        except (OSError,ValueError):key=''
        if not key and automatic:return
        if not key:
            key,ok=QInputDialog.getText(self,'Локальный Jellyfin',f'API-ключ для 127.0.0.1 на порту {port} · только для поиска',QLineEdit.Password)
            if not ok:return
        try:client=Client(key.strip(),port)
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.job=Search(self)
        self.job.client=client
        self.job.text=self.name.currentText()
        self.job.finished.connect(self.finished_search)
        for widget in (self.name,self.lookup,self.go,self.save):widget.setDisabled(True)
        self.status.setText('Поиск через Jellyfin…')
        self.job.start()

    def finished_search(self):
        job,self.job=self.job,None
        job.deleteLater()
        if job.isInterruptionRequested():return super().reject()
        self.name.setEnabled(True)
        self.lookup.setEnabled(True)
        self.render()
        if not job.choices:
            self.status.setText(job.error or 'Нет совпадений. Измените запрос или введите название с годом.')
            return
        choice,ok=QInputDialog.getItem(self,'Результаты Jellyfin','Выберите сериал по году премьеры',job.choices,0,False)
        if ok:
            self.choice=job.choices[job.choices.index(choice)]
            self.change_language()
            return
        self.status.setText('Выбрано из результатов Jellyfin' if ok else 'Выбор отменён')

    def reject(self):
        if self.job:
            self.job.requestInterruption()
            self.status.setText('Ждём завершения запроса…')
        else:super().reject()

    def selected_entries(self):
        return [e for e in self.ready if e.state==READY]

    def commit(self):
        previous=[(e,fields(e)) for e,c in self.changes if c.state==READY]
        for e,c in self.changes:
            if c.state==READY:e.title,e.number=c.title,c.number
        self.review.refresh()
        try:self.w.history.persist([e for e,old in previous if fields(e)!=old])
        except sqlite3.Error as exc:
            for e,old in previous:e.title,e.number,e.excluded=old
            self.review.refresh()
            QMessageBox.warning(self.w,'Сохранение',str(exc))
            return False
        return True

def offer(w,folder):
    rows=[e for e in w.review.items if str(Path(e.src)/e.rel) in w.scope]
    if not rows:
        QMessageBox.information(w,'Добавить сериал','В этой папке не найдено доступных видео.')
        return
    if w.result[1] or w.review.suggestions:return
    if any(Path(f['src'])==folder and not f.get('single') for f in w.enabled()):return
    if len({e.group for e in rows})!=1 or not any(editable(e) and e.dst for e in rows):return
    dlg=Wizard(w,folder,rows)
    action=dlg.exec()
    if action and dlg.commit():
        w.draw()
        if action==QDialog.Accepted:link_ui.preview(w,dlg)
    dlg.deleteLater()
