import os,tempfile,unittest,json,threading
os.environ['QT_QPA_PLATFORM']='offscreen'
from pathlib import Path
from unittest.mock import patch,Mock
from types import SimpleNamespace
from http.server import BaseHTTPRequestHandler,HTTPServer
import qbt,vault
from app import Window,setup,QApplication
from qbt_ui import Settings,config
from PySide6.QtTest import QTest

class TorrentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or setup()

    def setUp(self):
        self.t=dict(name='Крёстный отец Гарлема',hash='b'*40,progress=1,state='stalledUP',amount_left=0,
            save_path='E:/Сериалы',content_path='E:/Сериалы/Гарлем')
        self.f=dict(name='Гарлем/S01E01.mkv',progress=1,priority=1,size=123)
        self.rows=[SimpleNamespace(src='e:/СЕРИАЛЫ',rel=Path('Гарлем/s01e01.mkv'),observed=(1,2,123),group='g')]
        self.groups={'g':self.rows}

    def status(self,files=None,torrents=None):
        c=Mock()
        c.get.side_effect=lambda route:torrents or [self.t] if route=='torrents/info' else files or [self.f]
        return qbt.snapshot(c,self.groups,lambda:False)[0]['g']

    def test_exact(self):
        self.assertTrue(self.status().ready)
        self.t['state']='stoppedUP'
        self.assertTrue(self.status().ready)

    def test_incomplete(self):
        self.t.update(progress=.375,state='downloading',amount_left=500)
        status=self.status([self.f,dict(self.f,name='Гарлем/S01E02.mkv',progress=.2)])
        self.assertFalse(status.ready)
        self.assertIn('37,5%',status.text)
        self.assertIn('1 из 2',status.detail)

    def test_wrong_state(self):
        for state in ['checkingUP','stoppedDL','moving','error','unknown','missingFiles']:
            self.t.update(state=state)
            self.assertFalse(self.status().ready)

    def test_duplicate_or_wrong(self):
        self.assertFalse(self.status(torrents=[self.t,dict(self.t,hash='c'*40)]).ready)
        for override in [dict(size=124),dict(name='Другая/S01E01.mkv'),dict(priority=0),dict(progress=.99999)]:
            self.assertFalse(self.status([dict(self.f,**override)]).ready)

    def test_no_server(self):
        r=SimpleNamespace()
        with patch('qbt.groups',return_value=self.groups),patch('qbt.read',side_effect=OSError('secret')):
            qbt.check(r,(8080,'a','secret'),lambda:False)
        self.assertNotIn('secret',r.qb_error)
        self.assertFalse(qbt.allowed(r,self.rows))
        self.assertTrue(qbt.allowed(SimpleNamespace(),self.rows))

    def test_http(self):
        logs=[]
        data=[self.t],[self.f]
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                logs.append((self.path,self.headers.get('Cookie')))
                self.rfile.read(int(self.headers['Content-Length']))
                self.send_response(200)
                self.send_header('Set-Cookie','QBT_SID_8080=xyz; path=/; HttpOnly')
                self.end_headers()
                self.wfile.write(b'Ok.')
            def do_GET(self):
                logs.append((self.path,self.headers.get('Cookie')))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(data[0 if self.path.endswith('/info') else 1]).encode())
        with HTTPServer(('127.0.0.1',0),Handler) as server:
            th=threading.Thread(target=server.serve_forever,daemon=True)
            th.start()
            try:
                status,count=qbt.read((server.server_port,'admin','fake'),self.groups,lambda:False)
                self.assertTrue(status['g'].ready)
                self.assertEqual(count,1)
            finally:server.shutdown();th.join()
        self.assertEqual(len(logs),4)
        self.assertTrue(all(x[1]=='QBT_SID_8080=xyz' for x in logs[1:]))
        self.assertTrue(logs[-1][0].endswith('/logout'))

    def test_settings(self):
        self.assertNotEqual(vault.target(8080),vault.target(8080,'qBittorrent'))
        with tempfile.TemporaryDirectory() as tmp:
            w=Window(Path(tmp)/'settings.json')
            self.assertIsNone(config(w))
            dlg=Settings(w)
            dlg.password.setText('test-secret')
            with patch('qbt.read',return_value=({},5)):
                dlg.begin()
                for _ in range(120):
                    QTest.qWait(10)
                    if dlg.job is None:break
            dlg.commit()
            self.assertEqual(config(w),(8080,'admin','test-secret'))
            w.ui.sync()
            self.assertNotIn('test-secret',(Path(tmp)/'layout.ini').read_text())
            w.close()

    def test_api_key(self):
        requests=[]
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_GET(self):
                requests.append((self.path,self.headers.get('Authorization')))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'[]')
            def do_POST(self):
                requests.append(('unexpected',None))
                self.send_error(400)
        with HTTPServer(('127.0.0.1',0),Handler) as server:
            th=threading.Thread(target=server.serve_forever,daemon=True)
            th.start()
            try:
                key='qbt_'+'z'*28
                self.assertEqual(qbt.read((server.server_port,None,key),{},lambda:False),({},0))
                self.assertEqual(requests,[('/api/v2/torrents/info','Bearer '+key)])
            finally:server.shutdown();th.join()

    def test_diagnostics(self):
        c=qbt.Client(8080,None,'qbt_'+'a'*28)
        with patch('http.client.HTTPConnection') as conn:
            net=conn.return_value
            for error,expected in [(TimeoutError('secret'),'10 секунд'),(ConnectionRefusedError('secret'),'8080')]:
                net.request.side_effect=error
                with self.assertRaises(qbt.ApiError) as err:c.get('torrents/info')
                self.assertIn(expected,str(err.exception))
                self.assertNotIn('secret',str(err.exception))
            net.request.side_effect=None
            res=net.getresponse.return_value
            for status in (401,403,404,415,500):
                res.status=status
                with self.assertRaisesRegex(qbt.ApiError,'HTTP '+str(status)):c.get('torrents/info')
            res.status=200
            res.read.return_value=b'<html>secret'
            with self.assertRaisesRegex(qbt.ApiError,'HTML'):c.get('torrents/info')

    def test_key_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            w=Window(Path(tmp)/'settings.json')
            dlg=Settings(w)
            dlg.keymode.setChecked(True)
            key='qbt_'+'z'*28
            dlg.password.setText(key)
            with patch('qbt.read',return_value=({},322)):
                dlg.begin()
                for _ in range(120):
                    QTest.qWait(10)
                    if dlg.job is None:break
            self.assertIn('322',dlg.note.text())
            dlg.commit()
            self.assertEqual(config(w),(8080,None,key))
            w.ui.sync()
            self.assertNotIn(key,(Path(tmp)/'layout.ini').read_text())
            w.close()
