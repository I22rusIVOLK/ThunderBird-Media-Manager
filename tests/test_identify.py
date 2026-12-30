import os
os.environ['QT_QPA_PLATFORM']='offscreen'
import unittest,threading,json
from http.server import BaseHTTPRequestHandler,HTTPServer
from pathlib import Path
from unittest.mock import patch
from app import setup,Window,QApplication
from identify import clean,suggest,search
from identify_ui import Wizard
import test_review
from catalog import Client
from review import Review,READY
from linkops import plan,Journal

class IdentifyTests(unittest.TestCase):
    setUp=test_review.PreviewTests.setUp
    make=test_review.PreviewTests.make
    scan=test_review.PreviewTests.scan

    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or setup()

    def wizard(self,folder):
        self.scan()
        w=self.w=Window(self.root/'settings.json')
        w.data=self.data
        w.result=self.result
        w.review=self.review
        w.history.record(w.review,w.data,True)
        self.addCleanup(w.close)
        return Wizard(w,self.src/folder,w.review.items)

    def test_examples(self):
        for text,expected in [('Stranger Things 1-5 LostFilm.TV [1080p]','Stranger Things'),('Джентльмены_2_сезон_1080p_RHS','Джентльмены'),('Pluribus S1','Pluribus'),('1923.S01E01','1923')]:
            self.assertEqual(clean(text),(expected,''))
        self.assertEqual(clean('The.100.2014.S01E01'),('The 100','2014'))

    def test_continuation(self):
        self.make('Гангстерленд - 2 сезон_1080p_RHS/MobLand.S02E01.1080p.RHS.mkv')
        self.make('MobLand (2025)/Season 01/S01E01.mkv',True)
        d=self.wizard('Гангстерленд - 2 сезон_1080p_RHS')
        self.assertEqual(d.name.currentText(),'MobLand (2025)')
        self.assertEqual(d.ready[0].number,'S02E01')

    def test_remakes(self):
        self.make('Avatar/Avatar.S01E01.mkv')
        for year in (2005,2024):self.make(f'Avatar ({year})/Season 02/S02E01.mkv',True)
        d=self.wizard('Avatar')
        self.assertFalse(d.ready)
        d.name.setEditText('Avatar (2005)')
        self.assertEqual(len(d.ready),1)
        d.reject()
        self.assertFalse(self.review.items[0].title)

    def test_number(self):
        self.make('Test (2020)/01.mkv')
        self.make('Test (2020)/Test.S03E23-E24.mkv')
        self.make('Test (2020)/sample.mkv')
        d=self.wizard('Test (2020)')
        d.season.setValue(2)
        self.assertTrue(d.commit())
        self.assertEqual(sorted(e.number for e in d.selected_entries()),['S02E01','S03E23-E24'])
        self.assertFalse(list(self.dst.iterdir()))
        self.scan()
        self.w.history.record(self.review,self.data,True)
        self.assertEqual(sum(e.state==READY for e in self.review.items),2)

    def test_import(self):
        folder='Yellowstone'
        source=self.make(folder+'/Season_1/S1.E1 ∙ Daybreak.mkv')
        source.write_bytes(b'video')
        d=self.wizard(folder)
        self.assertFalse(d.ready)
        d.name.setEditText('Yellowstone (2018)')
        self.assertTrue(d.commit())
        p=plan(d.selected_entries()[0])
        Journal(self.root/'links.sqlite3').apply([p])
        self.assertTrue(os.path.samefile(source,self.dst/'Yellowstone (2018)/Season 01/Yellowstone (2018) S01E01.mkv'))

    def test_remote(self):
        requests=[]
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*a):pass
            def do_POST(self):
                requests.append((self.path,json.loads(self.rfile.read(int(self.headers['Content-Length'])))))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'[{"Name":"Show: Test","ProductionYear":2020},{"Name":"Other"}]')
        with HTTPServer(('127.0.0.1',0),Handler) as server:
            threading.Thread(target=server.handle_request,daemon=True).start()
            self.assertEqual(search(Client('test-pass',server.server_port),'Show'),['Show Test (2020)'])
            self.assertEqual(requests,[('/Items/RemoteSearch/Series',{'SearchInfo':{'Name':'Show'}})])

    def test_scoped_flow(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtTest import QTest
        self.make('New.Show.2022.S01/New.Show.S01E01.mkv')
        self.make('Other.S01/Other.S01E01.mkv')
        w=Window(self.root/'settings.json')
        w.data=self.data
        w.folder_scope=self.src/'New.Show.2022.S01'
        w.show()
        observed=[]
        timer=QTimer(w)
        def dismiss():
            dlg=self.app.activeModalWidget()
            if isinstance(dlg,Wizard):
                observed.append((dlg.name.currentText(),len(dlg.ready)))
                dlg.reject()
            elif dlg:dlg.reject()
        timer.timeout.connect(dismiss)
        timer.start(20)
        w.start()
        for _ in range(150):
            QTest.qWait(20)
            if not w.worker:break
        timer.stop()
        w.close()
        self.assertEqual(observed,[('New Show (2022)',1)])
        self.assertFalse(list(self.dst.iterdir()))

    def test_auto(self):
        from PySide6.QtTest import QTest
        self.make('Silo/Silo.S01E01.mkv')
        d=self.wizard('Silo')
        self.w.ui.setValue('autoSeriesLookup',True)
        with patch('identify_ui.vault.read',return_value='fake-test'),patch('identify_ui.search',return_value=['Silo (2023)']),patch('identify_ui.QInputDialog.getItem',return_value=('Silo (2023)',True)):
            dlg=Wizard(self.w,self.src/'Silo',self.review.items)
            for _ in range(100):
                QTest.qWait(10)
                if not dlg.job:break
            self.assertEqual(dlg.name.currentText(),'Silo (2023)')
            self.assertEqual(len(dlg.ready),1)
            self.assertFalse(list(self.dst.iterdir()))
