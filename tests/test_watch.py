import os,tempfile,unittest
os.environ['QT_QPA_PLATFORM']='offscreen'
from pathlib import Path
from unittest.mock import patch,Mock
from PySide6.QtWidgets import QApplication,QTableWidget
from app import Window,Scan,setup
from catalog import norm,build,Snapshot
from collection_data import Episodes
import watch,live,core

class WatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or setup()

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base=Path(tmp.name)
        self.w=w=Window(base/'settings.json')
        self.addCleanup(w.close)
        self.src=base/'TV'
        self.dst=base/'Library'
        for title in ('Old','Active'):
            (self.src/title).mkdir(parents=True)
            file=self.src/title/f'{title}.S01E01.mkv'
            file.write_bytes(b'old')
            target=self.dst/(title+' (2000)')
            target.mkdir(parents=True)
            os.link(file,target/(title+' (2000) S01E01.mkv'))
        w.data['folders']=[dict(src=str(self.src),dst=str(self.dst),kind='Сериалы',on=True)]
        self.scan()
        self.shows={s.title.split()[0]:s for s in build(w.review)}
        watch.update(w,self.shows['Old'],2)
        watch.update(w,self.shows['Active'],1)

    def scan(self,scope=None):
        w=self.w
        worker=Scan(w.data,w.history)
        worker.scope=scope
        worker.run()
        self.assertFalse(worker.error,worker.error)
        self.assertFalse(worker.result[1])
        w.result,w.review=worker.result,worker.review

    def test_selective(self):
        p=self.src/'Active'/'Active.S01E02.mkv'
        p.write_bytes(b'new')
        calls=[]
        scan,stat=os.scandir,os.stat
        def read(path):
            calls.append(str(path))
            return scan(path)
        def check(path,*a,**kw):
            if 'Old' in str(path):raise AssertionError(path)
            return stat(path,*a,**kw)
        with patch('os.scandir',read),patch('os.stat',check):
            self.scan(watch.targets(self.w.history.path))
        self.assertEqual(len(self.w.review.items),3)
        self.assertEqual(sum(e.new for e in self.w.review.items),1)
        self.assertEqual(set(calls),{str(self.src/'Active'),str(self.dst/'Active (2000)')})
        self.assertEqual(len(self.w.review.cached),2)

    def test_discovery(self):
        new=self.src/'New'
        new.mkdir()
        (new/'new.mkv').write_bytes(b'ok')
        self.scan({None})
        self.assertEqual(len(self.w.review.items),3)
        self.assertEqual(len(self.w.review.cached),4)

    def test_archive(self):
        sh=self.shows['Old']
        sh.synced=True
        sh.remote=dict.fromkeys(sh.files,{})
        ex=Episodes({1:{1}})
        ex.status='Ended'
        ex.complete=True
        self.assertEqual(watch.decision(sh,ex,{}),'Архив')
        ex.complete=False
        self.assertNotEqual(watch.decision(sh,ex,{}),'Архив')
        ex.status='Returning Series'
        self.assertEqual(watch.decision(sh,ex,{}),'Продолжается')

    def test_sleep(self):
        w=self.w
        w.minutes=1
        w.ui.setValue('qbEnabled',True)
        with patch.object(w,'start') as start,patch('os.scandir',side_effect=AssertionError),patch('qbt.Client') as client:
            w.automatic()
            start.assert_not_called()
            job=live.Poll()
            job.cfg=(8080,None,'fake')
            job.roots=[norm(self.src)]
            client.return_value.get.return_value=[]
            job.run()
            self.assertFalse(job.error)
            client.return_value.get.assert_called_once_with('torrents/info')

    def test_live(self):
        w=self.w
        w.ui.setValue('qbEnabled',True)
        w.monitor.data={str(i):dict(name=f'Show.S0{i}',progress=.35,state='downloading',eta=700,dlspeed=500000) for i in range(1,5)}
        w.navigate(7)
        g=w.centralWidget().findChild(QTableWidget,'liveBoard')
        self.assertEqual(g.rowCount(),4)
        g.setCurrentCell(3,0)
        w.monitor.data['4']['progress']=.523
        w.refresh_live()
        self.assertEqual(g.currentRow(),3)
        self.assertEqual(g.cellWidget(3,2).value(),523)
        self.assertEqual(g.item(3,1).text(),'4')

    def test_confirmed_archive(self):
        w=self.w
        sh=self.shows['Old']
        sh.synced=True
        sh.remote=dict.fromkeys(sh.files,{})
        sh.tmdb='123'
        ex=Episodes({1:{1}})
        ex.status='Ended'
        ex.complete=True
        w.expected['123']=ex
        self.assertEqual(watch.update(w,sh,0)['status'],'Архив')
        self.assertNotIn(norm(self.src/'Old'),watch.targets(w.history.path))
        self.assertIn(norm(self.src/'Old'),watch.targets(w.history.path,sh.path))
        w.monitor.data={'abc':dict(content_path=str(self.src/'Old'/'S02'),progress=.3)}
        watch.update(w,sh)
        self.assertNotIn(norm(self.src/'Old'),watch.targets(w.history.path))
        self.assertIn(norm(self.src/'Old'),watch.targets(w.history.path,sh.path))

    def test_changed_config_requires_manual(self):
        w=self.w
        w.data['extensions']+=' xyz'
        with patch('os.scandir',side_effect=AssertionError):
            job=Scan(w.data,w.history)
            job.scope=watch.targets(w.history.path)
            job.run()
            self.assertIsNone(job.result)
            self.assertIn('ручная проверка',job.error)

    def test_disabled_discovery(self):
        w=self.w
        w.minutes=1
        w.ui.setValue('discover',True)
        with patch.object(w,'start') as start:
            w.automatic(True)
            start.assert_not_called()
            w.ui.setValue('diskWatch',True)
            w.automatic(True)
            start.assert_called_once_with(scheduled=True,discovery=True)

    def test_completion_files_only(self):
        import qbt,completion,inbox
        h='1'*40
        w=self.w
        new=self.src/'Active'/'Active.S02E01.mkv'
        new.write_bytes(b'yes')
        other=self.src/'Active'/'Active.S03E01.mkv'
        other.write_bytes(b'no')
        c=Mock()
        t=dict(hash=h,name='Active.S02',content_path=str(new.parent),save_path=str(self.src),progress=1,state='stalledUP',amount_left=0)
        files=[dict(name='Active/Active.S02E01.mkv',priority=1,progress=1,size=3),
               dict(name='Active/Active.S03E01.mkv',priority=0,progress=0,size=2)]
        c.get.side_effect=lambda r:[t] if r=='torrents/info' else files
        job=Scan(w.data,w.history)
        job.scope=set()
        job.finished_hashes={h}
        job.qb_config=(8080,None,'fake')
        with patch.object(qbt,'Client',return_value=c),patch('os.scandir',side_effect=AssertionError),patch.object(completion,'stamp',wraps=completion.stamp) as stamp:
            job.run()
            self.assertFalse(job.error,job.error)
            stamp.assert_called_once_with(new)
        self.assertEqual(len(job.review.items),3)
        rows=list(inbox.groups(job.review).values())
        self.assertEqual(len(rows),1)
        self.assertTrue(qbt.allowed(job.review,rows[0]))
        self.assertFalse(job.receipts)

    def test_exclusions(self):
        import completion
        h='5'*40
        c=Mock()
        t=dict(hash=h,content_path=str(self.src),save_path=str(self.src),progress=1,state='stalledUP',amount_left=0)
        files=[dict(name=n,priority=1,progress=1,size=1) for n in ('Old/file.mkv','../x.mkv','/abs.mkv','sub/movie.srt','D:/escape.mkv')]
        c.get.side_effect=lambda r:[t] if r=='torrents/info' else files
        self.assertFalse(completion.selected(c,{h},self.w.data,{norm(self.src/'Old')},lambda:False))
        t['state']='checkingUP'
        self.assertFalse(completion.selected(c,{h},self.w.data,set(),lambda:False))

    def test_completion_edge(self):
        from qbt_ui import config
        w=self.w
        w.ui.setValue('qbEnabled',True)
        w.ui.setValue('onFinish',True)
        m=w.monitor
        def poll(progress):
            m.job=Mock(cfg=config(w),auth=False,error='',data={'a':dict(name='Test',progress=progress,amount_left=0,state='uploading')})
            m.done()
            m.dispatch()
        with patch.object(w,'start') as start:
            poll(1)
            start.assert_not_called()
            poll(.8)
            poll(1)
            poll(1)
            start.assert_called_once_with(finished_hashes={'a'})
            w.ui.setValue('onFinish',False)
            poll(.8)
            poll(1)
            start.assert_called_once()

    def test_sort(self):
        names=['Godfather.of.Harlem.2025.S04.WEB','Godfather of Harlem (Season 2)','Godfather.of.Harlem.S01.1080p','Godfather.of.Harlem.S03.WEB']
        self.assertEqual(sorted(range(4),key=lambda i:live.order((i,{'name':names[i]}))),[2,1,3,0])
        self.assertEqual(live.peers(dict(num_seeds=4,num_leechs=8)),'4 / 8')
