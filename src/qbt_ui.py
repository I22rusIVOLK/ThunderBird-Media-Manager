from PySide6.QtCore import QThread
from PySide6.QtWidgets import QDialog,QVBoxLayout,QLineEdit,QSpinBox,QCheckBox,QMessageBox
import qbt,vault

def config(w):
    if not w.ui.value('qbEnabled',False,type=bool):return None
    if getattr(w,'qb_auth',False):return False
    return (w.ui.value('qbPort',8080,type=int),None if w.ui.value('qbKeyMode',False,type=bool) else w.ui.value('qbUser','admin'),getattr(w,'qb_pass',''))

class Probe(QThread):
    def run(self):
        self.ok=False
        try:
            _,count=qbt.read(self.config,{},self.isInterruptionRequested)
            self.message=f'Подключено · раздач в клиенте {count}'
            self.ok=True
        except Exception as exc:self.message=qbt.explain(exc)

class Settings(QDialog):
    def __init__(self,w):
        super().__init__(w)
        from app import label,row,button
        self.w=w
        self.setWindowTitle('qBittorrent · локальный веб-интерфейс')
        self.setMinimumWidth(530)
        self.job=None
        lay=QVBoxLayout(self)
        self.on=QCheckBox('Проверять раздачи при сканировании папок')
        self.on.setChecked(config(w) is not None)
        lay.addWidget(self.on)
        lay.addWidget(label('Только HTTP на этом компьютере. В qBittorrent включите веб-интерфейс на 127.0.0.1 с паролем.','muted',True))
        self.port=QSpinBox()
        self.port.setRange(1,65535)
        self.port.setValue(w.ui.value('qbPort',8080,type=int))
        lay.addWidget(row(label('http://127.0.0.1'),self.port,None))
        self.keymode=QCheckBox('Вход по API-ключу qBittorrent')
        self.keymode.setChecked(w.ui.value('qbKeyMode',False,type=bool))
        lay.addWidget(self.keymode)
        self.user=QLineEdit(w.ui.value('qbUser','admin'))
        self.user.setPlaceholderText('Имя пользователя')
        self.password=QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        self.password.setPlaceholderText('Пароль веб-интерфейса')
        lay.addWidget(self.user)
        lay.addWidget(self.password)
        self.password.textChanged.connect(self.invalidate)
        self.user.textChanged.connect(self.invalidate)
        self.port.valueChanged.connect(self.invalidate)
        self.keep=QCheckBox('Сохранить пароль в диспетчере учётных данных Windows')
        self.keep.setChecked(w.ui.value('qbKeep',False,type=bool))
        lay.addWidget(self.keep)
        self.note=label('Проверка подключения не меняет раздачи. Без подтверждения готовности автоимпорт будет пропущен.','blue',True)
        lay.addWidget(self.note)
        self.test=button('Проверить подключение',self.begin)
        self.save=button('Сохранить',self.commit,'primary')
        lay.addWidget(row(self.test,None,button('Отмена',self.reject),self.save))
        self.old=(self.port.value(),self.account())
        self.keymode.toggled.connect(self.switch)
        self.switch()
        self.active=[self.keymode,self.on,self.user,self.password,self.port,self.keep,self.test,self.save]

    def account(self):
        return None if self.keymode.isChecked() else self.user.text().strip()

    def switch(self):
        keymode=self.keymode.isChecked()
        self.user.setVisible(not keymode)
        self.password.clear()
        name='ключ' if keymode else 'пароль'
        self.keep.setText(f'Сохранить {name} в диспетчере учётных данных Windows')
        hint='Вставьте ключ qbt_…' if keymode else 'Пароль веб-интерфейса'
        if config(self.w) is not None and (self.port.value(),self.account())==self.old:
            hint='Пусто — использовать прежний '+name
        self.password.setPlaceholderText(hint)
        self.invalidate()

    def invalidate(self,*_):
        self.valid=None
        self.note.setText('Проверьте подключение с новыми параметрами.')

    def begin(self):
        port=self.port.value()
        user=self.account()
        password=self.password.text().strip() if user is None else self.password.text()
        if not password and (port,user)==self.old:
            password=getattr(self.w,'qb_pass','')
            if not password and self.w.ui.value('qbKeep',False,type=bool):
                try:password=vault.read(port,'qBittorrent')
                except OSError:pass
        if user is None and not password:
            self.note.setText("Вставьте API-ключ qBittorrent.")
            return
        if user=="" or not password or len(password.encode('utf-16-le'))>512:
            self.note.setText('Введите логин и пароль длиной до 256 символов.')
            return
        self.valid=None
        self.job=Probe(self)
        self.job.config=port,user,password
        self.job.finished.connect(self.done_probe)
        for widget in self.active:widget.setEnabled(False)
        self.note.setText('Подключаемся…')
        self.job.start()

    def done_probe(self):
        job,self.job=self.job,None
        for widget in self.active:widget.setEnabled(True)
        self.note.setText(job.message)
        if job.ok:
            self.on.setChecked(True)
            self.valid=job.config
        job.config=None
        job.deleteLater()

    def reject(self):
        if not self.job:super().reject()

    def commit(self):
        w=self.w
        enabled=self.on.isChecked()
        keep=enabled and self.keep.isChecked()
        port,user=self.port.value(),self.account()
        password=''
        if enabled:
            valid=getattr(self,'valid',None)
            if not valid or (port,user)!=valid[:2]:
                self.note.setText('Сначала нажмите «Проверить подключение».')
                return
            password=valid[2]
        try:
            if keep:vault.save(port,password,'qBittorrent')
            if w.ui.value('qbKeep',False,type=bool) and (not keep or port!=self.old[0]):
                vault.forget(self.old[0],'qBittorrent')
        except OSError:
            self.note.setText('Не удалось обновить диспетчер учётных данных Windows.')
            return
        if not enabled and w.ui.value('qbEnabled',False,type=bool):
            import inbox_ui
            inbox_ui.disarm(w)
        w.qb_pass='' if keep else password
        w.qb_auth=False
        for k,v in dict(qbPort=port,qbUser=self.user.text().strip(),qbKeyMode=user is None,qbEnabled=enabled,qbKeep=keep).items():w.ui.setValue(k,v)
        w.result=None
        self.accept()

def edit(w):
    dlg=Settings(w)
    if dlg.exec():w.draw()
    dlg.deleteLater()
