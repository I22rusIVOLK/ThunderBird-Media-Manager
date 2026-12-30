import os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch,Mock
os.environ['QT_QPA_PLATFORM']='offscreen'
import simple as s,linkops,watch,history
from catalog import norm

class Simple(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.base=Path(d.name)/'Всё'
        self.base.mkdir()
        self.out=self.base.parent/'JellyfinMedia'
        self.j=linkops.Journal(self.base.parent/'links.sqlite3')
        self.job=Mock()
        self.job.isInterruptionRequested.return_value=False

    def video(self,name):
        p=self.base/name
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_bytes(b'video')
        return p

    def items(self,snapshot=None):
        rows=s.read_files(self.base,self.job)
        s.classify(self.base,rows,snapshot or {},{},{})
        s.preview(self.base,rows,self.j)
        return rows

    def test_four(self):
        cards=[]
        for i,k in enumerate(s.KINDS):
            serial=i%2==1
            p=self.video(f'Video {i}'+('/Season 01/S01E02.mkv' if serial else '.mkv'))
            cards.append(dict(name=f'Title {i}',key=str(i),path=str(p.parent.parent if serial else p),
                kind='Series' if serial else 'Movie',genres=['Боевик','Animation'] if i>=2 else ['Семейный'],year='2001'))
        rows=self.items(dict(rows=cards))
        self.assertEqual({r['kind'] for r in rows},set(s.KINDS))
        self.assertFalse(self.out.exists())
        receipts,errors=s.apply(self.base,rows,self.j,None,self.job)
        self.assertEqual(len(receipts),4)
        self.assertFalse(errors)
        for r in rows:self.assertTrue(os.path.samefile(self.base/r['rel'],r['dst']))
        self.assertTrue(all(x['note']=='В журнале' for x in self.items()))
        self.j.undo([r['id'] for r in self.j.records()])
        for r in rows:
            self.assertFalse(Path(r['dst']).exists())
            self.assertEqual((self.base/r['rel']).read_bytes(),b'video')

    def test_episode(self):
        p=self.video('random.mkv')
        card=dict(name='Название',id='abcd',key='s',kind='Series',genres=['мультфильм'],year='1999')
        rows=self.items(dict(rows=[card],episodes={norm(p):['abcd',1,5,6]}))
        self.assertEqual(rows[0]['num'],'S01E05-E06')
        self.assertEqual(rows[0]['kind'],s.SHOW)

    def test_conflict(self):
        self.video('Movie.2021.mkv')
        self.video('Movie.2021.mp4')
        rows=self.items()
        self.assertTrue(all(r['note']=='Выберите версию' for r in rows))
        rows[0]['kind']=s.SKIP
        receipts,errors=s.apply(self.base,rows,self.j,None,self.job)
        self.assertEqual(len(receipts),1)
        self.assertEqual(receipts[0][0],'Создано')
        self.assertEqual(len(list(self.out.iterdir())),4)

    def test_changed(self):
        p=self.video('a.mkv')
        rows=self.items()
        p.write_bytes(b'changed')
        self.assertTrue(s.apply(self.base,rows,self.j,None,self.job)[1])
        self.assertFalse(self.out.exists())

    def test_forbidden(self):
        for p in (self.out,self.out/'Фильмы',Path(self.out.anchor),Path('relative')):
            with self.assertRaises(ValueError):s.roots(p)
        self.video('Movie.2000.mkv')
        rows=self.items()
        rows[0]['title']='../escape'
        self.assertFalse(s.apply(self.base,rows,self.j,None,self.job)[0])

    def test_qbt(self):
        p=self.video('Show.S01E02.mkv')
        rows=self.items()
        self.assertEqual(rows[0]['kind'],s.TV)
        with patch.object(s.movies,'active',return_value=[norm(p)]):
            self.assertFalse(s.apply(self.base,rows,self.j,None,self.job)[0])
        h=history.History(self.base.parent/'history.sqlite3')
        watch.write(h.path,s.CACHE,dict(source=str(self.base),files=[]))
        c=Mock()
        key='b'*40
        c.get.side_effect=[[dict(hash=key,progress=1,state='uploading',amount_left=0,save_path=str(self.base),content_path=str(p))],
                           [dict(name=p.name,size=5,priority=1,progress=1)]]
        with patch('os.scandir',side_effect=AssertionError):
            data=s.completed(c,str(self.base),{key},h,lambda:False)
            self.assertEqual(s.append_finished(h.path,str(self.base),data),1)
            self.assertEqual(s.append_finished(h.path,str(self.base),data),0)

    def test_no_overwrite(self):
        self.video('Movie.2020.mp4')
        rows=self.items()
        dst=Path(rows[0]['dst'])
        dst.parent.mkdir(parents=True)
        dst.write_bytes(b'other')
        self.assertFalse(s.apply(self.base,rows,self.j,None,self.job)[0])
        self.assertEqual(dst.read_bytes(),b'other')

    def test_window(self):
        from app import Window,setup,QApplication
        from PySide6.QtWidgets import QTableWidget
        app=QApplication.instance() or setup()
        cfg=self.base.parent/'settings.json'
        self.video('Test (2002)/Season 01/S01E01.mkv')
        w=Window(cfg)
        self.addCleanup(w.close)
        self.assertTrue(w.simple_mode)
        with patch('vault.read',return_value=''):w.simple_open(str(self.base))
        self.assertEqual(w.centralWidget().findChild(QTableWidget).rowCount(),1)
        w.switch_mode(False)
        w.ui.sync()
        other=Window(cfg)
        self.addCleanup(other.close)
        self.assertFalse(other.simple_mode)
        with patch('os.scandir',side_effect=AssertionError):
            other.switch_mode(True)
            self.assertEqual(other.centralWidget().findChild(QTableWidget).rowCount(),1)

    def test_relaunch_starts_at_welcome(self):
        from app import Window,setup,QApplication
        from PySide6.QtWidgets import QTableWidget,QPushButton,QLabel
        app=QApplication.instance() or setup()
        cfg=self.base.parent/'settings.json'
        self.video('Test (2002)/Season 01/S01E01.mkv')
        first=Window(cfg)
        first.switch_mode(True)
        with patch('vault.read',return_value=''):first.simple_open(str(self.base))
        self.assertIsNotNone(first.centralWidget().findChild(QTableWidget))
        first.close()
        other=Window(cfg)
        self.addCleanup(other.close)
        self.assertTrue(other.simple_mode)
        self.assertEqual(other.simple_source,str(self.base))
        with patch.object(s,'read_files',side_effect=AssertionError),patch.object(s,'metadata',side_effect=AssertionError):
            for _ in range(2):
                view=other.centralWidget()
                self.assertIsNone(view.findChild(QTableWidget))
                self.assertTrue(any(x.text()=='Где лежат ваши видео?' for x in view.findChildren(QLabel)))
                other.draw()
            btn=next(b for b in other.centralWidget().findChildren(QPushButton) if b.text()=='Открыть последний план')
            btn.click()
            self.assertEqual(other.centralWidget().findChild(QTableWidget).rowCount(),1)

    def test_back_and_reopen(self):
        from app import Window,setup,QApplication
        from PySide6.QtWidgets import QTableWidget,QPushButton
        app=QApplication.instance() or setup()
        self.video('Test (2002)/Season 01/S01E01.mkv')
        w=Window(self.base.parent/'settings.json')
        self.addCleanup(w.close)
        w.switch_mode(True)
        with patch('vault.read',return_value=''):w.simple_open(str(self.base))
        def click(text):
            next(b for b in w.centralWidget().findChildren(QPushButton) if b.text()==text).click()
        saved=watch.read(w.history.path,s.CACHE,{})
        with patch.object(s,'read_files',side_effect=AssertionError),patch.object(s,'metadata',side_effect=AssertionError):
            for _ in range(2):
                click('← Назад')
                self.assertIsNone(w.centralWidget().findChild(QTableWidget))
                self.assertTrue(w.simple_mode)
                self.assertEqual(w.simple_source,str(self.base))
                click('Открыть последний план')
                self.assertEqual(w.centralWidget().findChild(QTableWidget).rowCount(),1)
                self.assertEqual(watch.read(w.history.path,s.CACHE,{}),saved)

    def test_pro_choices(self):
        import json
        self.video('Movie.2021.mkv')
        self.video('Movie.2021.mp4')
        rows=self.items()
        ids=[str((norm(self.base/r['rel']),tuple(r['sig'][:2]))) for r in rows]
        s.previous_choices(self.base,rows,{json.dumps(['folder',ids]):ids[:1]})
        s.preview(self.base,rows,self.j)
        self.assertEqual(rows[1]['note'],'Пропущено')
        self.assertFalse(rows[0]['note'])

    def test_filtered(self):
        self.video('Two.mkv')
        self.video('One.mkv')
        rows=self.items()
        result,errors=s.apply(self.base,rows,self.j,None,self.job,{'One.mkv'})
        self.assertEqual(len(result),1)
        self.assertTrue(result[0][1].endswith('One.mkv'))

class ConfiguredImport(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home=Path(tmp.name)
        self.root=home/'Сериалы'
        self.show=self.root/'Крёстный отец Гарлема'
        self.dst=home/'JellyfinMedia'/'Сериалы'
        self.folders=[dict(src=str(self.root),dst=str(self.dst),kind=s.TV,on=True)]
        self.job=Mock()
        self.job.isInterruptionRequested.return_value=False
        self.j=linkops.Journal(home/'db')
        for i in range(1,5):
            season=self.show/f'Godfather.of.Harlem.S0{i}.1080p'
            season.mkdir(parents=True)
            (season/'01.mkv').write_bytes(b'test')

    def check_import(self,base,count):
        targets,matched=s.routes(base,self.folders)
        rows=s.read_files(base,self.job)
        s.classify(base,rows,{},{},{})
        s.series_context(base,rows,matched)
        s.preview(base,rows,self.j,targets)
        self.assertEqual(len(rows),count)
        self.assertFalse(self.dst.exists())
        for r in rows:
            self.assertFalse(r['note'])
            self.assertIn(self.dst/self.show.name,Path(r['dst']).parents)
        receipts,errors=s.apply(base,rows,self.j,None,self.job,folders=self.folders)
        self.assertFalse(errors)
        self.assertEqual(len(receipts),count)
        for r in rows:self.assertTrue((base/r['rel']).samefile(r['dst']))
        self.assertFalse((base.parent/'JellyfinMedia').exists())
        self.assertFalse(s.apply(base,rows,self.j,None,self.job,folders=self.folders)[0])
        self.j.undo([r['id'] for r in self.j.records()])
        for r in rows:
            self.assertFalse(Path(r['dst']).exists())
            self.assertTrue((base/r['rel']).exists())

    def test_harlem(self):
        self.check_import(self.show,4)

    def test_custom_season(self):
        import onboarding
        self.dst=self.root.parent/'TV Links'
        self.folders[0]['dst']=str(self.dst)
        self.assertIn((s.TV,self.dst,'tvshows'),onboarding.final_entries(self.show,self.folders))
        self.check_import(next(self.show.iterdir()),1)

    def test_block_output(self):
        self.folders[0]['dst']=str(self.root/'links')
        with self.assertRaises(ValueError):s.routes(self.show,self.folders)
        with self.assertRaises(ValueError):s.routes(self.root/'links',self.folders)

    def test_custom_movie(self):
        self.folders[0].update(kind=s.FILM,dst=str(self.root.parent/'Cinema'))
        targets,_=s.routes(self.show,self.folders)
        self.assertEqual(targets[s.FILM],self.root.parent/'Cinema')

    def test_drag_show(self):
        from app import Window,setup,QApplication
        from PySide6.QtWidgets import QTableWidget,QLabel
        from PySide6.QtCore import QMimeData,QUrl
        app=QApplication.instance() or setup()
        w=Window(self.root.parent/'settings.json')
        self.addCleanup(w.close)
        w.data['folders']=self.folders
        w.switch_mode(True)
        mime=QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(self.show))])
        event=Mock()
        event.mimeData.return_value=mime
        with patch('vault.read',return_value=''),patch('simple_ui.QMessageBox.warning') as warn:
            w.dropEvent(event)
            warn.assert_not_called()
        view=w.centralWidget()
        self.assertEqual(view.findChild(QTableWidget).rowCount(),4)
        self.assertEqual(view.findChild(QTableWidget).item(0,2).text(),"S01E01")
        self.assertTrue(any("сериалов — 1" in x.text() for x in view.findChildren(QLabel)))
        self.assertTrue(any(str(self.dst/self.show.name) in x.text() for x in view.findChildren(QLabel)))
        self.assertFalse(self.dst.exists())
