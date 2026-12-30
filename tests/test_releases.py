import os,tempfile,unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock,patch
os.environ['QT_QPA_PLATFORM']='offscreen'
import releases as r, watch

class Releases(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.db=Path(d.name)/'history.sqlite3'
        self.job=Mock()
        self.job.isInterruptionRequested.return_value=False
        self.api=Mock()
        self.api.get.return_value=dict(Id='server')
        self.tv=dict(Id='a',Path='TV/Example',Name='Пример',ProviderIds=dict(Tmdb='1'))
        self.eps=[dict(SeriesId='a',Path='TV/one',ParentIndexNumber=1,IndexNumber=1)]
        self.api.items.side_effect=lambda kind,*a,**kw:[self.tv] if kind=='Series' else self.eps
        self.season=dict(season_number=2,episode_count=2,air_date='2026-03-01')
        self.show=dict(status='Returning Series',seasons=[self.season])
        self.details=dict(season_number=2,episodes=[dict(season_number=2,episode_number=n,air_date=f'2026-03-0{n}',episode_type='finale' if n==2 else 'standard') for n in (1,2)])
    def poll(self,day):
        with patch('os.scandir',side_effect=AssertionError):
            r.poll(self.api,lambda route:self.show if route=='tv/1' else self.details,self.db,self.job,day,True)
        return r.notices(self.db,'server')
    def test_baseline(self):
        self.assertFalse(self.poll(date(2026,3,7)))
        self.assertFalse(self.poll(date(2026,3,8)))
    def test_one_notice(self):
        self.assertFalse(self.poll(date(2026,2,1)))
        self.assertFalse(self.poll(date(2026,3,2)))
        self.assertEqual(len(self.poll(date(2026,3,3))),1)
        self.assertEqual(len(self.poll(date(2026,3,5))),1)
        watch.write(self.db,'seenSeason/server',['1/2'])
        self.assertFalse(self.poll(date(2026,3,6))[0][-1])
        self.eps.append(dict(self.eps[0],ParentIndexNumber=2,IndexNumberEnd=2))
        self.assertFalse(self.poll(date(2026,3,7)))
    def test_no_finale(self):
        self.poll(date(2026,2,1))
        for kind in ('mid_season','standard',None):
            self.details['episodes'][-1]['episode_type']=kind
            self.assertFalse(self.poll(date(2026,4,1)))
    def test_mid_season_never_finishes(self):
        self.details['episodes'][-1]['episode_type']='mid_season'
        self.assertIsNone(r.complete(self.season,self.details,date(2026,4,1),True))
    def test_no_partial(self):
        self.poll(date(2026,2,1))
        self.details['episodes'].pop()
        self.assertFalse(self.poll(date(2026,4,1)))
        self.season['episode_count']=1
        self.details['episodes'][0]['episode_type']='finale'
        self.assertFalse(self.poll(date(2026,4,1)))
    def test_no_specials(self):
        self.poll(date(2026,2,1))
        self.season['season_number']=0
        self.assertFalse(self.poll(date(2026,4,1)))
    def test_no_dates(self):
        self.poll(date(2026,2,1))
        self.details['episodes'][0]['air_date']=None
        self.assertFalse(self.poll(date(2026,4,1)))
    def test_no_existing(self):
        self.eps.clear()
        self.assertFalse(self.poll(date(2026,2,1)))
        self.assertFalse(self.poll(date(2026,4,1)))
    def test_archive(self):
        self.poll(date(2026,2,1))
        watch.write(self.db,'rules',dict(test=dict(tmdb='1',status='Архив',mode=0)))
        self.assertFalse(self.poll(date(2026,4,1)))
    def test_ended(self):
        self.show['status']='Ended'
        self.poll(date(2026,2,1))
        self.assertFalse(self.poll(date(2026,4,1)))
    def test_final_run(self):
        self.poll(date(2026,2,1))
        self.show['status']='Ended'
        self.assertTrue(self.poll(date(2026,4,1)))
    def test_collection(self):
        movies=[dict(Id=str(i)*32,Path='movie'+str(i),ProviderIds=dict(Tmdb=str(i))) for i in [1,2]]
        boxes=[]
        def local(kind,*args,**kw):
            if kind=='BoxSet':return boxes
            return movies[:1] if kw.get('parent') else movies
        self.api.items.side_effect=local
        def get(route):
            if route.startswith('movie/'):return dict(belongs_to_collection=dict(id=42))
            return dict(id=42,name='Example',parts=[dict(id=i,title=str(i),release_date='2000-01-01' if i<4 else '2999-01-01') for i in range(1,5)])
        sid,groups=r.sets(self.api,get,self.db,self.job)
        self.assertEqual(groups[0]['missing'],['3'])
        r.publish(self.api,sid,groups,self.job)
        self.assertEqual(self.api.send.call_args.args[1],'Collections')
        boxes.append(dict(Id='a'*32,Name='Example'))
        watch.write(self.db,'approved/server',groups)
        r.maintain(self.api,get,self.db,self.job)
        self.assertEqual(self.api.send.call_args.args[2],{'ids':'2'*32})
        boxes.clear()
        self.api.send.reset_mock()
        r.maintain(self.api,get,self.db,self.job)
        self.api.send.assert_not_called()
    def test_ui(self):
        from app import Window,QApplication,setup,QPushButton
        app=QApplication.instance() or setup()
        w=Window(self.db.parent/'settings.json')
        self.addCleanup(w.close)
        self.assertIsNotNone(w.centralWidget().findChild(QPushButton,'noticeBell'))
        w.navigate(11)
        w.navigate(12)
        w.switch_mode(True)
