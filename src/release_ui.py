from PySide6.QtCore import QTimer,Qt,QThread,Signal
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QMessageBox,QLineEdit,QCheckBox,QPushButton,QPlainTextEdit)
from PySide6.QtGui import QIcon,QPixmap,QPainter,QPen,QColor,QPainterPath
from collection_ui import table,put
from movies_ui import task
from onboarding import Server
import releases as r,vault,watch

def port(w):return w.ui.value('serverPort',8096,type=int)
def server(w):return str(w.ui.value('noticeServer'+str(port(w)),'')) or ''
def rows(w):return r.notices(w.history.path,server(w))
def count(w):return sum(x[-1] for x in rows(w))

def icon():
    pic=QPixmap(48,48)
    pic.fill(Qt.transparent)
    paint=QPainter(pic)
    paint.setRenderHint(QPainter.Antialiasing)
    paint.setPen(QPen(QColor('#78dbff'),3,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin))
    path=QPainterPath()
    path.moveTo(6,35)
    path.cubicTo(16,25,5,9,24,7)
    path.cubicTo(43,9,32,25,42,35)
    path.closeSubpath()
    paint.drawPath(path)
    paint.drawLine(24,4,24,7)
    paint.drawArc(19,34,10,9,185*16,170*16)
    paint.end()
    return QIcon(pic)

def update(w):
    n=count(w)
    for b in w.centralWidget().findChildren(QPushButton,'noticeBell'):
        b.setText(str(n) if n else '')
        b.setToolTip(f'Полностью вышедшие сезоны · новых {n}')
    for b in w.centralWidget().findChildren(QPushButton):
        if b.property('noticeNav'):b.setText('Уведомления'+(f' · {n}' if n else ''))
    for b in w.centralWidget().findChildren(QPushButton,'noticeRefresh'):b.click()

def bell(w):
    from app import button
    n=count(w)
    b=button(str(n) if n else '',lambda:dialog(w),'noticeBell')
    b.setIcon(icon())
    b.setAccessibleName('Уведомления о сезонах')
    b.setToolTip(f'Полностью вышедшие сезоны · новых {n}')
    return b

def credentials(w):
    p=port(w)
    key=getattr(w,'wizard_keys',{}).get(p) or vault.read(p)
    token=vault.read(p,'TMDB')
    if not key or not token:raise ValueError('Подключите Jellyfin и TMDB в уведомлениях.')
    return Server(key,p),token

def configure(w):
    from app import label,row,button
    d=QDialog(w)
    d.setWindowTitle('Уведомления и коллекции')
    d.setMinimumWidth(560)
    lay=QVBoxLayout(d)
    p=port(w)
    lay.addWidget(label(f'Jellyfin на этом ПК · порт {p}','title'))
    lay.addWidget(label('Введите ключи один раз. Они хранятся в диспетчере учётных данных Windows. Пустое поле оставляет сохранённый ключ.','muted',True))
    fields=[]
    for name in ['API-ключ Jellyfin','TMDB API Read Access Token']:
        e=QLineEdit()
        e.setEchoMode(QLineEdit.Password)
        e.setPlaceholderText(name)
        fields.append(e)
        lay.addWidget(e)
    lay.addWidget(label('Для проверки ThunderBird передаёт в TMDB идентификаторы сериалов, а при подборе коллекций — фильмов. Пути к файлам остаются на компьютере.','muted',True))
    auto=QCheckBox('Проверять сезоны при запуске и затем раз в сутки')
    auto.setChecked(w.ui.value('seasonAuto',True,type=bool))
    lay.addWidget(auto)
    lay.addWidget(row(button('Отключить автопроверку',lambda:d.done(2)),None,button('Отмена',d.reject),button('Сохранить',d.accept,'primary')))
    answer=d.exec()
    if answer==2:
        w.ui.setValue('seasonAuto',False)
        return
    if not answer:return
    key,token=[e.text().strip() for e in fields]
    def check(job):
        api=Server(key or vault.read(p),p)
        sid=r.onboarding.identity(api)
        if not r.tmdb(token or vault.read(p,'TMDB'),job.isInterruptionRequested)('configuration'):
            raise ValueError('Не удалось проверить ключ TMDB')
        if key:vault.save(p,key)
        if token:vault.save(p,token,'TMDB')
        return sid
    sid=task(w,'Проверка ключей…',check)
    if not sid:return
    getattr(w,'wizard_keys',{}).pop(p,None)
    w.ui.setValue('noticeServer'+str(p),sid)
    w.ui.setValue('seasonAuto',auto.isChecked())
    return True

