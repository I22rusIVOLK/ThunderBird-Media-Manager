import os,sqlite3,tempfile,unittest,zipfile
os.environ['QT_QPA_PLATFORM']='offscreen'
from pathlib import Path
from unittest.mock import patch,Mock
from types import SimpleNamespace
from PySide6.QtCore import QSettings
from collection_data import *
from catalog import Show,Snapshot

class Tests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.sh=Show('Test','x','root')

    def test_audio(self):
        item=dict(MediaStreams=[dict(Type='Video',Width=3840),dict(Type='Audio',Language='rus',Title='Неофициальная озвучка'),dict(Type='Audio',Language='ru',Title='Официальный дубляж'),dict(Type='Audio',Language='rus',Title='Дубляж ТВ3')])
        q,tracks,status=media(item)
        self.assertEqual(q,'4K')
        self.assertEqual([t.split(' · ')[0] for t in tracks],['Неофициальная','Официальная','Статус не определён'])
        self.assertEqual(status,'Есть')

    def test_unknown(self):
        self.assertEqual(media({})[2],'Нет данных')
        self.assertEqual(media(dict(MediaStreams=[dict(Type='Audio',Language='eng')]))[2],'Нет русской')
        self.assertEqual(media(dict(MediaStreams=[dict(Type='Audio',Language='und')]))[2],'Нет данных')

    def test_missing(self):
        self.sh.seasons[3]={1,2,3,4}
        self.assertEqual(missing(self.sh,{3:{1,2,3,4,5},4:{1}}),['Нет серий · S03E05','Нет сезона 04 · вышло серий 1'])
        self.assertNotIn(4,self.sh.seasons)

    def test_api(self):
        conn=Mock()
        conn.getresponse.return_value.status=200
        conn.getresponse.return_value.read.side_effect=[b'{"seasons":[{"season_number":0},{"season_number":1}]}',b'{"episodes":[{"episode_number":1,"air_date":"2020-05-01"},{"episode_number":2,"air_date":"2999-01-01"},{"episode_number":3,"air_date":null}]}']
        with patch('http.client.HTTPSConnection',return_value=conn):
            result=fetch_tmdb('12','test-token-123',lambda _:None,lambda:False)
        self.assertEqual(result,{1:{1}})
        self.assertEqual(conn.request.call_args.args[1],'/3/tv/12/season/1')

    def test_backup(self):
        with sqlite3.connect(self.root/'links.sqlite3') as db:
            db.execute('create table links(t)')
            db.execute('insert into links values(1)')
        db.close()
        (self.root/'settings.json').write_text('{}')
        (self.root/'other.txt').write_text('private')
        p=backup(self.root,True)
        with zipfile.ZipFile(p) as z:
            self.assertEqual(set(z.namelist()),{'links.sqlite3','settings.json'})
            z.extractall(self.root/'test')
        with closing(sqlite3.connect(self.root/'test/links.sqlite3')) as db:
            self.assertEqual(db.execute('select * from links').fetchall(),[(1,)])
        self.assertIsNone(backup(self.root,True))

    def test_posters(self):
        w=SimpleNamespace(config=self.root/'settings.json',snapshot=Snapshot(art={'p':b'jpg'}))
        cache_art(w)
        self.assertEqual(poster(w,'p').read_bytes(),b'jpg')

    def test_manual(self):
        self.sh.files={'a':(1,1,1),'b':(1,2,2),'c':(2,1,1)}
        item=dict(MediaStreams=[dict(Type='Audio',Language='rus',Title='ТВ3')])
        self.sh.remote=dict.fromkeys(self.sh.files,item)
        track=media(item)[1][0]
        self.assertEqual(targets(self.sh,'a',track,True),['a','b'])
        ui=QSettings(str(self.root/'layout.ini'),QSettings.IniFormat)
        ui.setValue(track_key('a',track),'Официальная')
        self.assertEqual(annotated(ui,'a',[track]),['Официальная (вручную) · ТВ3'])
        self.assertEqual(annotated(ui,'b',[track]),[track])
