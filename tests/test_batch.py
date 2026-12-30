import os
os.environ['QT_QPA_PLATFORM']='offscreen'
import unittest,tempfile
from pathlib import Path
from unittest.mock import patch,Mock
from types import SimpleNamespace
from PySide6.QtCore import QMimeData,QUrl,QTimer
from PySide6.QtWidgets import QDialog,QApplication
from app import Window,setup
from batch_import import unique,dropped,review_many
from arrival import inspect,summary,verify
from identify import folder_title,Choice
from catalog import norm
from core import DEFAULT
from review import Review

class Batch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or setup()

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.w=Window(self.root/'settings.json')
        self.addCleanup(self.w.close)
        self.src=self.root/'TV'
        self.dst=self.root/'Jellyfin'
        self.dst.mkdir()
        self.w.data=dict(DEFAULT,folders=[dict(src=str(self.src),dst=str(self.dst),on=True,kind='Сериалы')])
        self.folders=[self.src/name for name in ('Видеть','House (2004)')]
        for p in self.folders:p.mkdir(parents=True)
        (self.folders[0]/'See.S01E01.mkv').write_bytes(b'1')
        (self.folders[1]/'House.S01E01.mkv').write_bytes(b'2')
        self.w.review=Review()
        self.w.result=self.w.review.scan(self.w.data)
        self.w.history.record(self.w.review,self.w.data,True)
        self.path=r'E:\TV\See (2019)\Season 01\See (2019) S01E01-E02.mkv'
        self.client=Mock()
        self.client.items.side_effect=lambda kind,*a,**kw: ([dict(Id='abc',Path=r'E:\TV\See (2019)')] if kind=='Series' else [dict(Path=self.path,ParentIndexNumber=1,IndexNumber=1,IndexNumberEnd=2)])

    def test_drop(self):
        mime=QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(x)) for x in self.folders]*2)
        self.assertEqual(unique(dropped(mime)),self.folders)
        with self.assertRaises(ValueError):unique(self.folders+[self.src])
        mime.setUrls([QUrl('https://example.com/')])
        self.assertFalse(dropped(mime))

    def test_language(self):
        rows=[e for e in self.w.review.items if e.rel.stem.startswith('See')]
        self.assertEqual(folder_title('Видеть (2019)',rows,self.folders[0],set(),True)[0],'See (2019)')
        self.assertEqual(folder_title('See (2019)',rows,self.folders[0],set(),False)[0],'Видеть (2019)')
        self.assertEqual(folder_title('Видеть (2019)',rows,self.folders[0],{'See (2019)'},False)[0],'See (2019)')
        c=Choice('Видеть (2019)')
        c.original='See'
        self.assertEqual(folder_title(c,[],self.folders[0],set(),True)[0],'See (2019)')

    def test_many(self):
        def choose(dlg):
            if dlg.name.currentText()=='See':dlg.name.setEditText('See (2019)')
            return QDialog.Accepted
        with patch('identify_ui.Wizard.exec',choose),patch('link_ui.preview') as preview,patch('batch_import.QMessageBox.information'):
            review_many(self.w,self.folders)
            preview.assert_called_once()
            entries=preview.call_args.args[1].selected_entries()
            self.assertEqual({e.title for e in entries},{'House (2004)','See (2019)'})
        self.assertFalse(list(self.dst.iterdir()))

    def test_confirm(self):
        found,wrong=inspect(self.client,[self.path],lambda:False)
        self.assertEqual(found,{norm(self.path)})
        self.assertFalse(wrong)
        self.assertEqual(self.client.items.call_args.kwargs['parent'],'abc')
        self.assertEqual(len(summary([self.path,'missing'],found,wrong)[1]),1)
        self.assertTrue(inspect(self.client,[self.path.replace('-E02','')],lambda:False)[0]==set())

    def test_thread(self):
        with patch('arrival.vault.read',return_value='fake-test'),patch('arrival.Client',return_value=self.client):
            text,details=verify(self.w,[self.path])
            self.assertIn('Фоновая',text)
            self.finish()
            self.assertIn('все номера совпали',self.w.events[0])

    def finish(self):
        from PySide6.QtTest import QTest
        for _ in range(150):
            QTest.qWait(15)
            if not self.w.arrivals:return
        self.fail('Фоновая проверка не завершилась')

    def test_delayed(self):
        query=self.client.items.side_effect
        self.client.items.side_effect=[[],query('Series'),query('Episode')]
        with patch('arrival.Check.delays',(0,0)),patch('arrival.vault.read',return_value='fake-test'),patch('arrival.Client',return_value=self.client):
            verify(self.w,[self.path])
            self.finish()
            self.assertIn('все номера совпали',self.w.events[0])

    def test_manual_fallback(self):
        self.client.items.side_effect=[[],self.client.items.side_effect('Episode')]
        with patch('arrival.vault.read',return_value='fake-test'),patch('arrival.Client',return_value=self.client):
            verify(self.w,[self.path],manual=True)
            self.finish()
            self.assertTrue(self.client.items.call_args.kwargs['light'])
            self.assertIn('все номера совпали',self.w.events[0])

    def test_stop(self):
        with patch('arrival.Check.delays',(60,)),patch('arrival.vault.read',return_value='fake-test'),patch('arrival.Client',return_value=self.client):
            verify(self.w,[self.path])
            next(iter(self.w.arrivals)).control.click()
            self.finish()
            self.assertIn('остановлена',self.w.events[0])

    def test_journal_recheck(self):
        import link_ui
        from PySide6.QtWidgets import QTableWidget,QPushButton
        def choose():
            dlg=QApplication.activeModalWidget()
            dlg.findChild(QTableWidget).selectRow(0)
            next(b for b in dlg.findChildren(QPushButton) if b.text()=='Проверить пакет в Jellyfin').click()
        with patch('link_ui.journal') as db,patch('arrival.verify',return_value=('ok',[])) as check:
            db.return_value.records.return_value=[dict(ts='2026-12-29T19:47',batch=batch,state=state,dst=name,src='src',note='') for batch,state,name in [('a','Создано','one'),('b','Создано','other'),('a','Создано','two'),('a','Отменено','skip')]]
            QTimer.singleShot(20,choose)
            link_ui.show(self.w)
            check.assert_called_once_with(self.w,['one','two'],manual=True)
            db.return_value.undo.assert_not_called()
