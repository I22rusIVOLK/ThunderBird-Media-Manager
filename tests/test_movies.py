import os,tempfile,unittest
os.environ['QT_QPA_PLATFORM']='offscreen'
from pathlib import Path
from unittest.mock import patch,Mock
from PySide6.QtWidgets import QApplication,QTableWidget
from app import Window,Scan,setup
import core,watch,movies,link_ui,qbt

class Movies(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or setup()

    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        base=Path(d.name)
        self.src=base/'Фильмы'
        self.out=base/'JellyfinMedia'/'Фильмы'
        self.tv=base/'Сериалы'
        self.lib=self.out.parent/'Сериалы'
        for p in (self.src,self.tv,self.lib):p.mkdir(parents=True)
        self.cfg=base/'profile'/'settings.json'
        core.save(self.cfg,dict(core.DEFAULT,folders=[dict(src=str(a),dst=str(b),kind=k,on=True)
            for a,b,k in [(self.src,self.out,'Фильмы'),(self.tv,self.lib,'Сериалы')]]))
        self.w=Window(self.cfg)
        self.addCleanup(self.w.close)
        self.srcfile=self.src/'a.mkv'
        self.srcfile.write_bytes(b'film')
        self.card(self.srcfile)
        self.scan()

    def card(self,*paths,kind='Movie'):
        watch.write(self.w.history.path,'animation/8096',dict(time='now',rows=[dict(path=str(p),key=str(n),kind=kind,
            year='2002',name='Тест',genres=['Боевик','Animation']) for n,p in enumerate(paths)]))

    def scan(self,manual=None,hashes=None):
        w=self.w
        worker=Scan(w.data,w.history)
        if manual or hashes:worker.scope=set()
        if manual:worker.movie_paths=manual
        if hashes:
            worker.finished_hashes=hashes
            worker.qb_config=(8080,None,'fake')
        worker.run()
        self.assertFalse(worker.error,worker.error)
        self.assertFalse(worker.result[1])
        w.result,w.review=worker.result,worker.review

    def test_links(self):
        x,=movies.entries(self.w)
        self.assertEqual(x.category,'Мультфильмы')
        self.assertFalse(x.new)
        p=movies.prepare(x,self.w.data,[])
        self.assertFalse(x.dst.exists())
        db=link_ui.journal(self.w)
        self.assertEqual(db.apply([p])[0][0],'Создано')
        self.assertTrue(os.path.samefile(x.src,x.dst))
        self.assertEqual(movies.entries(self.w)[0].note,'В журнале')
        self.assertEqual(db.undo([db.records()[0]['id']])[0][0],'Отменено')
        self.assertFalse(x.dst.exists())
        self.assertEqual(x.src.read_bytes(),b'film')

    def test_changed(self):
        x,=movies.entries(self.w)
        p=movies.prepare(x,self.w.data,[])
        x.src.write_bytes(b'changed')
        self.assertEqual(link_ui.journal(self.w).apply([p])[0][0],'Пропуск')
        self.assertFalse(x.dst.exists())

    def test_conflict(self):
        b=self.src/'b.mkv'
        b.write_bytes(b'b')
        self.card(b,self.srcfile)
        self.scan()
        self.assertEqual([x.note for x in movies.entries(self.w)],['Возможный дубль']*2)

    def test_manual(self):
        b=self.src/'b.mkv'
        b.write_bytes(b'b')
        with patch('os.scandir',side_effect=AssertionError):
            self.scan([b])
            x,y=movies.entries(self.w)
            self.assertTrue(x.new)
            self.assertFalse(y.new)
            self.assertTrue(x.note)
            self.w.navigate(9)
            self.assertEqual(self.w.centralWidget().findChild(QTableWidget).rowCount(),2)
            again=Window(self.cfg)
            self.addCleanup(again.close)
            self.assertTrue(again.from_cache)
            self.assertEqual(len(movies.entries(again)),2)

    def test_qbt(self):
        h='1'*40
        b=self.src/'b.mkv'
        b.write_bytes(b'b')
        c=Mock()
        t=dict(hash=h,name=b.name,content_path=str(b),save_path=str(self.src),progress=1,state='stalledUP',amount_left=0)
        c.get.side_effect=lambda r:[t] if r=='torrents/info' else [dict(name=b.name,priority=1,progress=1,size=1)]
        with patch.object(qbt,'Client',return_value=c),patch('os.scandir',side_effect=AssertionError):
            self.scan(hashes={h})
            self.assertEqual([e.src for e in movies.entries(self.w) if e.new],[b])
            t.update(content_path=str(self.srcfile),progress=.99,state='downloading')
            with self.assertRaises(ValueError):movies.prepare(movies.entries(self.w)[1],self.w.data,movies.active((8080,None,'fake')))

    def test_series(self):
        p=self.tv/'Show.S01E01.mkv'
        p.write_bytes(b'tv')
        show=self.lib/'Show (2000)'
        dst=show/'Season 01'/'Show (2000) S01E01.mkv'
        dst.parent.mkdir(parents=True)
        os.link(p,dst)
        self.card(show,kind='Series')
        self.scan()
        x,=[x for x in movies.entries(self.w) if x.category==movies.SHOW]
        plan=movies.prepare(x,self.w.data,[])
        self.assertEqual(link_ui.journal(self.w).apply([plan])[0][0],'Создано')
        self.assertTrue(os.path.samefile(p,x.dst))
        self.assertTrue(dst.exists())

    def test_selected_folder_only(self):
        folder=self.tv/'New'
        folder.mkdir()
        (folder/'New.S01E01.mkv').write_bytes(b'episode')
        worker=Scan(self.w.data,self.w.history)
        worker.scope=set()
        worker.directories=[folder]
        original=os.scandir
        calls=[]
        def checked(p):
            calls.append(p)
            return original(p)
        with patch('os.scandir',checked):worker.run()
        self.assertFalse(worker.error,worker.error)
        self.assertEqual(len(worker.review.items),1)
        self.assertEqual(len(calls),1)
        self.assertEqual(len(movies.entries(self.w)),1)

    def test_import_stop_and_undo(self):
        import movies_ui
        from PySide6.QtWidgets import QProgressBar
        from PySide6.QtCore import QTimer
        import threading
        first=movies.entries(self.w)[0]
        from dataclasses import replace
        src=self.src/'b.mkv'
        src.write_bytes(b'other')
        second=replace(first,src=src,uid=movies.stamp(src)[:2],relative=Path('Other/Other.mkv'))
        plans=[movies.prepare(e,self.w.data,[]) for e in (first,second)]
        journal=link_ui.journal(self.w)
        latch=threading.Event()
        seen=[]
        def execute(job):
            def progress(i):
                job.completed.emit(i)
                if i==1:latch.wait(3)
            return journal.apply(plans,stop=job.isInterruptionRequested,progress=progress)
        def cancel():
            dlg=self.app.activeModalWidget()
            bar=dlg.findChild(QProgressBar) if dlg else None
            if bar and bar.value()==1:
                seen.append(bar.value())
                dlg.reject()
                latch.set()
            elif dlg:QTimer.singleShot(10,cancel)
        QTimer.singleShot(10,cancel)
        results=movies_ui.task(self.w,'Импорт',execute,total=2)
        self.assertEqual(seen,[1])
        self.assertEqual(len(results),1)
        self.assertTrue(os.path.samefile(first.src,first.dst))
        self.assertFalse(second.dst.exists())
        rec=journal.records()
        self.assertEqual(len(rec),1)
        journal.undo([rec[0]['id']])
        self.assertFalse(first.dst.exists())
        self.assertEqual(first.src.read_bytes(),b'film')

    def test_preview_sections(self):
        import movies_ui,versions
        from dataclasses import replace
        from PySide6.QtWidgets import QDialog,QCheckBox,QComboBox,QTabWidget
        e=movies.entries(self.w)[0]
        src=self.src/'second.mkv'
        src.write_bytes(b'second')
        movie=replace(e,src=src,uid=movies.stamp(src)[:2],category=movies.FILM,root=self.out)
        rows=[e,movie,replace(e,note=versions.SKIP),replace(e,category='',note='Нет совпадения пути')]
        original=QDialog.exec
        def choose(dlg):
            if 'Предпросмотр' not in dlg.windowTitle():return original(dlg)
            tabs=dlg.findChild(QTabWidget)
            cb=dlg.findChild(QCheckBox)
            self.assertEqual(tabs.tabText(0),'Готово · 2')
            self.assertEqual(tabs.tabText(1),'Пропуск · 2')
            for reason in (versions.SKIP,'Нет совпадения пути'):
                self.assertIn(reason+' · 1',tabs.widget(1).toPlainText())
            cb.setChecked(True)
            dlg.findChild(QComboBox).setCurrentText(movies.FILM)
            self.assertFalse(cb.isChecked())
            self.assertEqual(tabs.tabText(0),'Готово · 1')
            self.assertEqual(tabs.tabText(1),'Пропуск · 0')
            cb.setChecked(True)
            return 1
        with patch.object(QDialog,'exec',choose),patch('movies_ui.QMessageBox.information'):
            movies_ui.preview(self.w,rows)
        self.assertTrue(os.path.samefile(movie.src,movie.dst))
        self.assertFalse(e.dst.exists())

    def test_preview_cancel(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QPlainTextEdit
        import movies_ui
        seen=[]
        def cancel():
            dlg=self.app.activeModalWidget()
            if dlg and 'Предпросмотр' in dlg.windowTitle():
                seen.append(dlg.findChild(QPlainTextEdit,'readyPaths').toPlainText())
                dlg.reject()
            else:QTimer.singleShot(20,cancel)
        QTimer.singleShot(20,cancel)
        movies_ui.preview(self.w,movies.entries(self.w))
        self.assertIn('Мультфильмы',seen[0])
        self.assertFalse(self.out.exists())
        self.assertFalse(link_ui.journal(self.w).records())

    def test_colon_link(self):
        title='300 спартанцев: Расцвет империи'
        watch.write(self.w.history.path,'animation/8096',dict(rows=[dict(name=title,year='2014',genres=['Боевик'],key='1',kind='Movie',path=str(self.srcfile))]))
        x,=movies.entries(self.w)
        self.assertEqual(x.title,title+' (2014)')
        self.assertEqual(x.dst.name,'300 спартанцев - Расцвет империи (2014).mkv')
        self.assertEqual(x.note,'')
        self.assertEqual(link_ui.journal(self.w).apply([movies.prepare(x,self.w.data,[])])[0][0],'Создано')
        self.assertTrue(os.path.samefile(x.src,x.dst))

    def test_sanitized_collision(self):
        b=self.src/'b.mp4'
        b.write_bytes(b'film2')
        self.scan()
        watch.write(self.w.history.path,'animation/8096',dict(rows=[dict(name=name,year='2014',genres=['Боевик'],key=str(p),kind='Movie',path=str(p)) for p,name in [(self.srcfile,'А: Б'),(b,'А - Б')]]))
        self.assertEqual([x.note for x in movies.entries(self.w)],['Возможный дубль']*2)
        for t in ['../Escape (2010)','??? (2020)','C:/escape (2012)']:
            self.assertFalse(movies.link_title(t))

    def test_movie_counts(self):
        from PySide6.QtWidgets import QComboBox,QLabel
        b=self.src/'b.mp4'
        b.write_bytes(b'film2')
        self.scan()
        self.w.navigate(9)
        page=self.w.centralWidget()
        reasons=page.findChild(QComboBox,'movieReasons')
        self.assertGreater(reasons.findData('Нет совпадения пути'),0)
        reasons.setCurrentIndex(1)
        self.assertEqual(page.findChild(QTableWidget).rowCount(),1)
        reasons.setCurrentIndex(0)
        filters=next(c for c in page.findChildren(QComboBox) if c.findText('Мультфильмы')>=0)
        filters.setCurrentText('Мультфильмы')
        self.assertTrue(any('Показано · 1     Из них уточнить · 0' in x.text() for x in page.findChildren(QLabel)))
