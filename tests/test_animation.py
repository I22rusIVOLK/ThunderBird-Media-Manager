import os,tempfile,unittest
os.environ['QT_QPA_PLATFORM']='offscreen'
from pathlib import Path
from unittest.mock import patch
from PySide6.QtWidgets import QApplication,QPushButton,QComboBox,QTableWidget
from app import setup,Window,Scan
import core,cartoons,watch,inbox,catalog,offline

class AuditTests(unittest.TestCase):
    def test_rules(self):
        for genres,state in [(['Боевик','Мультфильм'],1),([' animation '],1),(['Анимация'],1),
                             (['Детский','Семейный'],2),(['Боевик'],2),([],3),(['Студия Animation'],2)]:
            self.assertEqual(cartoons.classify(dict(genres=genres)),state)

    def test_partial(self):
        c=catalog.Client('test-key')
        with patch.object(c,'get',return_value=dict(Items=[],TotalRecordCount=5)):
            with self.assertRaises(ValueError):cartoons.audit(c,print,lambda:False)
        with self.assertRaises(InterruptedError):cartoons.audit(c,print,lambda:True)

class Screens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or setup()

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.config=self.root/'profile'/'settings.json'

    def window(self):
        w=Window(self.config)
        self.addCleanup(w.close)
        return w

    def test_review(self):
        w=self.window()
        w.navigate(8)
        def get(route,**kw):
            self.assertEqual(route,'Items')
            self.assertIn('Genres',kw['Fields'])
            return dict(TotalRecordCount=1,Items=[dict(Name='Тест',Id='a1',GenreItems=[dict(Name='Animation')])])
        def click(text):
            next(b for b in w.centralWidget().findChildren(QPushButton) if b.text()==text).click()
        with patch('vault.read',return_value='secret-key'),patch.object(catalog.Client,'get',side_effect=get):
            click('Проверить через Jellyfin')
        self.assertEqual(w.centralWidget().findChild(QTableWidget).rowCount(),2)
        def choose(n):
            next(c for c in w.centralWidget().findChildren(QComboBox) if c.count()==4).setCurrentIndex(n)
            click('Сохранить решение')
        choose(2)
        self.assertEqual(w.centralWidget().findChild(QTableWidget).rowCount(),1)
        w.navigate(0)
        w.navigate(8)
        self.assertEqual(w.centralWidget().findChild(QTableWidget).rowCount(),1)
        next(c for c in w.centralWidget().findChildren(QComboBox) if c.count()==8).setCurrentIndex(6)
        choose(0)
        self.assertEqual(watch.read(w.history.path,'animationChoices',None),{})
        self.assertNotIn('secret-key',str(watch.read(w.history.path,'animation/8096',None)))

    def test_startup(self):
        src=self.root/'TV'
        dst=self.root/'Library'
        src.mkdir()
        dst.mkdir()
        core.save(self.config,dict(core.DEFAULT,folders=[dict(src=str(src),dst=str(dst),kind='Сериалы',on=True)]))
        w=self.window()
        for i in [1,2]:
            (src/f'Show.S01E0{i}.mkv').write_bytes(b'test')
            worker=Scan(w.data,w.history)
            worker.run()
            self.assertFalse(worker.error)
        w.snapshot=catalog.Snapshot(shows={'a':dict(Name='Тест',Token='secret-key')},time='12:34')
        w.snapshot.port=8096
        offline.save_snapshot(w)
        w.ui.setValue('qbEnabled',True)
        w.close()
        stat=os.stat
        def guard(p,*args,**kw):
            if str(p).startswith((str(src),str(dst))):raise AssertionError(str(p))
            return stat(p,*args,**kw)
        with patch('os.stat',guard),patch('os.scandir',side_effect=AssertionError),patch.object(catalog.Client,'get',side_effect=AssertionError):
            again=self.window()
            self.assertTrue(again.from_cache)
            self.assertTrue(again.last_scan)
            self.assertEqual(again.snapshot.shows['a']['Name'],'Тест')
            self.assertNotIn('Token',again.snapshot.shows['a'])
            self.assertEqual(len(again.review.items),2)
            self.assertEqual(len(inbox.groups(again.review)),1)
            self.assertFalse(any(e.stable or e.armed for e in again.review.items))
            for page in [7,5,6,8]:again.navigate(page)
