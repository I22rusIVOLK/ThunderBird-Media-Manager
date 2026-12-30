from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QTreeWidget,QTreeWidgetItem,QDialog,QDialogButtonBox,
    QVBoxLayout,QLabel,QLineEdit,QComboBox,QCheckBox,QMessageBox,QSpinBox,QHBoxLayout,QPlainTextEdit)
from review import (READY, LINKED, REVIEW, CONFLICT, ERROR, OMIT, DUP,parse,code)
from pathlib import Path, PureWindowsPath
import re

NEW='Новые с прошлой проверки'
HELD='Особые случаи'
SEQ='Сквозная нумерация'
ALERT='Длина и номера'
FILTERS=['Без добавленных','Все серии',NEW,READY,REVIEW,CONFLICT,DUP,LINKED,ERROR,OMIT,HELD,SEQ,ALERT]
COLORS={READY:'#57dfad',LINKED:'#62c8ff',REVIEW:'#ffca77',CONFLICT:'#ff9191',ERROR:'#ff8080',OMIT:'#9caac0',DUP:'#d3a9ff'}


def natural(s):
    return re.sub(r'\d+',lambda m:m[0].zfill(12),str(s).casefold())


class Line(QTreeWidgetItem):
    def __init__(self,parent,values,entries,group=False):
        super().__init__(parent,values)
        self.entries=entries
        self.group=group
        self.keys=[natural(x) for x in values]

    def __lt__(self,other):
        c=self.treeWidget().sortColumn()
        return (self.keys[c],self.keys[1],self.keys[3]) < (other.keys[c],other.keys[1],other.keys[3])


class Tree(QTreeWidget):
    def __init__(self,review,settings):
        super().__init__()
        self.scope=None
        self.review=review
        self.settings=settings
        self.setColumnCount(4)
        self.setHeaderLabels(['Статус','Сериал / папка','Серия','Исходный файл'])
        self.setUniformRowHeights(True)
        self.setMinimumHeight(232)
        self.setSelectionMode(self.ExtendedSelection if hasattr(self,'ExtendedSelection') else QTreeWidget.SelectionMode.ExtendedSelection)
        self.setSelectionBehavior(QTreeWidget.SelectionBehavior.SelectRows)
        self.setAlternatingRowColors(True)
        self.setIndentation(18)
        self.setStyleSheet('QTreeWidget {background:#151c29;alternate-background-color:#192232;selection-background-color:#204463;border:1px solid #293346} QTreeWidget::item{height:32px} QHeaderView::section{background:#233044;color:#c7d6ef;border:0;padding:7px}')
        self.header().setStretchLastSection(False)
        for i,n in enumerate([163,236,108,320]):self.setColumnWidth(i,n)
        self.setSortingEnabled(True)
        self.sortByColumn(1,Qt.AscendingOrder)
        if settings.contains('columns'):self.header().restoreState(settings.value('columns'))
        self.header().sectionResized.connect(self.remember)
        self.header().sortIndicatorChanged.connect(self.remember)

    def remember(self,*args):
        self.settings.setValue('columns',self.header().saveState())

    def apply(self,status,query,grouped):
        q=query.strip().casefold()
        expanded={self.topLevelItem(i).entries[0].group for i in range(self.topLevelItemCount()) if self.topLevelItem(i).isExpanded()}
        self.setUpdatesEnabled(False)
        self.setSortingEnabled(False)
        self.clear()
        groups={}
        for e in self.review.items:
            if self.scope is not None and str(Path(e.src)/e.rel) not in self.scope:continue
            alert=self.review.alerts.get(str(Path(e.src)/e.rel),'')
            if not ((status==ALERT and alert) or status==FILTERS[1] or (status==FILTERS[0] and e.state not in (LINKED,OMIT)) or
                    (status==NEW and e.new and e.state not in (LINKED,OMIT)) or
                    (status==HELD and e.hold and not e.number and e.state==REVIEW) or
                    (status==SEQ and e.hint and e.hint.endswith("→ "+e.number) and e.state!=OMIT) or e.state==status):continue
            if q and q not in f'{e.title} {e.number} {e.src} {e.rel} {e.target}'.casefold():continue
            groups.setdefault(e.group,[]).append(e)
        for (src,parts),entries in groups.items():
            parent=self
            if grouped and (entries[0].single or len(entries[0].rel.parts)>1):
                states={e.state for e in entries}
                summary=next(iter(states)) if len(states)==1 else 'Разные'
                parent=Line(self,[summary,Path(src).name if entries[0].single else parts[-1],str(len(entries))+' шт.',src],entries,True)
                parent.setToolTip(1,str(Path(src,*parts)))
                parent.setForeground(1,QColor('#75d6ff'))
                parent.setExpanded(bool(q or (src,parts) in expanded))
            for e in entries:
                item=Line(parent,[('⚠ ' if alert else '')+e.state,e.title or '—',e.number or '—',e.rel.name],[e])
                item.setForeground(0,QColor(COLORS[e.state]))
                tip=(alert+'\n' if alert else '')+e.note+'\n'+str(Path(e.src)/e.rel)+'\n'+e.target
                for c in range(4):item.setToolTip(c,tip)
        self.setSortingEnabled(True)
        self.setUpdatesEnabled(True)
        return sum(map(len,groups.values()))

    def selected_entries(self):
        return list({id(e):e for item in self.selectedItems() for e in item.entries}.values())


