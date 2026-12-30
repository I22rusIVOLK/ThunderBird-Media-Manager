import os
os.environ['QT_QPA_PLATFORM']='offscreen'
import tempfile
import unittest
from pathlib import Path
import json
from app import setup,Window,QApplication
from diagnostics import peers,source,report,render,write_reports,probe,binary
from review import Review,CONFLICT
from core import DEFAULT
from inspect_ui import Comparison
from PySide6.QtTest import QTest
import shutil
import subprocess


class DiagnosticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or setup()

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.src=self.root/'Видео'
        self.dst=self.root/'Jellyfin'
        self.data=dict(DEFAULT,folders=[dict(src=str(self.src),dst=str(self.dst),kind='Сериалы',on=True)])
        self.paths=[self.src/'Тест (2025)'/x for x in ('S02E02.mkv','S02E02.HD.mp4')]
        self.paths.append(self.dst/'Тест (2025)'/'Season 02'/'S02E01-E02.mkv')
        for p in self.paths:
            p.parent.mkdir(parents=True,exist_ok=True)
            p.touch()
        self.review=Review()
        self.review.scan(self.data)
        self.e=self.review.items[0]

    def test_conflict(self):
        self.assertEqual(self.e.state,CONFLICT)
        result=peers(self.review,self.e)
        self.assertEqual({p for p,r in result},set(map(str,self.paths))-{source(self.e)})
        self.assertTrue(all('S02E02' in r for p,r in result))
        self.e.number='S02E04'
        self.review.refresh()
        self.assertFalse(peers(self.review,self.e))

    def test_reports(self):
        data=report(self.review,[self.e],'Тест',['<script>test</script>'])
        js,html=write_reports(self.root,data)
        self.assertEqual(json.loads(js.read_text(encoding='utf8')),data)
        self.assertEqual(len(data['items'][0]['conflicts']),2)
        self.assertNotIn('<script>test</script>',html.read_text(encoding='utf8'))
        self.assertIsNone(data['items'][0]['media'])

    def test_missing(self):
        self.assertIn('error',probe('unused',str(self.root/'gone.mp4')))

    @unittest.skipUnless(binary() and shutil.which('ffmpeg'),'requires ffmpeg and ffprobe')
    def test_media(self):
        for p,size in zip(self.paths,['320x180','640x360','480x270']):
            subprocess.run(['ffmpeg','-loglevel','error','-y','-f','lavfi','-i','color=c=blue:s='+size+':r=10:d=2','-f','lavfi','-i','anullsrc=r=44100:cl=stereo:d=2','-metadata:s:a:0','language=rus','-c:a','aac','-c:v','mpeg4',str(p)],check=True)
        w=Window(self.root/'settings.json')
        dlg=Comparison(w,self.review,{str(p):'проверка' for p in self.paths})
        dlg.show()
        dlg.scan()
        for i in range(500):
            QTest.qWait(20)
            if not dlg.reader.isRunning():break
        dlg.reader.wait()
        self.app.processEvents()
        self.assertEqual([self.review.media[str(p)]['resolution'] for p in self.paths],['320×180','640×360','480×270'])
        self.assertEqual(self.review.media[str(self.paths[1])]['seconds'],2)
        self.assertIn('640×360',render(report(self.review,[self.e],'Тест',[])))
        data=self.review.media[str(self.paths[1])]
        self.assertGreater(data['bitrate'],0)
        self.assertIn('rus aac 2 кан.',data['audio'][0])
        dlg.close()
        w.close()
