import os,json,threading,tempfile,unittest
os.environ['QT_QPA_PLATFORM']='offscreen'
from pathlib import Path
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler,HTTPServer
from urllib.parse import urlsplit,parse_qs
from app import Window,QApplication,setup
from PySide6.QtWidgets import QListWidget,QTreeWidget,QDialog,QComboBox
from PySide6.QtTest import QTest
from PySide6.QtCore import QTimer
from core import DEFAULT,validate
from review import Review
from catalog import build,Client,Snapshot,norm
import library_ui

class Catalog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or setup()

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.src=self.root/'TV'
        self.lib=self.root/'Jellyfin'
        self.show=self.lib/'The Mentalist (2008)'
        self.folder=self.src/self.show.name
        self.folder.mkdir(parents=True)
        self.dest=self.show/'Season 03'
        self.dest.mkdir(parents=True)
        self.data=dict(DEFAULT,folders=[dict(src=str(self.src),dst=str(self.lib),kind='Сериалы',on=True)])
        for n in ('S03E01','S03E03-E04'):
            f=self.folder/(n+'.mkv')
            f.write_bytes(b'video')
            os.link(f,self.dest/f.name)
        self.r=Review()
        self.result=self.r.scan(self.data)

    def test_ranges(self):
        sh,=build(self.r)
        self.assertEqual(sh.seasons[3],{1,3,4})
        self.assertEqual(sh.gaps,['S03E02'])
        self.assertEqual(len(sh.files),2)
        self.assertFalse(sh.synced)

    def test_other(self):
        s=Snapshot(roots={norm(self.lib)})
        s.episodes[norm(self.dest/'S03E03-E04.mkv')]=dict(IndexNumber=3,ParentIndexNumber=3)
        s.episodes[norm(self.dest/'S03E05.mkv')]={}
        sh,=build(self.r,s)
        self.assertEqual(len(sh.issues),3)

    @patch('library_ui.vault.read',return_value='')
    @patch('library_ui.vault.save')
    def test_api(self,save,read):
        outer=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*a):pass
            def do_GET(self):
                if 'Token="test-pass"' not in self.headers.get('Authorization',''):
                    self.send_error(401)
                    return
                u=urlsplit(self.path)
                if u.path=='/Items':
                    q=parse_qs(u.query)
                    if q['IncludeItemTypes']==['Series']:
                        rows=[dict(Id='ab12',Name='Менталист',Path=str(outer.show),ImageTags={'Primary':'abc'})]
                    else:
                        rows=[dict(Id='1',IndexNumber=1,ParentIndexNumber=3,Path=str(outer.dest/'S03E01.mkv')),dict(Id='2',IndexNumber=3,IndexNumberEnd=4,ParentIndexNumber=3,Path=str(outer.dest/'S03E03-E04.mkv'))]
                    i=int(q['StartIndex'][0])
                    data=json.dumps(dict(Items=rows[i:i+1],TotalRecordCount=len(rows))).encode()
                elif u.path=='/Items/ab12/Images/Primary':data=(Path(__file__).resolve().parents[1] / 'assets' / 'bird.png').read_bytes()
                else:self.send_error(404);return
                self.send_response(200)
                self.end_headers()
                self.wfile.write(data)
        with HTTPServer(('127.0.0.1',0),Handler) as server:
            t=threading.Thread(target=server.serve_forever,daemon=True)
            t.start()
            try:
                with self.assertRaisesRegex(ValueError,'401'):
                    Client('bad-test',server.server_port).read([self.lib],lambda s:None,lambda:False)
                w=Window(self.root/'settings.json')
                w.review=self.r
                d=library_ui.Connect(w)
                d.port.setValue(server.server_port)
                self.assertFalse(d.remember.isChecked())
                d.remember.setChecked(True)
                d.secret.setText('test-pass')
                d.begin()
                for _ in range(300):
                    if not d.worker:break
                    QTest.qWait(20)
                self.assertIsNone(d.worker)
                self.assertEqual(d.result(),QDialog.Accepted)
                save.assert_called_once_with(server.server_port,"test-pass")
                sh,=build(self.r,w.snapshot)
                self.assertEqual(sh.name,'Менталист')
                self.assertEqual(sh.issues,[])
                self.assertTrue(sh.art)
                self.assertTrue(d.secret.text()=='')
                self.assertFalse(library_ui.cover(sh).isNull())
                w.close()
                self.assertNotIn('test-pass',(self.root/'layout.ini').read_text())
            finally:server.shutdown()

    def test_single(self):
        self.data['folders'][0].update(src=str(self.folder),single=True)
        (self.folder/'S03E08.mkv').touch()
        r=Review()
        r.scan(validate(self.data))
        self.assertEqual({e.title for e in r.items},{self.show.name})
        self.assertEqual(len(build(r)),1)

    def test_gui(self):
        w=Window(self.root/'settings.json')
        w.data=self.data
        w.result=self.result
        w.review=self.r
        w.navigate(5)
        w.show()
        self.app.processEvents()
        grid=w.centralWidget().findChild(QListWidget)
        self.assertEqual(grid.count(),1)
        def select():self.app.activeModalWidget().accept()
        QTimer.singleShot(20,select)
        grid.itemClicked.emit(grid.item(0))
        self.assertEqual(w.page,4)
        self.assertEqual(len(w.scope),2)
        self.assertEqual(w.centralWidget().findChild(QTreeWidget).topLevelItemCount(),1)
        w.close()

    def test_mode(self):
        w=Window(self.root/'settings.json')
        self.assertFalse(w.timer.isActive())
        w.navigate(3)
        w.centralWidget().findChild(QComboBox).setCurrentIndex(1)
        self.assertEqual(w.timer.interval(),900000)
        w.data=self.data
        w.navigate(5)
        with patch.object(w,'start') as start:
            w.automatic()
            start.assert_not_called()
            w.ui.setValue('diskWatch',True)
            w.ui.setValue('discover',True)
            w.automatic(True)
            start.assert_called_once()
        w.close()

    def test_choose_inside(self):
        w=Window(self.root/'settings.json')
        w.data=self.data
        with patch('library_ui.QFileDialog.getExistingDirectory',return_value=str(self.folder)),patch.object(w,'start') as st:
            library_ui.choose(w)
            st.assert_called_once()
            self.assertEqual(w.folder_scope,self.folder)
            self.assertEqual(len(w.data['folders']),1)
        w.close()

    def test_saved_port(self):
        w=Window(self.root/'settings.json')
        keys={8096:'fake-key'}
        with patch('vault.read',side_effect=lambda p:keys.get(p,'')),patch('vault.forget',side_effect=keys.pop):
            d=library_ui.Connect(w)
            self.assertTrue(d.remember.isChecked())
            self.assertEqual(d.secret.text(),'fake-key')
            d.port.setValue(8111)
            self.assertFalse(d.secret.text())
            d.port.setValue(8096)
            d.remove.click()
            self.assertFalse(keys)
            self.assertFalse(d.secret.text())
            self.assertFalse(d.remember.isChecked())
        w.close()

    def test_menu(self):
        from PySide6.QtWidgets import QLineEdit,QPlainTextEdit
        for widget in (QLineEdit(),QPlainTextEdit()):
            menu=widget.createStandardContextMenu()
            cmds=[a.text().replace('&','').split('\t')[0] for a in menu.actions() if not a.isSeparator()]
            self.assertIn('Вставить',cmds)
            self.assertTrue(all(any('А'<=c<='я' for c in t) for t in cmds),cmds)

    def test_no_save_on_failure_or_cancel(self):
        from unittest.mock import Mock
        w=Window(self.root/'settings.json')
        with patch('vault.read',return_value=''),patch('vault.save') as save,patch('vault.forget') as forget:
            for cancelled in (False,True):
                d=library_ui.Connect(w)
                d.pending='fake-key'
                d.worker=Mock(snapshot=None,error='401')
                d.worker.isInterruptionRequested.return_value=cancelled
                d.finish_fetch()
                self.assertFalse(d.pending)
            save.assert_not_called()
            forget.assert_not_called()
        w.close()

    def test_vault_write(self):
        import vault,ctypes
        def fake(name,types,ptr,flags):
            self.assertEqual(name,'CredWriteW')
            obj=ctypes.cast(ptr,ctypes.POINTER(vault.Credential)).contents
            self.assertEqual(obj.target,vault.target(8096))
            self.assertEqual(ctypes.string_at(obj.blob,obj.size).decode('utf-16-le'),'fake-key')
            self.assertEqual(obj.persist,2)
        with patch('vault.call',side_effect=fake):
            vault.save(8096,'fake-key')