def bulk(parent,review,entries):
    rows=sorted((e for e in entries if e.state not in (LINKED,ERROR,OMIT)),key=lambda e:natural(e.rel))
    if not rows or len({e.group for e in rows})!=1:
        QMessageBox.information(parent,'Выбор','Выберите доступные серии из одной папки.')
        return False
    dlg=QDialog(parent)
    dlg.setWindowTitle('Групповая правка · '+str(len(rows))+' файлов')
    dlg.resize(680,520)
    lay=QVBoxLayout(dlg)
    lay.addWidget(QLabel('Название сериала и год'))
    title=QComboBox()
    title.setEditable(True)
    title.addItems(sorted(review.names[rows[0].dst]))
    title.setCurrentText(rows[0].title)
    lay.addWidget(title)
    renumber=QCheckBox('Перенумеровать в порядке имён файлов')
    lay.addWidget(renumber)
    line=QHBoxLayout()
    season,first=QSpinBox(),QSpinBox()
    season.setRange(0,999)
    first.setRange(1,9999)
    season.setValue((parse(rows[0].number) or (1,))[0])
    for name,w in [('Сезон',season),('Первая серия',first)]:
        line.addWidget(QLabel(name))
        line.addWidget(w)
    lay.addLayout(line)
    out=QPlainTextEdit()
    out.setReadOnly(True)
    lay.addWidget(out)
    lay.addWidget(QLabel('Пропущено добавленных, исключённых и ошибочных строк — '+str(len(entries)-len(rows))))
    buttons=QDialogButtonBox(QDialogButtonBox.Save|QDialogButtonBox.Cancel)
    buttons.button(QDialogButtonBox.Save).setText('Сохранить правки')
    buttons.button(QDialogButtonBox.Cancel).setText('Отмена')
    buttons.accepted.connect(dlg.accept)
    buttons.rejected.connect(dlg.reject)
    lay.addWidget(buttons)
    def numbers():
        n=first.value()
        for e in rows:
            a,b,c=parse(e.number) or (0,1,1)
            yield code(season.value(),n,n+c-b) if renumber.isChecked() else e.number
            n+=c-b+1
    def update():
        for w in (season,first):w.setEnabled(renumber.isChecked())
        out.setPlainText('\n'.join(f'{num or "—"}   ←   {e.rel}' for e,num in zip(rows,numbers())))
    for signal in (season.valueChanged,first.valueChanged,renumber.toggled):signal.connect(update)
    update()
    while dlg.exec():
        name=title.currentText().strip()
        nums=list(numbers())
        if not name or re.search(r'[<>:"/\\|?*\x00-\x1f]|\.$',name) or PureWindowsPath(name).is_reserved():
            QMessageBox.warning(parent,'Название','Введите допустимое имя папки Windows.')
            continue
        if renumber.isChecked() and any(not parse(n) for n in nums):
            QMessageBox.warning(parent,'Нумерация','Слишком большой номер серии.')
            continue
        for e,num in zip(rows,nums):
            e.title=name
            e.number=num
        review.refresh()
        return True
    return False

