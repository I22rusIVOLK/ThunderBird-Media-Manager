"""Network-only monitoring. No source or library filesystem operations."""
from PySide6.QtCore import QThread,QTimer,Qt,QObject
from PySide6.QtWidgets import QTableWidget,QCheckBox,QProgressBar,QSystemTrayIcon,QMessageBox
import re,time,completion
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication

SEASON=re.compile(r'(?i)(?:season|сезон|(?<![a-z])s)[ ._-]*0*(\d{1,3})(?!\d)')
def order(pair):
    name=pair[1]['name'].casefold()
    m=SEASON.search(name)
    return (re.sub(r'[\W_]+','',name[:m.start()] if m else name).rstrip('0123456789'),int(m[1]) if m else 9999,name)

def peers(t):
    def number(key):
        n=t.get(key,-1)
        return str(n) if isinstance(n,int) and n>=0 else '—'
    return number('num_seeds')+' / '+number('num_leechs')

import qbt,qbt_ui,vault,desktop
from catalog import norm
from collection_ui import table,put

def relevant(t,roots):
    p=norm(t.get('content_path') or t.get('save_path') or '')
    return any(p==r or p.startswith(r.rstrip('\\')+'\\') for r in roots)

def speed(t):
    n=t.get('dlspeed',0)
    return (f'{n/1048576:.1f} МиБ/с' if n>=1048576 else f'{n/1024:.0f} КиБ/с') if n else '—'

def eta(t):
    n=t.get('eta')
    if not n or n>=8640000 or n<0:return '—'
    return f'{n//3600} ч {n%3600//60} мин' if n>=3600 else f'{n//60} мин {n%60} с'

class Poll(QThread):
    def run(self):
        self.error=''
        self.auth=False
        try:
            port,user,pw=self.cfg
            c=qbt.Client(port,user,pw or vault.read(port,'qBittorrent'))
            try:
                self.extra=[]
                self.data={t['hash']:t for t in c.get('torrents/info') if relevant(t,self.roots)
                    and isinstance(t.get('progress'),(int,float)) and 0<=t['progress']<=1}
                if getattr(self,'mixed',''):
                    import simple
                    completed={h for h,t in self.data.items() if self.prior.get(h) is False and completion.finished(t) and relevant(t,[norm(self.mixed)])}
                    if completed:self.extra=simple.completed(c,self.mixed,completed,self.history,self.isInterruptionRequested)
            finally:c.close()
        except Exception as exc:
            self.error=qbt.explain(exc)
            self.auth=isinstance(exc,qbt.LoginError)

