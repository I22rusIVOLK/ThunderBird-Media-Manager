"""One local scan and a shared confirmation for explicitly selected folders."""
from pathlib import Path
from types import SimpleNamespace
from PySide6.QtWidgets import QDialog,QFileDialog,QListWidget,QMessageBox,QVBoxLayout
from PySide6.QtCore import Qt,QTimer
import os

def unique(paths):
    result=[]
    for p in paths:
        path=Path(os.path.normpath(p))
        if not path.is_absolute() or not path.is_dir():raise ValueError('Нужна папка · '+str(p))
        if path in result:continue
        if any(other in path.parents or path in other.parents for other in result):
            raise ValueError('Выберите папки сериалов без общей родительской папки в списке.')
        result.append(path)
    return result

def dropped(mime):
    urls=mime.urls()
    return [u.toLocalFile() for u in urls] if urls and all(u.isLocalFile() for u in urls) else []

def choose_many(w,initial=()):
    from app import label,row,button
    dlg=QDialog(w)
    dlg.setWindowTitle('Добавить несколько сериалов')
    dlg.resize(690,400)
    lay=QVBoxLayout(dlg)
    lay.addWidget(label('Одна папка на сериал. После проверки выберите оформление для каждой папки.','muted',True))
    items=QListWidget()
    lay.addWidget(items)
    def paths():return [items.item(i).text() for i in range(items.count())]
    def add_paths(new):
        try:all_paths=unique(paths()+list(new))
        except ValueError as exc:
            QMessageBox.warning(dlg,'Папки',str(exc))
            return
        items.clear()
        items.addItems(list(map(str,all_paths)))
        run.setEnabled(bool(all_paths))
    def pick():
        path=QFileDialog.getExistingDirectory(dlg,'Папка одного сериала')
        if path:add_paths([path])
    def remove():
        if items.currentRow()>=0:items.takeItem(items.currentRow())
        run.setEnabled(bool(items.count()))
    run=button('Проверить папки',dlg.accept,'primary')
    run.setEnabled(False)
    lay.addWidget(row(button('+ Папка',pick),button('Убрать',remove),None,button('Отмена',dlg.reject),run))
    add_paths(initial)
    if dlg.exec():start(w,paths())
    dlg.deleteLater()

def start(w,paths):
    from library_ui import prepare
    if w.worker:return
    try:folders=unique(paths)
    except ValueError as exc:
        QMessageBox.warning(w,'Папки',str(exc))
        return
    if not folders:return
    for folder in folders:
        if not prepare(w,folder):return
    w.folder_scope=folders[0] if len(folders)==1 else folders
    if w.result and not w.result[1]:w.start(directories=folders)
    else:w.start()

def review_many(w,folders):
    from identify_ui import Wizard,editable
    import link_ui
    if w.result[1] or w.review.suggestions:
        QMessageBox.information(w,'Проверка','Устраните ошибки или подтвердите пути перед импортом.')
        return
    selected=[]
    skipped=[]
    for i,folder in enumerate(folders,1):
        rows=[e for e in w.review.items if folder in (Path(e.src)/e.rel).parents]
        if len({e.group for e in rows})!=1 or not any(editable(e) and e.dst for e in rows):
            skipped.append(str(folder))
            continue
        dlg=Wizard(w,folder,rows)
        dlg.setWindowTitle(f'Сериал {i} из {len(folders)} · отмена пропускает эту папку')
        dlg.go.setText('В общий импорт')
        action=dlg.exec()
        if action and dlg.commit():
            if action==QDialog.Accepted:selected.extend(dlg.selected_entries())
        else:skipped.append(str(folder))
        dlg.deleteLater()
    w.draw()
    if skipped:
        w.log('Пропущены · '+' | '.join(skipped))
        QMessageBox.information(w,'Пропущены папки','Папки без подходящих файлов или с отменённым выбором\n'+'\n'.join(skipped[:12]))
    if selected:link_ui.preview(w,SimpleNamespace(review=w.review,selected_entries=lambda:selected))