def edit(parent,review,e):
    dlg=QDialog(parent)
    dlg.setWindowTitle('Серия · предварительный просмотр')
    dlg.setMinimumWidth(570)
    layout=QVBoxLayout(dlg)
    def text(t):
        label=QLabel()
        label.setTextFormat(Qt.PlainText)
        label.setText(t)
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(label)
        return label
    from playback import play
    from PySide6.QtWidgets import QPushButton
    original=str(Path(e.src)/e.rel)
    text(original)
    watch=QPushButton('▶ Смотреть в приложении по умолчанию')
    watch.setAutoDefault(False)
    watch.clicked.connect(lambda:play(dlg,original))
    layout.addWidget(watch)
    if original in review.alerts:text(review.alerts[original]).setStyleSheet('color:#ffca77')
    text(e.state+' · '+e.note).setStyleSheet('color:'+COLORS[e.state])
    if e.state in (CONFLICT,DUP):
        from diagnostics import peers
        info=QPlainTextEdit()
        info.setReadOnly(True)
        info.setMaximumHeight(104)
        info.setPlainText('\n'.join(reason+' · '+path for path,reason in peers(review,e)))
        layout.addWidget(info)
    if e.state in (LINKED,ERROR):
        text(e.target)
        btn=QDialogButtonBox(QDialogButtonBox.Close)
        layout.addWidget(btn)
        btn.rejected.connect(dlg.reject)
        dlg.exec()
        return False
    text('Папка сериала · выберите существующую или введите название (год)')
    name=QComboBox()
    name.setEditable(True)
    name.addItems(sorted(review.names[e.dst]))
    name.setCurrentText(e.title)
    layout.addWidget(name)
    group=QCheckBox('Применить название ко всей исходной папке «'+(Path(e.src).name if e.single else e.group[1][-1])[:36]+'»')
    group.setEnabled(e.single or len(e.rel.parts)>1)
    layout.addWidget(group)
    text('Номер серии · S01E03 или S01E03-E04')
    num=QLineEdit(e.number)
    layout.addWidget(num)
    excluded=QCheckBox('Исключить файл из обычного списка')
    excluded.setChecked(e.excluded)
    layout.addWidget(excluded)
    text('Будущий путь · файлы останутся без изменений')
    path=text('')
    def update():
        parts=parse(num.text())
        title=name.currentText().strip()
        if not e.dst or not parts or not title or excluded.isChecked():
            path.setText('—')
        else:
            path.setText(str(Path(e.dst)/title/f'Season {parts[0]:02}'/f'{title} {code(*parts)}{e.rel.suffix}'))
    name.currentTextChanged.connect(update)
    num.textChanged.connect(update)
    excluded.toggled.connect(update)
    update()
    buttons=QDialogButtonBox(QDialogButtonBox.Save|QDialogButtonBox.Cancel)
    buttons.button(QDialogButtonBox.Save).setText('Применить')
    buttons.button(QDialogButtonBox.Cancel).setText('Отмена')
    layout.addWidget(buttons)
    buttons.accepted.connect(dlg.accept)
    buttons.rejected.connect(dlg.reject)
    while dlg.exec():
        title=name.currentText().strip()
        parts=parse(num.text())
        if not excluded.isChecked():
            if not title or re.search(r'[<>:"/\\|?*\x00-\x1f]|\.$',title) or PureWindowsPath(title).is_reserved():
                QMessageBox.warning(parent,'Название','Введите допустимое имя папки Windows.')
                continue
            if num.text().strip() and not parts:
                QMessageBox.warning(parent,'Номер','Пример допустимого номера — S01E02.')
                continue
            e.title=title
            e.number=code(*parts) if parts else ''
            if group.isChecked():
                for other in review.items:
                    if other.group==e.group and other.state not in (LINKED,ERROR):
                        other.title=title
        e.excluded=excluded.isChecked()
        review.refresh()
        return True
    return False