class Poll(QThread):
    progress=Signal(str)
    def run(self):
        try:
            get=r.tmdb(self.token,self.isInterruptionRequested)
            self.result=r.poll(self.api,get,self.db,self,self.today,self.force)
            if not self.force and not self.isInterruptionRequested():
                key='setCheck/'+self.result[0]
                if watch.read(self.db,key,'')!=self.today.isoformat():
                    self.changes=r.maintain(self.api,get,self.db,self)
                    watch.write(self.db,key,self.today.isoformat())
        except (ValueError,OSError) as exc:self.error=str(exc)
        except Exception:self.error='Сверка не завершена. Проверьте подключения.'
        finally:self.token=''

def start(w,force=False):
    if w.exiting or getattr(w,'season_job',None):return
    if not force and not w.ui.value('seasonAuto',False,type=bool):return
    try:api,token=credentials(w)
    except (ValueError,OSError):
        if force and configure(w):start(w,True)
        elif not force:w.log('Уведомления · проверьте ключи Jellyfin и TMDB')
        return
    job=w.season_job=Poll(w)
    job.api,job.token,job.db,job.force,job.today=api,token,w.history.path,force,r.date.today()
    job.error=''
    w.season_status='Сверяем сезоны…'
    def done():
        w.season_job=None
        job.deleteLater()
        if w.exiting:return
        if job.error:w.season_status=job.error
        else:
            sid,n=job.result
            w.ui.setValue('noticeServer'+str(api.port),sid)
            w.season_status=f'Сериалов в списке · {n}    Проверено · {job.today.strftime("%d.%m.%Y")}'
        for line in getattr(job,'changes',[]):w.log('Коллекции · '+line)
        w.log('Сезоны · '+w.season_status)
        update(w)
        if getattr(w,'season_dialog',None):w.season_dialog()
    job.finished.connect(done)
    job.start()
    update(w)
    if getattr(w,'season_dialog',None):w.season_dialog()

def init(w):
    w.season_timer=QTimer(w)
    w.season_timer.timeout.connect(lambda:start(w))
    w.season_timer.start(86400000)
    QTimer.singleShot(1300,w,lambda:start(w))

def dialog(w):
    from app import box
    d=QDialog(w)
    d.setWindowTitle('Уведомления')
    d.resize(790,480)
    body=box()
    QVBoxLayout(d).addWidget(body)
    w.season_dialog=page(w,body,True)
    try:d.exec()
    finally:w.season_dialog=None
    d.deleteLater()

def page(w,body,mini=False):
    from app import label,row,button,add
    status=label('','blue',True)
    grid=table(['Сериал','Сезон','Серий','Финал','Статус'])
    for i,n in enumerate([260,80,85,110]):grid.setColumnWidth(i,n)
    grid.setMinimumHeight(190)
    msg=label('','muted',True)
    def mark():
        key='seenSeason/'+server(w)
        watch.write(w.history.path,key,sorted(set(watch.read(w.history.path,key,[]))|{x[4] for x in rows(w)}))
        refresh()
        update(w)
    def settings():
        if configure(w):start(w,True)
        refresh()
    check=button('Проверить сейчас',lambda:start(w,True),'primary')
    read=button('Прочитано всё',mark)
    def refresh():
        data=rows(w)
        grid.setRowCount(0)
        for day,name,n,total,_,unread in data:
            put(grid,name,str(n),str(total),r.date.fromisoformat(day).strftime('%d.%m.%Y'),'Новое' if unread else 'Прочитано')
        auto=w.ui.value('seasonAuto',False,type=bool)
        status.setText(('При запуске и раз в сутки' if auto else 'Автопроверка выключена')+'   ·   '+getattr(w,'season_status','Подключите Jellyfin и TMDB'))
        msg.setText('Новых полных сезонов пока нет.' if not data else 'После добавления всех серий уведомление исчезнет при следующей сверке.')
        read.setEnabled(any(x[-1] for x in data))
        check.setEnabled(not getattr(w,'season_job',None))
    if not mini:
        sync=button('',refresh,'noticeRefresh')
        sync.hide()
        add(body,sync)
    add(body,label('Полностью вышедшие сезоны','title'),label('Первая проверка запоминает сериалы. Уведомляем после финала, когда все серии вышли. Даты относятся к премьере, доступность перевода не проверяется.','muted',True),status,grid,msg,
        row(button('Настроить',settings),None,read,check))
    refresh()
    return refresh

