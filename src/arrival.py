"""Check imported paths with a final library-wide fallback. No server writes."""
from collections import defaultdict
import ntpath
from PySide6.QtCore import QThread,Signal,QTimer,Slot
from PySide6.QtWidgets import QPushButton
from catalog import Client,norm
from review import named
from pathlib import PureWindowsPath
import vault

def inspect(client,paths,stop,fallback=False):
    groups=defaultdict(set)
    for p in paths:groups[ntpath.dirname(ntpath.dirname(norm(p)))].add(norm(p))
    found=set()
    wrong=set()
    def collect(items,expected):
        for item in items:
            if stop():raise InterruptedError()
            path=norm(item.get('Path') or '')
            if path not in expected:continue
            found.add(path)
            n=item.get('IndexNumber')
            if named(PureWindowsPath(path))!=(item.get('ParentIndexNumber'),n,item.get('IndexNumberEnd') or n):
                wrong.add(path)
    for show in client.items('Series',lambda *_:None,stop):
        root=norm(show.get('Path') or '')
        if root in groups:
            collect(client.items('Episode',lambda *_:None,stop,parent=show['Id']),groups[root])
    missing=set().union(*groups.values())-found
    if missing and fallback:
        collect(client.items('Episode',lambda *_:None,stop,light=True),missing)
    return found,wrong

def summary(paths,found,wrong):
    expected={norm(p):str(p) for p in paths}
    absent=expected.keys()-found
    text=f'Jellyfin · найдено файлов {len(found)} из {len(expected)}'
    if not absent and not wrong:text+=' · все номера совпали'
    if absent:text+=f' · пока не найдено {len(absent)}'
    if wrong:text+=f' · проверить номера {len(wrong)}'
    details=['Путь не найден · '+expected[p] for p in sorted(absent)]
    details+=['Проверьте номер · '+expected[p] for p in sorted(wrong)]
    return text,details

class Check(QThread):
    progress=Signal(str)
    delays=(0,10,20,30,60,60,60,60)

    @Slot(str)
    def update_status(self,text):
        self.parent().statusBar().showMessage(text)
        self.control.setToolTip(text)

    @Slot()
    def complete(self):
        w=self.parent()
        text,details=self.report
        msg=self.title+' · '+text
        w.log('\n'.join([msg]+details))
        w.statusBar().showMessage(msg,20000)
        w.statusBar().removeWidget(self.control)
        self.control.deleteLater()
        w.arrivals.discard(self)
        self.deleteLater()
        if w.close_pending and not w.arrivals:QTimer.singleShot(0,w.close)

    def run(self):
        self.report=('Сверка остановлена. Созданные ссылки сохранены.',[])
        try:
            for attempt,delay in enumerate(self.delays,1):
                for _ in range(delay*10):
                    if self.isInterruptionRequested():return
                    self.msleep(100)
                if self.isInterruptionRequested():return
                self.progress.emit(f'Сверка с Jellyfin · попытка {attempt} из {len(self.delays)}')
                try:found,wrong=inspect(self.client,self.paths,self.isInterruptionRequested,attempt==len(self.delays))
                except ValueError as exc:
                    if attempt<len(self.delays) and ('изменился' in str(exc) or 'Неполный ответ' in str(exc)):continue
                    raise
                if self.isInterruptionRequested():return
                self.report=summary(self.paths,found,wrong)
                if len(found)==len(self.paths) and not wrong:return
                if attempt==len(self.delays):return
                self.progress.emit(self.report[0]+' · ждём индексацию')
        except InterruptedError:pass
        except Exception as exc:
            self.report=('Сверка не завершена. '+(str(exc) if type(exc)==ValueError else 'Проверьте подключение к Jellyfin.'),[])
        finally:
            self.client=None
            if self.isInterruptionRequested():self.report=('Сверка остановлена. Ссылки сохранены.',[])

def verify(w,paths,manual=False):
    paths=list({norm(p):str(p) for p in paths}.values())
    if not paths:return 'Нет ссылок для сверки.',[]
    port=w.ui.value('serverPort',8096,type=int)
    try:
        client=Client(vault.read(port),port)
    except (OSError,ValueError):
        return 'Сверка недоступна. Сохраните ключ в окне «Сверить с Jellyfin».',[]
    job=Check(w)
    job.paths=paths
    job.client=client
    if manual:job.delays=(0,)
    job.title=PureWindowsPath(paths[0]).parent.parent.name
    if len({PureWindowsPath(p).parent.parent for p in paths})>1:
        job.title=f'Пакет из {len(paths)} файлов'
    job.control=QPushButton('Стоп · '+job.title[:24])
    job.control.clicked.connect(job.requestInterruption)
    w.statusBar().addPermanentWidget(job.control)
    w.arrivals.add(job)
    job.progress.connect(job.update_status)
    job.finished.connect(job.complete)
    job.start()
    return 'Фоновая сверка запущена. Результат появится в разделе «Журнал».',[]
