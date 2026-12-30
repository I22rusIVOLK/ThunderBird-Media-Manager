from PySide6.QtWidgets import QDialog,QVBoxLayout,QCheckBox,QComboBox,QLineEdit,QMessageBox
from collection_ui import table,put
from movies_ui import task
from onboarding import Server
import health,release_ui,releases,watch,vault

def dialog(w, simple=False):
    from app import label,row,button
    d=QDialog(w)
    d.setWindowTitle('Состояние медиатеки')
    d.resize(900,600)
    layout=QVBoxLayout(d)
    port=release_ui.port(w)
    key='audit/'+str(port)
    report=watch.read(w.history.path,key,{})
    summary=label('','blue',True)
    category=QComboBox()
    search=QLineEdit()
    search.setPlaceholderText('Название или часть пути')
    grid=table(['Название','Что проверить','Подробности'])
    grid.setColumnWidth(0,230)
    grid.setColumnWidth(1,190)
    detail=label('','muted',True)
    extra=QCheckBox('Уточнить по TMDB, включая целые сезоны')
    extra.setVisible(not simple)
    def render():
        grid.setRowCount(0)
        query=search.text().casefold().strip()
        for name,kind,desc,action in report.get('rows',[]):
            if simple and not action:continue
            if category.currentIndex()>0 and category.currentText()!=kind:continue
            if query not in ' '.join((name,kind,desc)).casefold():continue
            put(grid,name,kind,desc)
        if not report:
            summary.setText('Нажмите «Проверить», чтобы получить данные Jellyfin.')
        else:
            c=report['counts']
            summary.setText(f"{report['stamp']}   ·   Фильмов {c['Movie']}   ·   Сериалов {c['Series']}   ·   Серий {c['Episode']}   ·   Замечаний по фильтру {grid.rowCount()}")
            detail.setText('Только вопросы по составу и распознаванию.' if simple else
                ('Jellyfin + TMDB' if report['tmdb'] else 'Jellyfin')+f"   ·   Не определён язык звука у {report['skipped']} видео. Наведи курсор на строку для подробностей.")
    def fill():
        category.blockSignals(True)
        category.clear()
        category.addItems(['Все категории']+sorted({k for _,k,_,action in report.get('rows',[]) if action or not simple}))
        category.blockSignals(False)
        search.clear()
        render()
    def check():
        try:
            token=getattr(w,'wizard_keys',{}).get(port) or vault.read(port)
            api=Server(token,port)
        except (ValueError,OSError):
            QMessageBox.information(d,'Jellyfin','Подключите сервер в «Мастере Jellyfin» и сохраните ключ.')
            return
        extended=extra.isChecked()
        def work(job):
            get=releases.tmdb(vault.read(port,'TMDB'),job.isInterruptionRequested) if extended else None
            return health.audit(api,health.journal(w.config.parent/'links.sqlite3'),job,get)
        result=task(d,'Проверка медиатеки',work)
        if result:
            watch.write(w.history.path,key,result)
            report.clear()
            report.update(result)
            fill()
    layout.addWidget(label('Состояние медиатеки','title'))
    layout.addWidget(label('Сравниваем каталог Jellyfin и журнал ссылок без обхода папок. Замечания требуют проверки. Файлы не изменяются.','muted',True))
    layout.addWidget(row(extra,None,button('Проверить',check,'primary')))
    layout.addWidget(summary)
    layout.addWidget(row(search,category))
    layout.addWidget(grid,1)
    layout.addWidget(detail)
    layout.addWidget(row(None,button('Закрыть',d.accept)))
    category.currentIndexChanged.connect(render)
    search.textChanged.connect(render)
    fill()
    d.exec()
    d.deleteLater()
