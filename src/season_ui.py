import re,sqlite3
from PySide6.QtWidgets import QPushButton,QHBoxLayout,QMessageBox,QInputDialog,QDialog,QVBoxLayout,QPlainTextEdit,QLabel
from diagnostics import source
from review import LINKED,parse,code,READY
from linkops import require
import correction,link_ui

class Controls:
    def __init__(self,dlg,rows):
        self.dlg=dlg
        self.entries={source(e):e for e in rows}
        bar=QHBoxLayout()
        self.fix=QPushButton()
        self.fix.clicked.connect(self.apply)
        self.mute=QPushButton()
        self.mute.clicked.connect(self.ignore)
        bar.addWidget(self.fix)
        bar.addWidget(self.mute)
        dlg.layout().addLayout(bar)
        dlg.table.currentCellChanged.connect(self.update)
        self.update()

    def update(self,*args):
        d=self.dlg
        p=d.current()
        e=self.entries[p]
        alert=d.review.all_alerts.get(p,'')
        self.suggestion=re.search(r'Проверьте (S\d+E\d+(?:-E\d+)?)',alert)
        idle=not (d.reader and d.reader.isRunning())
        self.fix.setEnabled(idle and (bool(self.suggestion) or e.state==LINKED))
        self.fix.setText('Применить '+self.suggestion[1]+'…' if self.suggestion else 'Изменить номер ссылки…')
        self.mute.setEnabled(idle and bool(alert))
        self.mute.setText('Вернуть предупреждение' if alert and p not in d.review.alerts else 'Игнорировать предупреждение')

    def ignore(self):
        d=self.dlg
        p=d.current()
        r=d.review
        e=self.entries[p]
        mute=p in r.alerts
        reason=r.all_alerts[p]
        try:d.cache.change(p,e.number,reason,mute)
        except (OSError,sqlite3.Error) as err:
            QMessageBox.warning(d,'Не удалось сохранить',str(err))
            return
        if mute:r.muted[p]=(e.number,reason)
        else:r.muted.pop(p,None)
        r.refresh()
        d.changed=True
        d.highlight()
        d.table.setCurrentCell(d.indices[p],0)
        self.update()

    def apply(self):
        d=self.dlg
        w=d.parent()
        e=self.entries[d.current()]
        number=self.suggestion[1] if self.suggestion else ''
        if not number:
            number,ok=QInputDialog.getText(d,'Исправление номера','Номер в том же сезоне, например S03E23-E24',text=e.number)
            if not ok:return
        try:
            require(parse(number),'Неверный номер')
            number=code(*parse(number))
            linked=e.state==LINKED
            if linked:
                require(not d.review.suggestions and not d.review.partial,'Проверьте папку назначения и повторите сканирование.')
                c=correction.prepare(e,number)
                before,after=str(c.old),str(c.new)
            else:
                old=e.number
                before=e.target or e.number or 'Номер не задан'
                try:
                    e.number=number
                    d.review.refresh()
                    require(e.state==READY,e.note)
                    after=e.target
                finally:
                    e.number=old
                    d.review.refresh()
            preview=QDialog(d)
            preview.setWindowTitle('Исправление номера · '+number)
            preview.resize(780,345)
            layout=QVBoxLayout(preview)
            layout.addWidget(QLabel('Изменится только имя жёсткой ссылки. Исходник останется на месте.' if linked else 'Сохранится правка для будущего импорта. Ссылка не создаётся.'))
            info=QPlainTextEdit()
            info.setReadOnly(True)
            info.setPlainText(f'Исходник\n{source(e)}\n\nБыло\n{before}\n\nСтанет\n{after}')
            layout.addWidget(info)
            from app import button,row
            layout.addWidget(row(button('Отмена',preview.reject),None,button('Переименовать ссылку' if linked else 'Сохранить номер',preview.accept,'primary')))
            if not preview.exec():return
            if linked:
                correction.apply(link_ui.journal(w),c)
                w.log('Исправлен номер ссылки · '+after)
            else:
                e.number=number
                try:w.history.persist([e])
                except sqlite3.Error:
                    e.number=old
                    raise
                w.log('Сохранён номер · '+number)
            d.rescan=True
            d.accept()
        except (OSError,sqlite3.Error,ValueError) as err:
            QMessageBox.warning(d,'Проверьте номер и пути',str(err))
