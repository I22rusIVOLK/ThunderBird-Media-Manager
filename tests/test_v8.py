import os,tempfile,unittest
os.environ['QT_QPA_PLATFORM']='offscreen'
from pathlib import Path
from unittest.mock import Mock,patch
from PySide6.QtWidgets import QApplication,QComboBox,QSpinBox,QPushButton,QMessageBox
import app,catalog,desktop,identify,inbox,qbt

class UpdateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or app.setup()

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.cfg=self.root/'settings.json'

    def test_year(self):
        for sep in ('-','–','—'):
            self.assertEqual(identify.clean(f'Black Books (2000{sep}2004) DVDRip-AVC.Rus.Eng.Ozz'),('Black Books','2000'))
        self.assertEqual(identify.clean('1923 (2022–2025)'),('1923','2022'))
        self.assertEqual(identify.clean('Luther.S01-05.2010-2019.BDRip')[0],'Luther')

    def test_history(self):
        path=self.root/'history.sqlite3'
        h=app.History(path)
        h.events('запись')
        self.assertEqual(h.completed({'x':('S01',False),'y':('S02',True)}),[])
        h=app.History(path)
        self.assertEqual(h.events(),['запись'])
        self.assertEqual(h.completed({'x':('S01',True)}),['S01'])
        self.assertEqual(h.completed({'x':('S01',True)}),[])

    def test_web(self):
        self.assertEqual(catalog.series_url(dict(Id='abc',ServerId='def',Token='secret'),8123),'http://localhost:8123/web/index.html#/details?id=abc&serverId=def')
        self.assertFalse(catalog.series_url(dict(Id='x&param=a'),8096))

    def test_interval(self):
        w=app.Window(self.cfg)
        w.navigate(3)
        mode=next(c for c in w.centralWidget().findChildren(QComboBox) if c.findText('Свой интервал')>=0)
        mode.setCurrentIndex(5)
        spin=w.centralWidget().findChild(QSpinBox)
        spin.setValue(1)
        self.assertEqual(w.timer.interval(),60000)
        w.close()
        w=app.Window(self.cfg)
        self.assertEqual(w.minutes,1)
        w.close()

    def test_startup(self):
        path=self.root/'runtime'/'pythonw.exe'
        path.parent.mkdir()
        path.touch()
        with patch.object(desktop,'ROOT',self.root):
            self.assertEqual(desktop.launch_command(),f'"{path}" "{self.root / "app.py"}" --tray')

    def test_tray(self):
        w=app.Window(self.cfg)
        with patch('desktop.QSystemTrayIcon.isSystemTrayAvailable',return_value=False):
            self.assertIsNone(desktop.tray(w))
        w.show()
        w.ui.setValue('toTray',True)
        with patch('desktop.tray',return_value=True):
            w.showMinimized()
            self.app.processEvents()
            self.assertTrue(w.isHidden())
            desktop.restore(w,7)
            self.assertTrue(w.isVisible())
            self.assertEqual(w.page,7)
        w.close()

    def test_whole_torrent(self):
        src=self.root/'TV'
        dst=self.root/'library'
        dst.mkdir()
        folder=src/'Black Books (2000–2004) DVDRip-AVC.Rus.Eng.Ozz'
        folder.mkdir(parents=True)
        w=app.Window(self.cfg)
        w.data['folders']=[dict(src=str(src),dst=str(dst),kind='Сериалы',on=True)]
        files=[]
        for i in range(18):
            p=folder/f'Black.Books.S{i//6+1:02}E{i%6+1:02}.mkv'
            p.write_bytes(b'123')
            files.append(dict(name=str(p.relative_to(src)),size=3,priority=1,progress=1))
            if i==0:
                (folder/'Other.S01E01.mkv').write_bytes(b'123')
                scan=app.Scan(w.data,w.history)
                scan.run()
        scan=app.Scan(w.data,w.history)
        scan.run()
        self.assertFalse(scan.error)
        w.result,w.review=scan.result,scan.review
        client=Mock()
        t=dict(name='Black Books',hash='b'*40,progress=1,state='stalledUP',amount_left=0,
               save_path=str(src),content_path=str(folder))
        client.get.side_effect=[[t],files]
        qb,_=qbt.snapshot(client,inbox.groups(w.review),lambda:False)
        w.review.qb=qb
        qbt.compare(w.review,lambda:False)
        key=next(iter(qb))
        self.assertEqual(len(inbox.groups(w.review)[key]),17)
        self.assertEqual(len(qb.extra[key]),1)
        w.navigate(7)
        btn=next(b for b in w.centralWidget().findChildren(QPushButton) if b.text().startswith('Проверить ещё'))
        with patch('identify_ui.offer') as offer,patch.object(QMessageBox,'question',return_value=QMessageBox.Yes):
            btn.click()
            offer.assert_called_once()
            self.assertEqual(len(w.scope),18)
            self.assertEqual(len(inbox.groups(w.review)[key]),17)
        w.close()
