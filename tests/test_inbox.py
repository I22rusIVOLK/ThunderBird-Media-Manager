import os,tempfile,unittest
os.environ['QT_QPA_PLATFORM']='offscreen'
from pathlib import Path
from unittest.mock import patch
from app import Window,Scan,setup,QApplication
from core import DEFAULT,save
from history import History
from linkops import Journal
import inbox

class InboxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or setup()

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.src=self.root/'TV'
        self.folder=self.src/'Luther'
        self.dst=self.root/'Jellyfin'
        self.folder.mkdir(parents=True)
        season=self.dst/'Luther (2010)'/'Season 01'
        season.mkdir(parents=True)
        (season/'Luther (2010) S01E01.mkv').write_bytes(b'old')
        self.data=dict(DEFAULT,folders=[dict(src=str(self.src),dst=str(self.dst),kind='Сериалы',on=True)])
        self.cfg=self.root/'settings.json'
        save(self.cfg,self.data)
        self.file=self.folder/'Luther.S02E01.mkv'
        self.scan(1)
        self.file.write_bytes(b'new')
        self.scan(2)

    def scan(self,now,epoch='token',scheduled=True):
        self.history=History(self.root/'history.sqlite3')
        self.worker=w=Scan(self.data,self.history)
        w.root=str(self.src)
        w.epoch=epoch
        w.scheduled=scheduled
        with patch('inbox.time.time',return_value=now):w.run()
        self.assertFalse(w.error,w.error)
        self.rows=[e for group in inbox.groups(w.review).values() for e in group]
        return w.receipts

    def test_auto_and_undo(self):
        self.assertTrue(self.rows[0].fresh)
        self.assertFalse(self.scan(601))
        self.assertFalse(self.rows[0].fresh)
        results=self.scan(602)
        self.assertTrue(results)
        self.assertTrue(os.path.samefile(results[0][1],self.file))
        self.assertFalse(self.rows)
        db=Journal(self.root/'links.sqlite3')
        db.undo([db.records()[0]['id']])
        self.assertFalse(self.scan(1500))
        self.assertTrue(self.file.exists())

    def test_changing(self):
        self.file.write_bytes(b'changed')
        self.assertFalse(self.scan(700))
        self.assertFalse(self.rows[0].stable)
        self.assertTrue(self.scan(1300))

    def test_manual(self):
        self.assertFalse(self.scan(900,scheduled=False))
        self.assertTrue(self.rows[0].stable)
        inbox.dismiss(self.history,self.rows)
        self.assertFalse(self.scan(1600))
        self.assertFalse(self.rows)

    def test_preexisting(self):
        self.assertFalse(self.scan(900,epoch='changed'))
        self.assertFalse(self.rows[0].armed)

    def test_pending_marker(self):
        Path(str(self.file)+'.!qB').touch()
        self.assertFalse(self.scan(900))

    def test_unknown(self):
        (self.folder/'See.S01E02.mkv').write_bytes(b'new')
        self.assertFalse(self.scan(900))
        self.assertFalse(self.scan(1900))

    def test_ui(self):
        w=Window(self.cfg)
        self.addCleanup(w.close)
        w.review=self.worker.review
        w.result=self.worker.result
        w.navigate(7)
        from PySide6.QtWidgets import QTableWidget,QPushButton
        self.assertEqual(w.centralWidget().findChild(QTableWidget).rowCount(),1)
        next(b for b in w.centralWidget().findChildren(QPushButton) if b.text()=='Открыть серии').click()
        self.assertEqual(w.scope,{str(self.file)})

    def test_inbox_search(self):
        new=self.src/'See'
        new.mkdir()
        (new/'See.S01E01.mkv').write_bytes(b'new')
        self.scan(10)
        self.scan(800,scheduled=False)
        cache={}
        with patch('vault.read',return_value='key-test'),patch('catalog.Client.get',return_value=[dict(Name='Видеть',ProductionYear=2019,OriginalTitle='See')]) as get:
            for _ in range(2):inbox.lookup(self.worker.review,cache,8096,lambda:False)
            get.assert_called_once()
        e=next(x for x in self.rows if x.rel.parent.name=='See')
        self.assertEqual(e.candidate,'Видеть (2019)')
        self.assertFalse(inbox.eligible(self.worker.review,e))
        from identify_ui import Wizard
        w=Window(self.cfg)
        self.addCleanup(w.close)
        w.review=self.worker.review
        wizard=Wizard(w,new,[e])
        self.assertEqual(wizard.name.currentText(),'Видеть (2019)')
        wizard.reject()

    def test_switch_modes(self):
        from PySide6.QtWidgets import QCheckBox,QComboBox,QMessageBox
        w=Window(self.cfg)
        self.addCleanup(w.close)
        w.navigate(3)
        auto=next(b for b in w.centralWidget().findChildren(QCheckBox) if b.text()=='Автоимпорт')
        self.assertFalse(auto.isEnabled())
        combo=w.centralWidget().findChild(QComboBox)
        combo.setCurrentIndex(1)
        self.assertFalse(auto.isEnabled())
        next(b for b in w.centralWidget().findChildren(QCheckBox) if b.text().startswith('Проверять наблюдаемые')).click()
        self.assertTrue(auto.isEnabled())
        with patch('inbox_ui.QInputDialog.getItem',return_value=(str(self.src),True)),patch('inbox_ui.QMessageBox.question',return_value=QMessageBox.Yes):
            auto.click()
        self.assertTrue(w.ui.value('autoEpoch'))
        combo.setCurrentIndex(0)
        self.assertFalse(w.ui.value('autoEpoch'))
        self.assertFalse(w.timer.isActive())

    def test_partial_scan_keeps_queue(self):
        r=self.worker.review
        self.history.record(r,self.data,False)
        self.assertTrue(self.scan(900))

    def test_no_import_other_root(self):
        self.scan(900,scheduled=False)
        self.assertFalse(inbox.auto_apply(self.worker.review,self.history,lambda:False,'other'))

    def test_ambiguous_year(self):
        folder=self.dst/'Luther (2022)'/'Season 01'
        folder.mkdir(parents=True)
        (folder/'Luther (2022) S01E01.mkv').write_bytes(b'another')
        self.assertFalse(self.scan(900))

    def test_qb_guard(self):
        import qbt
        self.scan(900,scheduled=False)
        review=self.worker.review
        review.qb={}
        self.assertFalse(inbox.auto_apply(review,self.history,lambda:False,str(self.src)))
        review.qb[self.rows[0].group]=qbt.Status(False,'50%','Загрузка')
        self.assertFalse(inbox.auto_apply(review,self.history,lambda:False,str(self.src)))
        review.qb[self.rows[0].group]=qbt.Status(True,'100%','Готово')
        self.assertTrue(inbox.auto_apply(review,self.history,lambda:False,str(self.src)))

    def multi(self):
        import qbt
        from unittest.mock import Mock
        (self.folder/'Luther.S03E01.mkv').write_bytes(b'new')
        self.scan(10,scheduled=False)
        self.scan(800,scheduled=False)
        r=self.worker.review
        torrents=[]
        files={}
        for i in [2,3,4]:
            h=str(i)*40
            name=f'Luther.S0{i}E01.mkv'
            torrents.append(dict(hash=h,save_path=str(self.src),name=name,content_path=str(self.folder/name),
                    progress=1 if i==2 else .25,state='stalledUP' if i==2 else 'downloading',amount_left=0 if i==2 else 50))
            files[h]=[dict(name='Luther/'+name,size=3,priority=1,progress=1 if i==2 else .25)]
        client=Mock()
        client.get.side_effect=lambda route:torrents if route=='torrents/info' else files[route.split('=')[1]]
        r.qb,_=qbt.snapshot(client,inbox.groups(r),lambda:False)
        return r

    def test_multi_auto(self):
        import qbt
        r=self.multi()
        self.assertEqual(len(inbox.groups(r)),2)
        self.assertEqual(len(r.qb.waiting[self.rows[0].group]),1)
        self.assertFalse(qbt.allowed(r,self.rows))
        results=inbox.auto_apply(r,self.history,lambda:False,str(self.src))
        self.assertEqual(len(results),1)
        self.assertIn('S02E01',results[0][1])
        self.assertTrue(os.path.samefile(results[0][1],self.file))
        self.assertFalse((self.dst/'Luther (2010)'/'Season 03').exists())

    def test_multi_ui(self):
        from PySide6.QtWidgets import QTableWidget,QPushButton
        w=Window(self.cfg)
        self.addCleanup(w.close)
        w.review=self.multi()
        w.result=self.worker.result
        w.navigate(7)
        t=w.centralWidget().findChild(QTableWidget)
        self.assertEqual(t.rowCount(),2)
        self.assertIn('100%',t.item(0,3).text())
        self.assertIn('25%',t.item(1,3).text())
        button=next(b for b in w.centralWidget().findChildren(QPushButton) if b.text()=='Проверить оформление')
        t.setCurrentCell(1,0)
        self.assertFalse(button.isEnabled())
        t.setCurrentCell(0,0)
        self.assertTrue(button.isEnabled())
        with patch('identify_ui.offer') as offer:
            button.click()
            offer.assert_called_once_with(w,self.folder)
        self.assertEqual(w.scope,{str(self.file)})

    def test_multi_unmatched(self):
        import qbt
        (self.folder/'Luther.S02E02.mkv').write_bytes(b'new')
        r=self.multi()
        self.assertEqual(len(inbox.groups(r)),3)
        missing=next(e for e in self.rows if e.number=='S02E02')
        self.assertFalse(qbt.allowed(r,[missing]))
        self.assertEqual(sum(qbt.allowed(r,[e]) for e in self.rows),1)