class Monitor(QObject):
    def __init__(self,w):
        super().__init__(w)
        self.w=w
        self.job=None
        self.token=''
        self.daily_job=None
        self.daily_timer=QTimer(self)
        self.daily_timer.timeout.connect(lambda:daily(w))
        self.data={}
        self.recent=set()
        self.previous={}
        self.pending={}
        self.stamp=''
        self.noted=set()
        self.error=''
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(10000)
        QTimer.singleShot(800,self.tick)
    def tick(self):
        w=self.w
        if w.exiting or w.worker or self.job or not w.ui.value('live',True,type=bool):return
        cfg=qbt_ui.config(w)
        if not cfg:return
        roots=[norm(f['src']) for f in w.enabled() if f['kind'] in ('Сериалы','Мультсериалы','Фильмы')]
        mixed=getattr(w,'simple_source','') if getattr(w,'simple_mode',False) and w.ui.value('onFinish',False,type=bool) else ''
        if mixed:roots.append(norm(mixed))
        if not roots:return
        j=self.job=Poll(self)
        j.cfg,j.roots=cfg,roots
        j.mixed,j.prior,j.history=mixed,dict(self.previous),w.history
        j.finished.connect(self.done)
        j.start()
    def dispatch(self):
        w=self.w
        now=time.monotonic()
        self.pending={h:v for h,v in self.pending.items() if now-v[0]<90 and v[1]==qbt_ui.config(w)}
        if not self.pending:return
        if not w.ui.value('onFinish',False,type=bool) or not w.ui.value('live',True,type=bool):
            self.pending.clear()
            return
        if w.exiting:return
        if w.worker or QApplication.activeModalWidget() or QApplication.activePopupWidget() or (w.isActiveWindow() and w.page in (3,4)):
            QTimer.singleShot(2000,self.dispatch)
            return
        hashes=set(self.pending)
        self.pending.clear()
        if getattr(w,'simple_mode',False) and getattr(w,'simple_source',''):
            pro=[norm(f['src']) for f in w.enabled()]
            hashes={h for h in hashes if relevant(self.data.get(h,{}),pro)}
            if not hashes:return
        w.before_check=w.next_page=w.page
        w.start(finished_hashes=hashes)

    def stop(self):
        self.timer.stop()
        self.daily_timer.stop()
        self.token=''
        if self.daily_job:
            self.daily_job.requestInterruption()
            self.daily_job.wait()
        if self.job:
            self.job.requestInterruption()
            self.job.wait()
    def done(self):
        j,self.job=self.job,None
        j.deleteLater()
        w=self.w
        if w.exiting or j.cfg!=qbt_ui.config(w) or not w.ui.value('live',True,type=bool):return
        self.error=j.error
        if j.auth:w.qb_auth=True
        if not j.error:
            if isinstance(j,Poll) and getattr(j,'extra',None):
                import simple
                count=simple.append_finished(w.history.path,j.mixed,j.extra)
                if count:
                    w.log(f'Простой режим · новых файлов {count}')
                    if w.simple_mode and not w.worker and not QApplication.activeModalWidget():w.draw()
            self.data=j.data
            self.stamp=time.strftime('%H:%M:%S')
            fresh={h for h,t in j.data.items() if t['progress']<1 and h not in self.noted}
            if fresh:
                import watch
                rules=watch.read(w.history.path,'rules',{})
                for h in fresh:
                    content=norm(j.data[h].get('content_path',''))
                    for r in rules.values():
                        if r['mode']==0 and r['status']=='Архив' and any(content==norm(p) or content.startswith(norm(p)+'\\') for p in r['folders']):
                            from inbox_ui import announce
                            announce(w,'Загрузка в архиве · '+j.data[h]['name']+' · В карточке можно включить наблюдение.')
                            break
                self.noted.update(fresh)
            states={}
            for h,t in j.data.items():
                if t['progress']<1:self.recent.add(h)
                if h in self.recent or h not in self.previous:
                    ok=t['progress']==1 and t.get('amount_left')==0 and t.get('state') in qbt.DONE
                    if (ok or t['progress']<1) and self.previous.get(h)!=ok:
                        if ok and self.previous.get(h) is False and w.ui.value('onFinish',False,type=bool):
                            self.pending[h]=(time.monotonic(),j.cfg)
                        states[h]=(t['name'],ok)
                        self.previous[h]=ok
            if self.pending:QTimer.singleShot(0,self.dispatch)
            try:changes=w.history.completed(states)
            except Exception:changes=[]
            if changes:
                from inbox_ui import announce
                announce(w,'Загрузка завершена · '+', '.join(changes))
        if w.page==7 and not w.worker and hasattr(w,'refresh_live') and w.centralWidget().findChild(QTableWidget,'liveBoard'):w.refresh_live()

def board(w,body):
    from app import label,add
    if not qbt_ui.config(w) or not w.ui.value('live',True,type=bool):
        w.refresh_live=lambda:None
        return
    title=label('','blue',True)
    grid=table(['Раздача','Сезон','Загрузка','Скорость','Осталось','Сиды / пиры','Состояние'])
    grid.setObjectName("liveBoard")
    for i,width in enumerate((217,64,134,94,105,109)):grid.setColumnWidth(i,width)
    grid.verticalHeader().setDefaultSectionSize(32)
    def changed(*args):
        if grid.currentRow()>=0 and grid.item(grid.currentRow(),0):
            w.live_id=grid.item(grid.currentRow(),0).data(Qt.UserRole)
    grid.currentCellChanged.connect(changed)
    def refresh():
        mon=w.monitor
        title.setText('Активные загрузки     ·     '+(('qBittorrent · '+mon.error+' · данные устарели') if mon.error else
            'qBittorrent · каждые 10 с   ·   '+(mon.stamp or 'ожидание ответа')+'   ·   данные API'))
        selected=getattr(w,'live_id',None)
        scroll=grid.verticalScrollBar().value()
        grid.blockSignals(True)
        grid.setRowCount(0)
        for h,t in sorted(mon.data.items(),key=order):
            if t['progress']==1 and h not in mon.recent:continue
            season=SEASON.search(t['name'])
            i=grid.rowCount()
            ready=completion.finished(t)
            state=t.get('state')
            put(grid,t['name'],season[1] if season else '—','',speed(t),eta(t),peers(t),'Готово' if ready else qbt.LABELS.get(state,'—'))
            color='#7de3ae' if ready else '#ff9393' if state in ('error','missingFiles') else '#70d4ff' if state in ('downloading','forcedDL') else '#ffcc80'
            grid.item(i,6).setForeground(QColor(color))
            grid.item(i,5).setToolTip('Подключено сидов и скачивающих пиров')
            grid.item(i,0).setData(Qt.UserRole,h)
            bar=QProgressBar()
            bar.setRange(0,1000)
            bar.setValue(int(t['progress']*1000))
            bar.setFormat(qbt.pct(t['progress']))
            bar.setAlignment(Qt.AlignCenter)
            bar.setStyleSheet('QProgressBar{color:white;background:#101b2a;border:3px solid #182536;border-radius:5px} QProgressBar::chunk{background:#166a8c;border-radius:3px}')
            grid.setCellWidget(i,2,bar)
            if selected==h:grid.setCurrentCell(i,0)
        grid.setFixedHeight(42+min(5,grid.rowCount())*32)
        grid.setVisible(grid.rowCount()>0)
        grid.verticalScrollBar().setValue(scroll)
        grid.blockSignals(False)
    w.refresh_live=refresh
    add(body,title,grid)
    refresh()

