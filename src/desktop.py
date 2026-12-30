"""Desktop integration. No service, elevated privileges or separate scheduler."""
import os,sys,ctypes
from pathlib import Path
from PySide6.QtCore import QEvent,QTimer,Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication,QCheckBox,QMenu,QMessageBox,QSystemTrayIcon

ROOT=Path(__file__).resolve().parent.parent
APPID='ThunderBird.MediaManager.Desktop'
RUN=r'Software\Microsoft\Windows\CurrentVersion\Run'
VALUE='ThunderBirdMediaManager'

def identity():
    if os.name!='nt':return
    import winreg
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER,'Software\\Classes\\AppUserModelId\\'+APPID) as k:
            for name,value in [('DisplayName','ThunderBird'),('IconUri',str(ROOT/'assets/bird.ico'))]:
                winreg.SetValueEx(k,name,0,winreg.REG_SZ,value)
        fn=ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
        fn.argtypes=[ctypes.c_wchar_p]
        fn(APPID)
    except (OSError,AttributeError):pass

def launch_command():
    exe=ROOT/'runtime'/'pythonw.exe'
    if not exe.is_file():
        exe=Path(sys.executable).with_name('pythonw.exe')
    if not exe.is_file():raise OSError('pythonw.exe')
    return f'"{exe}" "{ROOT / "app.py"}" --tray'

def startup(on=None):
    if os.name!='nt':return False
    import winreg
    if on is None:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,RUN) as k:
                return winreg.QueryValueEx(k,VALUE)[0]==launch_command()
        except OSError:return False
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER,RUN) as k:
        if on:winreg.SetValueEx(k,VALUE,0,winreg.REG_SZ,launch_command())
        else:
            try:winreg.DeleteValue(k,VALUE)
            except FileNotFoundError:pass

def restore(w,page=None):
    if w.isMinimized():w.showNormal()
    else:w.show()
    w.raise_()
    w.activateWindow()
    if page is not None and not QApplication.activeModalWidget():w.navigate(page)

def quit_app(w):
    if QApplication.activeModalWidget():
        restore(w)
        return
    w.exiting=True
    w.close()

def tray(w):
    if not QSystemTrayIcon.isSystemTrayAvailable():return None
    if hasattr(w,'tray'):return w.tray
    t=w.tray=QSystemTrayIcon(QIcon(str(ROOT/'assets/bird.png')),w)
    t.setToolTip('ThunderBird Media Manager')
    m=w.tray_menu=QMenu(w)
    m.addAction('Открыть ThunderBird',lambda:restore(w))
    m.addAction('Новинки',lambda:restore(w,7))
    m.addAction('Журнал',lambda:restore(w,2))
    def scan():
        if not w.worker and not QApplication.activeModalWidget():
            restore(w,7)
            w.next_page=7
            w.start()
    m.addAction('Проверить папки',scan)
    m.addSeparator()
    m.addAction('Выйти',lambda:quit_app(w))
    t.setContextMenu(m)
    t.messageClicked.connect(lambda:restore(w,7))
    t.activated.connect(lambda reason:restore(w) if reason in (QSystemTrayIcon.Trigger,QSystemTrayIcon.DoubleClick) else None)
    t.show()
    return t

def hide_minimized(w,event):
    if (event.type()==QEvent.WindowStateChange and w.isMinimized() and
        w.ui.value('toTray',False,type=bool) and tray(w)):
        QTimer.singleShot(0,lambda:w.hide() if w.isMinimized() else None)

def settings(w):
    from app import row
    minimize=QCheckBox('Сворачивать в трей')
    minimize.setChecked(w.ui.value('toTray',False,type=bool))
    minimize.setToolTip('Кнопка «Свернуть» прячет окно. Крестик завершает работу.')
    def change(on):
        w.ui.setValue('toTray',on)
        if on:tray(w)
    minimize.toggled.connect(change)
    boot=QCheckBox('Запускать при входе в Windows')
    boot.setEnabled(os.name=='nt')
    boot.setChecked(startup())
    boot.setToolTip('Запуск в трее для текущего пользователя. Если трей недоступен, откроется окно.')
    def toggle(on):
        try:startup(on)
        except OSError:
            boot.setChecked(startup())
            QMessageBox.warning(w,'Автозапуск','Не удалось изменить настройку запуска для текущего пользователя.')
    boot.clicked.connect(toggle)
    return row(minimize,boot,None)
