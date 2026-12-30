from PySide6.QtWidgets import QDialog,QVBoxLayout,QListWidget,QListWidgetItem,QCheckBox,QMessageBox
from PySide6.QtCore import Qt
from app import button,row,label
from movies_ui import task
import link_ui,watch,exclusions
from copy import deepcopy

def manage(w):
    db=link_ui.journal(w)
    data=deepcopy(w.data)
    dlg=QDialog(w)
    dlg.setWindowTitle('Мультсериалы · исключения Jellyfin')
    dlg.resize(875,580)
    layout=QVBoxLayout(dlg)
    layout.addWidget(label('Скрыть мультсериалы в разделе «Сериалы»','title'))
    layout.addWidget(label('Проверяются только папки импортированных мультсериалов. В старой папке появится пустой .ignore. После изменений просканируйте «Сериалы» в Jellyfin.','muted',True))
    info=label('Предпросмотр не создаёт файлов.','blue',True)
    layout.addWidget(info)
    listing=QListWidget()
    layout.addWidget(listing)
    rows=[]
    def select(mode):
        for i,r in enumerate(rows):
            if r[2]!='skip':listing.item(i).setCheckState(Qt.Checked if r[2]==mode else Qt.Unchecked)
    def selected(mode):
        return [r for i,r in enumerate(rows) if r[2]==mode and listing.item(i).checkState()==Qt.Checked]
    def refresh():
        for b,mode,title in [(hide,'hide','Скрыть'),(undo,'undo','Снять исключение')]:
            n=len(selected(mode))
            b.setText(f'{title} ({n})')
            b.setEnabled(bool(n))
    def display(items):
        listing.blockSignals(True)
        listing.clear()
        rows[:]=items
        for folder,_,mode,reason in rows:
            item=QListWidgetItem(f'{folder.name}   ·   {reason}')
            item.setToolTip(str(folder/'.ignore')+'\n'+reason)
            if mode!='skip':item.setCheckState(Qt.Unchecked)
            listing.addItem(item)
        listing.blockSignals(False)
        counts=[sum(r[2]==m for r in rows) for m in ('hide','undo','skip')]
        info.setText(f'Можно скрыть · {counts[0]}     Скрыто · {counts[1]}     Пропуск · {counts[2]}' if rows else 'В журнале нет подходящих импортов.')
        refresh()
    def scan():
        items=task(dlg,'Сверка жёстких ссылок мультсериалов…',
                   lambda job:exclusions.inspect(db,data,stop=job.isInterruptionRequested))
        if items is not None:display(items)
    def apply(mode):
        batch=selected(mode)
        msg='Создать пустые .ignore в старых папках сериалов?' if mode=='hide' else 'Удалить только созданные программой .ignore?'
        if QMessageBox.question(dlg,'Подтверждение',msg+f'\nПапок · {len(batch)}',QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
        result=task(dlg,'Обновление файлов .ignore…',lambda job:exclusions.change(db,batch,mode),False)
        if result is None:return
        changed={p for p,ok,_ in result if ok}
        detail='\n'.join(f'{p} · {note}' for p,ok,note in result if not ok)
        message=f'{"Скрыто" if mode=="hide" else "Снято исключений"} · {len(changed)} из {len(batch)}'
        w.log(message+' '+detail)
        QMessageBox.information(dlg,'Мультсериалы',message+'\n'+detail+'\nПросканируйте «Сериалы» в Jellyfin.')
        display([(p,e,'undo','Скрыт ThunderBird') if p in changed and mode=='hide' else
                 (p,e,'skip','Исключение снято · обновите проверку') if p in changed else
                 (p,e,m,n) for p,e,m,n in rows])
    hide=button('Скрыть',lambda:apply('hide'),'primary')
    undo=button('Снять исключение',lambda:apply('undo'))
    listing.itemChanged.connect(refresh)
    layout.addWidget(row(button('Проверить ссылки',scan),button('Выбрать готовые',lambda:select('hide')),
                         button('Выбрать скрытые',lambda:select('undo')),None))
    layout.addWidget(row(button('Закрыть',dlg.reject),None,undo,hide))
    refresh()
    dlg.exec()
    dlg.deleteLater()