def collections(w,body):
    from app import label,row,button,add
    from PySide6.QtWidgets import QTableWidget
    listing=table(['Коллекция','Есть','Не хватает','Для Jellyfin'])
    for i,n in enumerate([340,95,120]):listing.setColumnWidth(i,n)
    listing.setMinimumHeight(210)
    listing.setSelectionMode(QTableWidget.ExtendedSelection)
    detail=QPlainTextEdit()
    detail.setReadOnly(True)
    detail.setFixedHeight(95)
    def key():return 'sets/'+server(w)
    data=watch.read(w.history.path,key(),[])
    snapshot_id=server(w)
    auto=QCheckBox('Ежедневно дополнять выбранные коллекции при автопроверке сезонов')
    def disable():
        watch.write(w.history.path,'approved/'+server(w),[])
        auto.setChecked(False)
        QMessageBox.information(w,'Коллекции','Автоматическое дополнение отключено.')

    def selected():return [data[idx.row()] for idx in listing.selectionModel().selectedRows()]
    def eligible(group):return len(group['ids'])>=2 and all(len(v)==1 for v in group['ids'].values())
    def change():
        i=listing.currentRow()
        detail.setPlainText(('Не хватает · '+', '.join(data[i]['missing']) if data[i]['missing'] else 'Все вышедшие части есть.') if 0<=i<len(data) else '')
        send.setEnabled(any(map(eligible,selected())))
    def fill():
        listing.setRowCount(0)
        for group in data:
            put(listing,group['name'],str(len(group['ids'])),str(len(group['missing'])),'Готово' if eligible(group) else 'Один фильм или дубли')
        if data:listing.selectRow(0)
        change()
    def auth():
        try:return credentials(w)
        except (ValueError,OSError):
            if configure(w):return credentials(w)
    def scan():
        nonlocal snapshot_id
        pair=auth()
        if not pair:return
        api,token=pair
        result=task(w,'Собираем коллекции…',lambda job:r.sets(api,r.tmdb(token,job.isInterruptionRequested),w.history.path,job))
        if result:
            sid,groups=result
            snapshot_id=sid
            w.ui.setValue('noticeServer'+str(api.port),sid)
            watch.write(w.history.path,key(),groups)
            listing.clearSelection()
            data[:]=groups
            fill()
    def publish():
        groups=[g for g in selected() if eligible(g)]
        if not groups:return
        if auto.isChecked() and not w.ui.value('seasonAuto',False,type=bool):
            QMessageBox.information(w,'Коллекции','Включите автопроверку в разделе «Уведомления» или снимите галочку.')
            return
        if QMessageBox.question(w,'Коллекции',('Выбранные подборки заменят список автоматического дополнения. ' if auto.isChecked() else '')+f'Создать или дополнить коллекции в Jellyfin ({len(groups)})? Существующие фильмы останутся в подборках. Изменения на сервере не откатываются через журнал ссылок.',QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
        pair=auth()
        if not pair:return
        sid=snapshot_id
        if not sid or sid!=server(w) or getattr(w,'season_job',None):
            QMessageBox.information(w,'Коллекции','Дождитесь проверки и обновите список для текущего сервера.')
            return
        result=task(w,'Обновляем Jellyfin…',lambda job:r.publish(pair[0],sid,groups,job))
        if auto.isChecked() and result is not None:
            ok=[g for g,msg in zip(groups,result) if msg.endswith('· создана') or ' · добавлено ' in msg]
            if ok:watch.write(w.history.path,'approved/'+sid,ok)
        if result is not None:QMessageBox.information(w,'Результат','\n'.join(result[:12])+f'\nОбработано {len(result)} из {len(groups)}')
    send=button('Обновить выбранные…',publish,'primary')
    add(body,label('Подборки по данным TMDB. Первый поиск может занять несколько минут. В список недостающих входят только вышедшие фильмы.','muted',True),
        row(button('Найти коллекции',scan),button('Выбрать все',listing.selectAll),None,send),listing,detail,row(auto,None,button('Отключить для всех',disable,'link')))
    fill()
