import os,tempfile,unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock,patch
os.environ['QT_QPA_PLATFORM']='offscreen'
import health

class Health(unittest.TestCase):
    def setUp(self):
        self.api=Mock()
        self.api.get.return_value={'Id':'here'}
        self.job=Mock()
        self.job.isInterruptionRequested.return_value=False
        self.series=dict(Id='1',Name='Пример',Path='E:/TV/Пример (2000)',ProviderIds={'Tmdb':'4'},ProductionYear=2000)
        self.movie=dict(Name='Фильм',Path='E:/M/Фильм (2002).mkv',ProductionYear=2019)
        self.ep=dict(SeriesId='1',ParentIndexNumber=1,IndexNumber=1,Path='E:/TV/1.mkv')
        self.rows={'Series':[self.series],'Movie':[self.movie],'Episode':[self.ep]}
        self.api.items.side_effect=lambda kind,*a,**kw:self.rows[kind]
    def run_report(self,get=None):
        with patch('os.scandir',side_effect=AssertionError),patch('os.stat',side_effect=AssertionError):
            data=health.audit(self.api,{'e:\\tv\\1.mkv':'a','other':'b'},self.job,get,date(2026,1,1))
        return [r[1] for r in data['rows']]
    def test_metadata(self):
        results=self.run_report()
        for x in ('Нет описания','Нет постера','Расходится год','Проверить распознавание'):self.assertIn(x,results)
        self.assertEqual(results.count('Нет в Jellyfin'),1)
    def test_unknown_language(self):
        for lang in ('rus','ru-RU','und',''):
            self.movie['MediaStreams']=[dict(Type='Audio',Language=lang)]
            self.assertNotIn('Нет русского звука',self.run_report())
        self.movie['MediaStreams']=[dict(Type='Audio',Language='eng')]
        self.assertIn('Нет русского звука',self.run_report())
    def test_ranges(self):
        self.ep['IndexNumberEnd']=3
        self.rows['Episode'] += [dict(self.ep,IndexNumber=4,IndexNumberEnd=4,Path='4'),dict(self.ep,ParentIndexNumber=3,Path='3')]
        self.assertNotIn('Пропущены серии',self.run_report())
        self.assertIn('Нет сезона',self.run_report())
        del self.ep['IndexNumberEnd']
        self.assertIn('Пропущены серии',self.run_report())
    def test_duplicate(self):
        self.rows['Episode'] += [self.ep,dict(self.ep,IndexNumber=8,LocationType='Virtual')]
        self.assertNotIn('Возможный дубль',self.run_report())
        self.assertNotIn('Пропущены серии',self.run_report())
        self.rows['Episode'].append(dict(self.ep,Path='copy'))
        self.assertIn('Возможный дубль',self.run_report())
    def test_tmdb(self):
        def get(route):
            if route=='tv/4':return dict(seasons=[dict(season_number=i,episode_count=2,air_date='2025-01-01') for i in [1,2,3]])
            i=int(route[-1])
            return dict(season_number=i,episodes=[dict(season_number=i,episode_number=j,air_date='2025-01-01' if i<3 else '2027-01-02',episode_type='finale') for j in [1,2]])
        result=self.run_report(get)
        self.assertEqual(result.count('Нет сезона'),1)
        self.assertIn('Пропущены серии',result)
    def test_stop(self):
        self.job.isInterruptionRequested.return_value=True
        with self.assertRaises(InterruptedError):self.run_report()
    def test_empty(self):
        self.rows['Episode']=self.rows['Movie']=[]
        with self.assertRaises(ValueError):self.run_report()
    def test_journal(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'links.sqlite3'
            health.Journal(path)
            db=sqlite3.connect(path)
            with db:
                db.executemany('INSERT INTO links(dst,state) VALUES (?,?)',[('E:/A/1.mkv','Создано'),('E:/B/2.mkv','Отменено'),('E:/C/3.mkv','Создано')])
                db.execute('CREATE TABLE routes(folder TEXT, payload TEXT, stage TEXT)')
                db.execute("INSERT INTO routes VALUES ('E:/C','{}','done')")
            db.close()
            self.assertEqual(list(health.journal(path).values()),['E:/A/1.mkv'])
    def test_dialog(self):
        import app,health_ui
        qt=app.QApplication.instance() or app.setup()
        with tempfile.TemporaryDirectory() as tmp:
            w=app.Window(Path(tmp)/'settings.json')
            for mode in (True,False):
                app.QTimer.singleShot(40,lambda:qt.activeModalWidget().reject())
                health_ui.dialog(w,mode)
            w.close()
    def test_about_and_guide(self):
        import app
        qt=app.QApplication.instance() or app.setup()
        with tempfile.TemporaryDirectory() as tmp:
            w=app.Window(Path(tmp)/'settings.json')
            seen=[]
            def inspect():
                dlg=qt.activeModalWidget()
                seen.extend(x.text() for x in dlg.findChildren(app.QLabel))
                dlg.accept()
            app.QTimer.singleShot(40,inspect)
            w.about()
            self.assertIn('Copyright (c) 2026 Alexander "ThunderBird" (I22rusIVOLK)',seen)
            self.assertIn('ChatGPT · OpenAI',seen)
            self.assertIn('вайбкодинга',' '.join(seen))
            with patch.object(app.QDesktopServices,'openUrl',return_value=True) as launch:
                w.guide()
                self.assertTrue(launch.call_args.args[0].toLocalFile().endswith('Guide.html'))
            w.close()
