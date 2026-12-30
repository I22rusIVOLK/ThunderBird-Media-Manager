import os
os.environ['QT_QPA_PLATFORM']='offscreen'
import unittest,tempfile
from pathlib import Path
from linkops import Journal,plan
from review import Review,READY,LINKED
from core import DEFAULT
from unittest.mock import patch

class LinkTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.lib=self.root/'Jellyfin'
        self.lib.mkdir()
        self.src=self.root/'Исходники'
        self.f=self.src/'Пример (2025)'/'S01E01.mkv'
        self.f.parent.mkdir(parents=True)
        self.f.write_bytes(b'original')
        self.db=Journal(self.root/'links.sqlite3')
        self.cfg=dict(DEFAULT,folders=[dict(src=str(self.src),dst=str(self.lib),kind='Сериалы',on=True)])
        self.e=self.scan()
        self.p=plan(self.e)

    def scan(self):
        r=Review()
        r.scan(self.cfg)
        return r.items[0]

    def create(self):
        self.assertEqual(self.db.apply([self.p])[0][0],'Создано')
        self.assertTrue(os.path.samefile(self.f,self.p.dst))

    def test_roundtrip(self):
        self.assertFalse(self.p.dst.exists())
        self.create()
        self.assertEqual(self.scan().state,LINKED)
        self.assertEqual(self.db.apply([self.p])[0][0],'Пропуск')
        self.assertEqual(Journal(self.db.path).undo([1])[0][0],'Отменено')
        self.assertFalse(self.p.dst.exists())
        self.assertEqual(self.f.read_bytes(),b'original')
        self.assertEqual(self.scan().state,READY)

    def test_replaced(self):
        self.create()
        self.p.dst.unlink()
        self.p.dst.write_bytes(b'new')
        self.db.undo([1])
        self.assertEqual(self.p.dst.read_bytes(),b'new')

    def test_missing_source(self):
        self.create()
        self.f.unlink()
        self.db.undo([1])
        self.assertTrue(self.p.dst.exists())

    def test_changed(self):
        self.f.write_bytes(b'modified!')
        self.assertEqual(self.db.apply([self.p])[0][0],'Пропуск')
        self.assertFalse(self.p.dst.exists())

    def test_occupied(self):
        self.p.dst.parent.mkdir(parents=True)
        self.p.dst.with_suffix('.mp4').write_bytes(b'other')
        self.assertEqual(self.db.apply([self.p])[0][0],'Пропуск')

    def test_link_failure(self):
        with patch('os.link',side_effect=PermissionError('locked')):
            self.assertEqual(self.db.apply([self.p])[0][0],'Пропуск')
        self.assertFalse(self.p.dst.exists())

    def test_reparse(self):
        try:self.p.dst.parent.parent.symlink_to(self.src,target_is_directory=True)
        except OSError:self.skipTest('no symlink support')
        self.assertEqual(self.db.apply([self.p])[0][0],'Пропуск')
        self.assertFalse((self.src/'Season 01').exists())

    def test_invalid(self):
        for title in ['..','A/B','CON','evil.','a:b']:
            self.e.title=title
            with self.assertRaises(ValueError):plan(self.e)

    def test_controls(self):
        from app import Window,setup,QApplication,QTimer,QPushButton,QMessageBox,QCheckBox
        from PySide6.QtWidgets import QTreeWidget,QTableWidget
        from PySide6.QtTest import QTest
        app=QApplication.instance() or setup()
        w=Window(self.root/'settings.json')
        w.data=self.cfg
        w.show()
        def wait_scan():
            for _ in range(150):
                if not w.worker:break
                QTest.qWait(20)
            self.assertIsNone(w.worker)
        def click(widget,text):
            next(b for b in widget.findChildren(QPushButton) if b.text().startswith(text)).click()
        w.start()
        wait_scan()
        tree=w.centralWidget().findChild(QTreeWidget)
        tree.topLevelItem(0).setSelected(True)
        def confirm():
            d=app.activeModalWidget()
            next(b for b in d.findChildren(QCheckBox) if b.text().startswith('Загрузки')).setChecked(True)
            next(b for b in d.findChildren(QCheckBox) if b.text().startswith('Проверить')).setChecked(False)
            QTimer.singleShot(20,lambda:app.activeModalWidget().accept())
            click(d,'Создать ссылки')
        QTimer.singleShot(20,confirm)
        click(w.centralWidget(),'Импорт выбранных')
        wait_scan()
        self.assertTrue(self.p.dst.exists())
        w.navigate(2)
        def undo():
            d=app.activeModalWidget()
            d.findChild(QTableWidget).selectRow(0)
            QTimer.singleShot(20,lambda:app.activeModalWidget().button(QMessageBox.Yes).click())
            QTimer.singleShot(80,lambda:app.activeModalWidget().accept())
            click(d,'Откатить выбранные')
        QTimer.singleShot(20,undo)
        click(w.centralWidget(),'Журнал импорта')
        wait_scan()
        self.assertFalse(self.p.dst.exists())
        self.assertTrue(self.f.exists())
        w.close()

    def test_choice(self):
        from app import Window,setup,QApplication,QPushButton,QMessageBox
        from inspect_ui import Comparison
        from diagnostics import source
        app=QApplication.instance() or setup()
        w=Window(self.root/'settings.json')
        self.f.with_suffix('.mp4').write_bytes(b'other')
        r=Review()
        r.scan(self.cfg)
        w.history.record(r,self.cfg,True)
        dlg=Comparison(w,r,{source(e):'test' for e in r.items})
        dlg.choices(r.items[0],None)
        with patch.object(QMessageBox,'question',return_value=QMessageBox.Yes):
            next(b for b in dlg.findChildren(QPushButton) if b.text().startswith('Предпочесть')).click()
        self.assertEqual(r.items[0].state,READY)
        self.assertTrue(r.items[1].excluded)
        w.close()
