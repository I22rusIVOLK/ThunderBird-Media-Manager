from unittest.mock import patch,Mock
import unittest,os
import test_exclusions
import migration as m
import exclusions as ex

class Transfer(unittest.TestCase):
    setUp=test_exclusions.Markers.setUp
    def prepare(self):
        items=ex.inspect(self.db,self.data)
        self.assertTrue(ex.change(self.db,items,'hide')[0][1])
        files=m.inventory(self.db,self.data)[self.old]
        return self.db,self.data,self.old,files,m.preview(self.db,self.data,self.old,files)

    def test_roundtrip(self):
        args=self.prepare()
        self.assertEqual(m.move(*args),1)
        self.assertFalse(self.old.exists())
        self.assertTrue(os.path.samefile(self.b,self.src/'original.mkv'))
        self.assertEqual(m.active(self.db.path)[self.old][1],'done')
        self.assertEqual(self.db.undo([1])[0][0],'Создано')
        self.assertTrue(self.b.exists())
        self.assertEqual(m.restore(*args[:3]),1)
        self.assertTrue(self.marker.exists())
        self.assertTrue(os.path.samefile(self.a,self.b))
        self.assertFalse(m.active(self.db.path))
        self.assertEqual(ex.inspect(self.db,self.data)[0][2],'undo')

    def test_replaced(self):
        args=self.prepare()
        self.b.unlink()
        self.b.write_bytes(b'video')
        with self.assertRaises(ValueError):m.move(*args)
        self.assertTrue(self.a.exists())
        self.assertTrue(self.marker.exists())

    def test_extra(self):
        args=self.prepare()
        (self.a.parent/'extra.srt').write_text('text')
        with self.assertRaises(ValueError):m.move(*args)
        self.assertTrue(self.a.exists())

    def test_missing_source(self):
        args=self.prepare()
        (self.src/'original.mkv').unlink()
        with self.assertRaises(FileNotFoundError):m.move(*args)
        self.assertTrue(self.a.exists())

    def test_recovery(self):
        args=self.prepare()
        with patch('os.rmdir',side_effect=PermissionError):
            with self.assertRaises(ValueError):m.move(*args)
        self.assertEqual(m.active(self.db.path)[self.old][1],'pending')
        self.assertFalse(self.a.exists())
        m.restore(*args[:3])
        self.assertTrue(os.path.samefile(self.a,self.b))

    def test_foreign(self):
        args=self.prepare()
        self.marker.write_bytes(b'private')
        with self.assertRaises(ValueError):m.move(*args)
        self.assertTrue(self.a.exists())

    def test_restore_collision(self):
        args=self.prepare()
        m.move(*args)
        self.a.parent.mkdir(parents=True)
        self.a.write_bytes(b'changed')
        with self.assertRaises(ValueError):m.restore(*args[:3])
        self.assertEqual(self.a.read_bytes(),b'changed')

    def test_api(self):
        api=Mock()
        api.get.return_value=[dict(Locations=[str(p.parent)],ItemId=str(p)) for p in (self.old,self.new)]
        files=m.inventory(self.db,self.data)
        def items(kind,*args,parent,**kw):
            return [{'Path':parent if kind=='Series' else str(m.Path(parent)/self.b.parent.name/self.b.name),'Name':'Тест'}]
        api.items.side_effect=items
        with patch('os.listdir',side_effect=AssertionError):
            self.assertEqual(m.audit(api,files,None,None)[self.old][:4],(True,1,True,1))
        api.items.side_effect=lambda *a,**kw: []
        self.assertFalse(m.audit(api,files,None,None)[self.old][0])

    def test_inventory(self):
        import watch,core,review
        path=self.db.path.parent/'history.sqlite3'
        self.data.update(extensions=core.DEFAULT['extensions'],version=1)
        def scan(scope):
            idx=watch.Inventory(path,self.data,[],scope)
            library=review.Review()
            library.scan(self.data,walk=idx.walk)
            idx.save()
            return library
        scan(None)
        m.move(*self.prepare())
        for scope in (set(),None):
            library=scan(scope)
            self.assertEqual(len(library.library_files),1)
            self.assertEqual(library.items[0].target,str(self.b))
            self.assertEqual(library.items[0].state,review.LINKED)
