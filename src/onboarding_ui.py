from pathlib import Path
from PySide6.QtWidgets import QDialog,QVBoxLayout,QMessageBox,QLineEdit,QSpinBox,QCheckBox,QFileDialog
from PySide6.QtCore import QTimer
from movies_ui import task
import onboarding as o,watch,vault,qbt_ui,simple as s

def confirm(d,title,message):
    return QMessageBox.question(d,title,message,QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes

def wizard(w,data):
    from app import label,row,button,brief
    db=w.history.path
    saved=watch.read(db,s.CACHE,{})
    source=saved.get('source','')
    pending=watch.read(db,o.PENDING,None)
    if w.simple_welcome and not pending:source=''
    dlg=QDialog(w)
    dlg.setWindowTitle('ThunderBird · Мастер Jellyfin')
    dlg.setMinimumWidth(680)
    layout=QVBoxLayout(dlg)
    layout.setSpacing(12)
    layout.setContentsMargins(23,20,23,20)
    add=layout.addWidget
    port=QSpinBox()
    port.setRange(1,65535)
    port.setValue(pending['port'] if pending else w.ui.value('serverPort',8096,type=int))
    key=QLineEdit()
    key.setEchoMode(QLineEdit.Password)
    key.setPlaceholderText('API-ключ Jellyfin')
    keep=QCheckBox('Запомнить новый ключ в Windows')
    status=label('Проверяем локальный сервер…','blue',True)
    def connect():
        p=port.value()
        def work(job):
            actual,name,sid=o.discover(p)
            o.require(not entered or actual==p,'Укажите найденный порт перед вводом ключа.')
            token=entered or getattr(w,'wizard_keys',{}).get(actual)
            if not token:
                try:token=vault.read(actual)
                except OSError:pass
            if not token:return actual,name,None
            api=o.Server(token,actual)
            o.require(o.identity(api)==sid,'Проверьте сервер.')
            o.libraries(api)
            return actual,name,api
        entered=key.text().strip()
        result=task(dlg,'Подключение к Jellyfin…',work)
        if not result:
            status.setText('Проверьте порт и ключ.')
            return
        actual,name,api=result
        port.setValue(actual)
        if not api:
            status.setText(name+' · Сервер найден. Вставьте API-ключ и нажмите «Подключить».')
            return
        if entered:
            if keep.isChecked():
                try:vault.save(actual,entered)
                except OSError:QMessageBox.warning(dlg,'Ключ','Ключ доступен только на время сеанса.')
            w.wizard_keys={actual:entered}
            key.clear()
        w.ui.setValue('serverPort',actual)
        status.setText(name+' · Подключено')
        return api
    def choose():
        path=QFileDialog.getExistingDirectory(dlg,'Папка с видео')
        if path:
            dlg.done(2)
            w.simple_open(path)
    def check_disk():
        if task(dlg,'Проверяем поддержку ссылок…',lambda job:o.probe(source)):
            status.setText('Жёсткие ссылки поддерживаются. Пробные файлы убраны.')
    def reshow():
        dlg.done(2)
    def start():
        api=connect()
        if not api:return
        session=task(dlg,'План распознавания…',lambda job:o.plan(source,data,o.identity(api),api.port))
        if not session:return
        base,root,entries=o.paths(session)
        n=len(session['links'])
        if not confirm(dlg,'Первичная индексация',f'Создать временные жёсткие ссылки ({n}) и медиатеки Jellyfin ({len(entries)})?\n{root}\n\nJellyfin прочитает видео и запросит метаданные. Временные разделы могут быть видны пользователям сервера. Дождитесь завершения загрузок. После индексации вернитесь в мастер.'):return
        cfg=qbt_ui.config(w)
        result=task(dlg,'Готовим временные медиатеки…',lambda job:o.stage(api,db,session,cfg,job),False,total=n)
        if result:QMessageBox.information(dlg,'Индексация','Запрос отправлен. Когда Jellyfin обработает видео, нажмите «Получить результаты» в мастере.')
        if watch.read(db,o.PENDING,None):reshow()
    def finish(abort=False):
        api=connect()
        if not api:return
        if not abort:
            result=task(dlg,'Сверяем карточки и жанры…',lambda job:o.collect(api,pending,job))
            if result is None:return
            total=sum(len(x['members']) for x in pending['links'])
            if not result:
                QMessageBox.information(dlg,'Нет данных','Пока нет карточек с жанрами. Проверьте индексацию и доступность поставщиков метаданных в Jellyfin.')
                return
            prompt=f'Жанры получены для {len(result)} из {total} видео. Применить решения к плану и убрать временные разделы и ссылки?'
            if len(result)<total:prompt+='\nМожно ответить «Нет» и повторить позже. Оставшиеся файлы потребуют проверки.'
        else:prompt='Прервать распознавание и убрать только временные разделы и ссылки этой операции?'
        if not confirm(dlg,'Завершение',prompt):return
        if not abort:
            cache='wizard/results/'+o.norm(pending['source'])
            watch.write(db,cache,{**watch.read(db,cache,{}),**result})
        if task(dlg,'Убираем временные ссылки…',lambda job:o.cleanup(api,db,pending),False):
            if not abort:w.simple_welcome=False
            QMessageBox.information(dlg,'Готово','Временные ссылки убраны. Проверьте план и нажмите «Создать ссылки».')
            dlg.accept()
    def retry():
        api=connect()
        if not api:return
        if not confirm(dlg,'Повторить индексацию','Проверить временные ссылки, подключить недостающие временные разделы и запросить их индексацию?'):return
        if task(dlg,'Индексация…',lambda job:o.retry(api,pending),False):
            status.setText('Запрос отправлен. Дождитесь индексации.')
    def publish():
        api=connect()
        if not api:return
        entries=[]
        def inspect(job):
            libs=o.libraries(api)
            lines=[]
            for e in o.final_entries(source,w.data['folders']):
                try:o.chain(e[1])
                except FileNotFoundError:continue
                entries.append(e)
                lines.append(('Подключено' if o.check(libs,*e) else 'Создать')+' · '+str(e[1]))
            o.require(entries,'Сначала создайте ссылки по плану.')
            return lines,o.identity(api)
        result=task(dlg,'Проверка медиатек…',inspect)
        if not result:return
        lines,sid=result
        scan=index.isChecked()
        if not confirm(dlg,'Подключить к Jellyfin','\n'.join(lines)+'\n\nСуществующие пути останутся без изменений.'+('\nЗапустить индексацию этих разделов?' if scan else '\nПодключить без запуска индексации?')):return
        def apply(job):
            o.require(o.identity(api)==sid,'Сервер изменился')
            return o.setup(api,entries,scan)
        created=task(dlg,'Подключаем медиатеки…',apply,False)
        if created is not None:
            status.setText(f'Подключено разделов · {len(entries)}. Новых · {len(created)}.'+(' Индексация запрошена.' if scan else ''))
            w.log(status.text())
    add(label('1   Подключение к Jellyfin','title'))
    add(row(label('127.0.0.1'),port,key,button('Подключить',connect)))
    add(row(keep,None,status))
    add(label('Ключ создаётся в Jellyfin → Панель управления → API-ключи → «+». Укажите ThunderBird.','muted',True))
    if pending:
        add(label('2   Распознавание в процессе','title'))
        add(brief(pending['source'],600))
        add(label('Дождитесь индексации в Jellyfin. При сбое подключения повторите запрос. Для отмены используйте «Убрать временные».','muted',True))
        add(row(button('Убрать временные',lambda:finish(True),'danger'),button('Повторить запрос',retry),None,button('Получить результаты',finish,'primary')))
    else:
        add(label('2   Папка с видео','title'))
        add(row(brief(source or 'Фильмы и сериалы могут лежать вместе',365),None,button('Выбрать папку',choose)))
        if source:
            add(row(button('Проверить ссылки на диске',check_disk),None,button('Распознать через Jellyfin',start,'primary')))
            add(label('Для файлов без жанра мастер предложит временную индексацию. Затем проверьте план и создайте ссылки в основном окне.','muted',True))
            add(label('3   Подключение после создания ссылок','title'))
            index=QCheckBox('Запросить индексацию подключаемых разделов')
            add(row(index,None,button('Подключить медиатеки…',publish)))
    def torrent():
        dlg.accept()
        qbt_ui.edit(w)
        if qbt_ui.config(w) and not w.ui.value('onFinish',False,type=bool):
            if confirm(w,'qBittorrent','Проверять через локальный API каждые 10 секунд и добавлять в план новые завершённые загрузки из выбранной папки?'):
                w.ui.setValue('live',True)
                w.ui.setValue('onFinish',True)
    add(row(button('qBittorrent · по желанию',torrent,'link'),None,button('К плану' if source else 'Закрыть',dlg.accept)))
    def detect():
        if dlg.isVisible():connect()
    QTimer.singleShot(30,dlg,detect)
    result=dlg.exec()
    dlg.deleteLater()
    w.draw()
    if result==2:QTimer.singleShot(0,w,lambda:w.open_wizard() if w.simple_mode else None)
