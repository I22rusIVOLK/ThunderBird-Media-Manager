import os,unittest,sys
os.environ['QT_QPA_PLATFORM']='offscreen'
from pathlib import Path
from unittest.mock import patch,Mock
import correction, test_linkops
from media_cache import Cache
from review import Review,LINKED
from linkops import plan
from diagnostics import source
from app import setup,Window,QApplication,QTimer,QPushButton,QMessageBox
from inspect_ui import Comparison
from season_ui import Controls

class CorrectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or setup()

    def setUp(self):
        test_linkops.LinkTests.setUp(self)
        self.f.unlink()
        for i in [20,21,22,23]:
            f=self.f.with_name(f'S03E{i}.mkv')
            f.write_bytes(b'episode'+bytes([i]))
        self.f=f
        self.r=Review()
        self.r.scan(self.cfg)
        self.db.apply([plan(e) for e in self.r.items])
        self.reload()
        self.c=correction.prepare(self.e,'S03E23-E24')
        self.cache=Cache(self.root)

    scan=test_linkops.LinkTests.scan

    def reload(self):
        self.r=Review()
        self.r.scan(self.cfg)
        self.e=self.r.items[-1]
        self.assertEqual(self.e.state,LINKED)

    def test_roundtrip(self):
        rid=correction.apply(self.db,self.c)
        self.assertFalse(self.c.old.exists())
        self.assertTrue(self.c.new.samefile(self.f))
        self.assertEqual(self.db.undo([4]),[])
        self.reload()
        self.assertEqual(self.e.number,'S03E23-E24')
        correction.undo(self.db,rid)
        self.assertTrue(self.c.old.samefile(self.f))
        self.assertFalse(self.c.new.exists())
        self.assertEqual(self.db.undo([4])[0][0],'Отменено')
        self.assertTrue(self.f.exists())

    def test_occupied(self):
        self.c.old.with_name('Other S03E24.mp4').write_bytes(b'other')
        with self.assertRaises(ValueError):correction.apply(self.db,self.c)
        self.assertTrue(self.c.old.samefile(self.f))

    def test_changed(self):
        self.c.old.unlink()
        self.c.old.write_bytes(b'other')
        with self.assertRaises(ValueError):correction.apply(self.db,self.c)
        self.assertEqual(self.c.old.read_bytes(),b'other')

    def test_undo_collision(self):
        rid=correction.apply(self.db,self.c)
        self.c.old.write_bytes(b'new')
        with self.assertRaises(ValueError):correction.undo(self.db,rid)
        self.assertTrue(self.c.new.samefile(self.f))
        self.assertEqual(self.c.old.read_bytes(),b'new')

    def test_external(self):
        from linkops import Journal
        ext=Journal(self.root/'new.sqlite3')
        rid=correction.apply(ext,self.c)
        correction.undo(ext,rid)
        self.assertTrue(self.c.old.samefile(self.f))
        self.assertFalse(ext.undo([rid]))

    def test_cache(self):
        fn=Mock(return_value={'seconds':42})
        for i in range(2):Cache(self.root).read(str(self.f),fn)
        self.assertEqual(fn.call_count,1)
        self.f.write_bytes(b'different file length')
        self.cache.read(str(self.f),fn)
        self.assertEqual(fn.call_count,2)
        self.cache.read(str(self.f),fn,True)
        self.assertEqual(fn.call_count,3)

    def dialog(self):
        self.w=Window(self.root/'settings.json')
        self.addCleanup(self.w.close)
        for e in self.r.items:
            self.cache.read(source(e),lambda path:{'seconds':5103 if e is self.e else 2580})
        self.cache.restore(self.r)
        self.r.refresh()
        dlg=Comparison(self.w,self.r,{source(e):e.number for e in self.r.items})
        dlg.controls=Controls(dlg,self.r.items)
        dlg.highlight()
        self.assertIn('S03E23-E24',dlg.controls.fix.text())
        return dlg

    def test_mute(self):
        dlg=self.dialog()
        dlg.controls.mute.click()
        self.reload()
        self.cache.restore(self.r)
        self.r.refresh()
        self.assertFalse(self.r.alerts)
        dlg.controls.mute.click()
        self.cache.restore(self.r)
        self.r.refresh()
        self.assertIn(source(self.e),self.r.alerts)
        dlg.close()

    def test_ui(self):
        dlg=self.dialog()
        def click():
            widget=self.app.activeModalWidget()
            next(b for b in widget.findChildren(QPushButton) if b.text()=='Переименовать ссылку').click()
        QTimer.singleShot(30,click)
        dlg.controls.fix.click()
        self.assertTrue(self.c.new.samefile(self.f))
        self.assertEqual(self.db.records()[0]['state'],'Новый номер')

    def test_journal_controls(self):
        import link_ui
        from PySide6.QtWidgets import QTableWidget
        correction.apply(self.db,self.c)
        w=Window(self.root/'settings.json')
        self.addCleanup(w.close)
        def select():
            dlg=self.app.activeModalWidget()
            dlg.findChild(QTableWidget).selectRow(0)
            next(b for b in dlg.findChildren(QPushButton) if b.text()=='Вернуть прежний номер').click()
        QTimer.singleShot(20,select)
        with patch.object(QMessageBox,'question',return_value=QMessageBox.Yes),patch.object(link_ui,'result'):
            link_ui.show(w)
        self.assertTrue(self.c.old.samefile(self.f))
        self.assertFalse(self.c.new.exists())