def settings(w):
    from app import row,stack,button,label
    def box(text,key,default=False):
        b=QCheckBox(text)
        b.setChecked(w.ui.value(key,default,type=bool))
        b.toggled.connect(lambda on:w.ui.setValue(key,on))
        return b
    def test():
        t=desktop.tray(w)
        if not t or not QSystemTrayIcon.supportsMessages():
            QMessageBox.information(w,'ThunderBird','Уведомления в трее недоступны.')
        else:t.showMessage('ThunderBird','Проверка уведомлений Windows',QSystemTrayIcon.Information,5000)
    live=box('qBittorrent каждые 10 с','live',True)
    finish=box('Проверять только файлы раздачи при достижении 100%','onFinish')
    finish.setToolTip('Нужна первая полная проверка. Архив и ручной режим сериалов пропускаются. Ссылки не создаются.')
    finish.setEnabled(live.isChecked())
    live.toggled.connect(finish.setEnabled)
    disk=box('Проверять наблюдаемые сериалы по таймеру','diskWatch')
    discover=box('Искать новые папки каждые 15 мин','discover')
    discover.setEnabled(disk.isChecked())
    disk.toggled.connect(discover.setEnabled)
    def disk_switch(on):
        auto=w.centralWidget().findChild(QCheckBox,'autoImport')
        if auto:
            auto.setEnabled(on and bool(w.minutes))
            if not on:
                import inbox_ui
                auto.setChecked(False)
                inbox_ui.disarm(w)
    disk.toggled.connect(disk_switch)
    def update(*_):
        from library_ui import mode
        w.mode_label.setText(mode(w))
    disk.toggled.connect(update)
    live.toggled.connect(update)
    finish.toggled.connect(update)
    daily_btn=button('Остановить TMDB' if w.monitor.token else 'TMDB · раз в сутки',lambda:daily_switch(w,daily_btn))
    return stack(row(live,button('Проверить уведомления',test),daily_btn,None),finish,row(disk,discover,None),
        label('Для сна HDD оставьте проверку по таймеру выключенной. Поиск новых папок читает корневые каталоги.','muted',True))

class Daily(QThread):
    def run(self):
        from collection_data import fetch_tmdb
        self.results={}
        self.failed=0
        try:
            for series in self.ids:
                if self.isInterruptionRequested():break
                try:self.results[series]=fetch_tmdb(series,self.token,lambda _:None,self.isInterruptionRequested)
                except InterruptedError:break
                except Exception:
                    self.failed+=1
                    if self.failed>=3:break
                self.msleep(250)
        finally:self.token=''

def daily(w):
    import watch
    if w.exiting or w.monitor.daily_job or not w.monitor.token or not w.snapshot or not w.result:return
    rules=watch.read(w.history.path,'rules',{})
    ids={r['tmdb'] for r in rules.values() if r.get('tmdb') and r['mode']!=2 and
         (r['mode']==1 or r['status']!='Архив')}
    if not ids:return
    j=w.monitor.daily_job=Daily(w.monitor)
    j.ids=sorted(ids)
    j.token=w.monitor.token
    def done():
        w.monitor.daily_job=None
        j.deleteLater()
        if w.exiting or j.isInterruptionRequested():return
        w.expected.update(j.results)
        import offline
        offline.save_expected(w)
        if w.result and w.snapshot and not w.worker:watch.register(w)
        w.log(f'TMDB · проверено {len(j.results)} из {len(j.ids)} · ошибок {j.failed}')
    j.finished.connect(done)
    j.start()

def daily_switch(w,b):
    from PySide6.QtWidgets import QInputDialog,QLineEdit
    m=w.monitor
    if m.token:
        m.token=''
        m.daily_timer.stop()
        if m.daily_job:m.daily_job.requestInterruption()
        b.setText('TMDB · раз в сутки')
        return
    if not w.snapshot or not w.result:
        QMessageBox.information(w,'TMDB','Сначала проверьте папки и нажмите «Сверить с Jellyfin» в разделе «Сериалы».')
        return
    token,ok=QInputDialog.getText(w,'Ежедневная сверка','Введите TMDB API Read Access Token. Проверка начнётся сейчас и повторится через сутки. Токен хранится до выхода.',QLineEdit.Password)
    if not ok or not token.strip():return
    m.token=token.strip()
    m.daily_timer.start(86400000)
    b.setText('Остановить TMDB')
    daily(w)
