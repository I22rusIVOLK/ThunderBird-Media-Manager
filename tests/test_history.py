import os
os.environ['QT_QPA_PLATFORM']='offscreen'
import tempfile
import unittest
from pathlib import Path
from history import History
from core import DEFAULT, save
from review import Review, READY, OMIT, LINKED
from app import setup, Window
from preview import Tree,NEW,natural,QCheckBox,QSpinBox
from PySide6.QtWidgets import QPushButton,QApplication,QComboBox
from PySide6.QtCore import QTimer


class HistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or setup()

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.src=self.root/'Видео'
        self.dst=self.root/'Назначение'
        self.folder=self.src/'Пример'
        self.folder.mkdir(parents=True)
        self.dst.mkdir()
        self.data=dict(DEFAULT,folders=[dict(src=str(self.src),dst=str(self.dst),kind='Сериалы',on=True)])
        self.cfg=self.root/'settings.json'
        save(self.cfg,self.data)
        self.db=self.root/'history.sqlite3'
        self.history=History(self.db)
        (self.folder/'2.mkv').touch()

    def scan(self,complete=True):
        self.r=Review()
        self.result=self.r.scan(self.data,ignored=self.history.ignored())
        self.history.record(self.r,self.data,complete)
        return self.r.items

    def test_baseline(self):
        self.assertFalse(self.scan()[0].new)
        (self.folder/'3.mkv').touch()
        for ok,expected in [(False,1),(True,1),(True,0)]:
            self.assertEqual(sum(e.new for e in self.scan(ok)),expected)

    def test_persistence(self):
        e=self.scan()[0]
        e.title,e.number='Пример (2025)','S02E01'
        self.history.persist([e])
        self.history=History(self.db)
        e=self.scan()[0]
        self.assertEqual(e.state,READY)
        e.excluded=True
        self.history.persist([e])
        self.assertEqual(self.scan()[0].state,OMIT)
        os.link(self.folder/'2.mkv',self.dst/'S02E01.mkv')
        self.assertEqual(self.scan()[0].state,LINKED)

    def test_restore_folder(self):
        self.history.exclude([self.folder])
        self.assertFalse(self.scan())
        self.history.exclude([self.folder],True)
        self.assertEqual(len(self.scan()),1)

    def test_replacement(self):
        e=self.scan()[0]
        e.excluded=True
        self.history.persist([e])
        (self.folder/'2.mkv').rename(self.root/'old')
        (self.folder/'2.mkv').touch()
        x=self.scan()[0]
        self.assertFalse(x.excluded)
        self.assertTrue(x.new)

    def test_bulk_gui(self):
        self.scan()
        (self.folder/'10.mkv').touch()
        self.scan()
        w=Window(self.cfg)
        w.review=self.r
        w.result=self.result
        w.navigate(4)
        w.show()
        self.app.processEvents()
        v=w.centralWidget().findChild(Tree)
        v.setColumnWidth(1,270)
        v.setCurrentItem(v.topLevelItem(0))
        def accept():
            d=QApplication.activeModalWidget()
            d.findChild(QComboBox).setCurrentText('Example (2020)')
            d.findChild(QCheckBox).setChecked(True)
            d.findChildren(QSpinBox)[0].setValue(3)
            d.accept()
        QTimer.singleShot(20,accept)
        next(b for b in w.centralWidget().findChildren(QPushButton) if b.text()=='Открыть / изменить').click()
        v.apply(NEW,'',False)
        self.assertEqual(v.topLevelItemCount(),1)
        w.close()
        w=Window(self.cfg)
        w.review=self.r
        w.result=self.result
        w.navigate(4)
        self.assertEqual(w.centralWidget().findChild(Tree).columnWidth(1),270)
        w.close()
        self.assertEqual({e.rel.name:e.number for e in self.scan()},{'2.mkv':'S03E01','10.mkv':'S03E02'})
