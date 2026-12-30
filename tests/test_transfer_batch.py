import os,unittest
from unittest.mock import Mock,patch
from pathlib import Path
import migration as m,review,watch,core,linkops
import test_exclusions

class Batch(unittest.TestCase):
    setUp=test_exclusions.Markers.setUp
    def setup_batch(self):
        self.job=Mock()
        self.job.isInterruptionRequested.return_value=False
        self.more=self.old.parent/'Другой (2019)'
        s=self.src/'extra.mkv'
        s.write_bytes(b'other')
        a=self.more/'Season 01'/'Другой S01E01.mkv'
        a.parent.mkdir(parents=True)
        os.link(s,a)
        b=m.target(self.more)/'Season 01'/a.name
        b.parent.mkdir(parents=True)
        os.link(s,b)
        with m.database(self.db) as db:
            db.execute("INSERT INTO links(src,dst,sig,state) VALUES(?,?,?,'Создано')",(str(s),str(b),str(m.stamp(s))))
        self.files=m.inventory(self.db,self.data)
        self.reports={f:(True,1,True,1,'',[]) for f in self.files}
        self.plans,err=m.prepare_many(self.db,self.data,self.files,self.job)
        self.assertFalse(err)
    def run_batch(self):
        with patch.object(m,'audit',return_value=self.reports):
            return m.execute_many(self.db,self.data,self.plans,self.job,Mock())
    def test_roundtrip(self):
        self.setup_batch()
        self.assertEqual(self.run_batch(),(list(self.files),[]))
        group=m.group(m.active(self.db.path),self.old)
        self.assertEqual(len(group),2)
        plans={f:(p['files'],p) for f,p in group.items()}
        done,errors=m.execute_many(self.db,self.data,plans,self.job,undo=True)
        self.assertEqual(len(done),2)
        self.assertFalse(errors)
        self.assertTrue(os.path.samefile(self.a,self.b))
        self.assertFalse(self.marker.exists())
    def test_legacy(self):
        self.setup_batch()
        m.move(self.db,self.data,self.old,*self.plans.pop(self.old))
        self.run_batch()
        routes=m.active(self.db.path)
        self.assertEqual(list(m.group(routes,self.more)),[self.more])
        self.assertFalse(m.group(routes,self.old))
        self.assertFalse(m.eligible(self.files,self.reports,routes))
    def test_stale(self):
        self.setup_batch()
        self.reports[self.old]=(False,1,True,0,'',[])
        done,errors=self.run_batch()
        self.assertEqual(done,[self.more])
        self.assertEqual(len(errors),1)
        self.assertTrue(self.a.exists())
    def test_cancel(self):
        self.setup_batch()
        self.job.isInterruptionRequested.side_effect=[False,True]
        done,errors=self.run_batch()
        self.assertEqual(len(done),1)
        self.assertEqual(sum(f.exists() for f in self.files),1)
    def test_future(self):
        self.data.update(extensions=core.DEFAULT['extensions'],version=1)
        files=m.inventory(self.db,self.data)[self.old]
        m.move(self.db,self.data,self.old,files,None)
        src=self.src/'Тест'/'S01E02.mkv'
        src.parent.mkdir()
        src.write_bytes(b'content')
        def scan(scope):
            idx=watch.Inventory(self.db.path.parent/'history.sqlite3',self.data,[],scope)
            lib=review.Review()
            lib.scan(self.data,walk=idx.walk)
            idx.save()
            return next(e for e in lib.items if e.rel.name==src.name)
        e=scan(None)
        self.assertEqual(e.state,review.READY)
        p=linkops.plan(e)
        self.assertEqual(p.dst.parent.parent,self.new)
        self.assertEqual(self.db.apply([p])[0][0],'Создано')
        with patch('os.scandir',side_effect=AssertionError):
            self.assertEqual(scan(set()).state,review.LINKED)
        self.assertEqual(scan(None).state,review.LINKED)
        self.assertFalse(self.old.exists())
