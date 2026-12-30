import os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import exclusions as ex
from linkops import Journal,stamp,Plan

class Markers(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base=Path(tmp.name)
        self.db=Journal(base/'links.sqlite3')
        self.old=base/'Сериалы'/'Тест (2000)'
        self.new=base/'Мультсериалы'/self.old.name
        self.src=base/'src'
        self.src.mkdir()
        self.data={'folders':[dict(kind='Сериалы',src=str(self.src),dst=str(self.old.parent),on=True)]}
        self.marker=self.old/'.ignore'
        self.a=self.old/'Season 01'/'Тест S01E01.mkv'
        self.b=self.new/'Season 01'/self.a.name
        for p in (self.a,self.b):p.parent.mkdir(parents=True)
        s=self.src/'original.mkv'
        s.write_bytes(b'video')
        os.link(s,self.a)
        root=self.new.stat()
        from movies import MediaPlan
        self.results=self.db.apply([MediaPlan(s,self.b,self.new,stamp(s),'S01E01',(root.st_dev,root.st_ino))])
        self.assertEqual(self.results[0][0],'Создано')

    def scan(self):return ex.inspect(self.db,self.data)

    def test_roundtrip(self):
        items=self.scan()
        self.assertEqual(items[0][2],'hide')
        self.assertFalse(self.marker.exists())
        self.assertTrue(ex.change(self.db,items,'hide')[0][1])
        self.assertEqual(self.marker.read_bytes(),b'')
        self.assertFalse((self.new/'.ignore').exists())
        self.assertEqual(self.scan()[0][2],'undo')
        self.assertTrue(self.db.undo([1])[0][0]!='Отменено')
        self.assertTrue(ex.change(self.db,self.scan(),'undo')[0][1])
        self.assertFalse(self.marker.exists())
        self.assertTrue(os.path.samefile(self.a,self.b))
        self.assertEqual(self.db.undo([1])[0][0],'Отменено')

    def test_extra(self):
        (self.a.parent/'extra.mkv').write_bytes(b'extra')
        self.assertEqual(self.scan()[0][2],'skip')
        self.assertFalse(self.marker.exists())

    def test_different(self):
        items=self.scan()
        self.b.unlink()
        self.b.write_bytes(self.a.read_bytes())
        self.assertFalse(ex.change(self.db,items,'hide')[0][1])
        self.assertFalse(self.marker.exists())

    def test_foreign(self):
        items=self.scan()
        self.marker.touch()
        self.assertFalse(ex.change(self.db,items,'hide')[0][1])
        self.assertEqual(self.scan()[0][2],'skip')
        self.assertTrue(self.marker.exists())

    def test_changed(self):
        ex.automatic(self.db,self.data,self.results)
        items=self.scan()
        self.assertEqual(items[0][2],'undo')
        self.marker.write_bytes(b'custom')
        self.assertFalse(ex.change(self.db,items,'undo')[0][1])
        self.assertEqual(self.marker.read_bytes(),b'custom')

    def test_unrelated(self):
        with patch('os.listdir',side_effect=AssertionError):
            self.assertFalse(ex.automatic(self.db,self.data,[('Создано',str(self.a),'')]))
            self.assertFalse(ex.inspect(self.db,self.data,only=set()))

    def test_redirect(self):
        self.b.unlink()
        try:self.b.symlink_to(self.a)
        except OSError:self.skipTest('No symlink support')
        self.assertEqual(self.scan()[0][2],'skip')
