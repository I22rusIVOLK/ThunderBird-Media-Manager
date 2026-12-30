import os,tempfile,unittest
os.environ['QT_QPA_PLATFORM']='offscreen'
from pathlib import Path
from unittest.mock import patch,Mock
from PySide6.QtWidgets import QApplication,QTableWidget,QPushButton,QSpinBox,QComboBox
from app import Window,Scan,setup
import core,watch,movies,versions,link_ui,movies_ui

class Versions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or setup()

    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        base=Path(d.name)
        self.src=base/'Фильмы'
        self.out=base/'JellyfinMedia'/'Фильмы'
        self.src.mkdir()
        self.cfg=base/'profile'/'settings.json'
        core.save(self.cfg,dict(core.DEFAULT,folders=[dict(src=str(self.src),dst=str(self.out),kind='Фильмы',on=True)]))
        self.w=w=Window(self.cfg)
        self.addCleanup(w.close)
        cards=[]
        for i in range(4):
            path=self.src/f'original{i}.mkv'
            path.write_bytes(bytes([i])*100)
            cards.append(dict(name=['Железный человек','Доктор Стрэндж'][i//2],year=['2008','2016'][i//2],
                path=str(path),key=str(i),kind='Movie',id=str(i),genres=['Боевик']))
        watch.write(w.history.path,'animation/8096',dict(rows=cards))
        job=Scan(w.data,w.history)
        job.run()
        w.review,w.result=job.review,job.result
        self.rows=movies.entries(w,raw=True)
        self.a,self.b=versions.groups(self.rows).values()
        self.stats={e.key:dict(video=rate,total=15000000-rate,seconds=7000,bytes=5300000000,codec='h264',resolution='1920×1080',
                  audio=['rus ac3 6'],origin='Jellyfin') for e,rate in zip(self.rows,[4100000,8600000,5200000,5200000])}
        watch.write(w.history.path,'movieStats/8096',self.stats)

    def test_select(self):
        self.assertEqual(versions.best(self.a,self.stats,'video'),self.a[1])
        self.assertEqual(versions.best(self.a,self.stats,'total'),self.a[0])
        self.assertIsNone(versions.best(self.b,self.stats,'video'))
        self.stats.pop(self.a[0].key)
        self.assertIsNone(versions.best(self.a,self.stats,'video'))

    def test_mapped(self):
        api=Mock()
        x,y=self.a
        api.get.return_value=dict(Items=[dict(Id=x.server_id,Path=str(x.src),MediaSources=[
            dict(Path=str(y.src),Bitrate=333),dict(Path=str(x.src),Bitrate=7000000,MediaStreams=[
            dict(Type='Video',BitRate=5000000),dict(Type='Audio',Language='rus',Title='Дубляж')])])])
        data=versions.fetch(api,self.a,Mock(isInterruptionRequested=lambda:False))
        self.assertEqual(list(data),[x.key])
        self.assertEqual(data[x.key]['total'],7000000)
        self.assertEqual(data[x.key]['video'],5000000)
        self.assertIn('Дубляж',data[x.key]['audio'][0])

    def click(self,name):
        b=next(b for b in self.w.centralWidget().findChildren(QPushButton) if b.text().startswith(name))
        self.assertTrue(b.isEnabled(),name)
        b.click()

    def test_bulk(self):
        w=self.w
        with patch('os.scandir',side_effect=AssertionError),patch('linkops.stamp',side_effect=AssertionError):
            w.navigate(10)
            w.centralWidget().findChild(QSpinBox).setValue(8000)
            self.assertEqual(w.centralWidget().findChild(QTableWidget).rowCount(),2)
            self.click('Выбрать максимум')
            with patch('versions_ui.preview') as preview:
                self.click('Предпросмотр')
                picked=preview.call_args.args[1]
        self.assertEqual([x.src for x in picked],[self.a[1].src])
        saved=movies.entries(w)
        self.assertEqual([x.src for x in saved if not x.note],[self.a[1].src])
        plan=movies.prepare(picked[0],w.data,[])
        db=link_ui.journal(w)
        self.assertEqual(db.apply([plan])[0][0],'Создано')
        self.assertTrue(os.path.samefile(plan.dst,self.a[1].src))
        self.assertFalse(os.path.samefile(plan.dst,self.a[0].src))
        self.assertTrue(all(x.src.is_file() for x in saved))
        notes={x.src:x.note for x in movies.entries(w)}
        self.assertEqual(notes[self.a[0].src],versions.SKIP)
        self.assertEqual(notes[self.a[1].src],'В журнале')
        self.assertEqual(db.undo([db.records()[0]['id']])[0][0],'Отменено')

    def test_explicit(self):
        choices={versions.key(self.a):[self.a[0].key]}
        watch.write(self.w.history.path,'movieChoices',choices)
        self.w.navigate(10)
        self.w.centralWidget().findChild(QTableWidget).selectRow(0)
        self.click('Сбросить')
        self.assertFalse(watch.read(self.w.history.path,'movieChoices',{}))

    def test_multi(self):
        self.w.navigate(10)
        self.click('Оставить все версии')
        picked=[x for x in movies.entries(self.w) if not x.note]
        self.assertEqual(len(picked),2)
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QCheckBox,QMessageBox
        def confirm():
            dlg=self.app.activeModalWidget()
            if dlg and 'Предпросмотр' in dlg.windowTitle():
                dlg.findChild(QCheckBox).setChecked(True)
                dlg.accept()
            else:QTimer.singleShot(10,confirm)
        QTimer.singleShot(10,confirm)
        with patch.object(QMessageBox,'information'):
            movies_ui.preview(self.w,picked)
        for e in picked:self.assertTrue(os.path.samefile(e.src,e.dst))
