from pathlib import Path
import tempfile,unittest,os
from unittest.mock import Mock,patch
import onboarding as o, simple as s,linkops,watch

class Fake:
    port=8096
    def __init__(self):
        self.libs=[]
        self.calls=[]
        self.sid='local'
        self.items=Mock(return_value=[])
    def get(self,route):
        if route=='System/Info':return {'Id':self.sid}
        assert route=='Library/VirtualFolders'
        return list(self.libs)
    def send(self,method,route,params,body=None):
        self.calls.append((method,route,params))
        if route!='Library/VirtualFolders':
            assert method=='POST' and route.endswith('/Refresh')
        elif method=='POST':
            self.libs.append(dict(Name=params['name'],Locations=params['paths'],CollectionType=params['collectionType'],ItemId=str(len(self.libs)+1)))
        elif method=='DELETE':
            self.libs=[l for l in self.libs if l['Name']!=params['name']]
        else:raise AssertionError

class Setup(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home=Path(tmp.name)
        self.base=home/'Коллекция'
        self.db=home/'history.sqlite3'
        self.api=Fake()
        self.job=Mock()
        self.job.isInterruptionRequested.return_value=False
        for item in ['Звезда (2020).mkv','Звезда (2020).mp4','Река (2001)/Season 01/S01E01.mkv','Река (2001)/Season 02/S02E03.mkv']:
            p=self.base/item
            p.parent.mkdir(parents=True,exist_ok=True)
            p.write_bytes(b'original')
        rows=self.rows=s.read_files(self.base,self.job)
        s.classify(self.base,rows,{}, {},{})
        s.preview(self.base,rows,linkops.Journal(home/'links.sqlite3'))
        self.session=o.plan(self.base,rows,self.api.sid,self.api.port)
        _,self.root,self.entries=o.paths(self.session)

    def start(self):
        o.stage(self.api,self.db,self.session,None,self.job)

    def test_roundtrip(self):
        self.assertEqual(len(self.session['links']),3)
        self.start()
        self.assertEqual(len(self.api.libs),2)
        def items(kind,*args,**kwargs):
            for x in self.session['links']:
                if (kind=='Series')!=x['serial']:continue
                dst=self.root/x['dst']
                yield dict(Path=str(dst.parent.parent if x['serial'] else dst),
                    Name='Река' if x['serial'] else 'Звезда',Genres=['боевик','мультфильм'],
                    ProductionYear=2001 if x['serial'] else 2020,
                    MediaStreams=[dict(Type='Video',BitRate=5000 if dst.suffix=='.mkv' else 3000)])
        self.api.items.side_effect=items
        results=o.collect(self.api,self.session,self.job)
        self.assertEqual(len(results),4)
        o.enrich(self.rows,results)
        self.assertEqual(sorted(r['kind'] for r in self.rows),sorted([s.SHOW,s.SHOW,s.CARTOON,s.SKIP]))
        self.assertTrue(next(r for r in self.rows if r['kind']==s.SKIP)['rel'].endswith('.mp4'))
        o.cleanup(self.api,self.db,self.session)
        self.assertFalse(self.root.exists())
        self.assertFalse(self.api.libs)
        self.assertIsNone(watch.read(self.db,o.PENDING,None))
        for r in self.rows:self.assertEqual((self.base/r['rel']).read_bytes(),b'original')

    def test_conflict(self):
        entries=o.final_entries(self.base)
        for k,p,t in entries:p.mkdir(parents=True)
        self.api.libs.append(dict(Name=s.SHOW,Locations=[str(self.base)],CollectionType='tvshows'))
        with self.assertRaises(ValueError):o.setup(self.api,entries,False)
        self.assertEqual(self.api.calls,[])

    def test_final(self):
        entries=o.final_entries(self.base)
        for k,p,t in entries:p.mkdir(parents=True)
        self.assertEqual(len(o.setup(self.api,entries,False)),4)
        self.assertEqual(len(self.api.calls),4)
        self.assertFalse(o.setup(self.api,entries,True))
        self.assertEqual(len(self.api.calls),8)

    def test_changed(self):
        self.start()
        x=self.session['links'][0]
        p=self.root/x['dst']
        p.unlink()
        p.write_bytes(b'foreign')
        with self.assertRaises(ValueError):o.cleanup(self.api,self.db,self.session)
        self.assertEqual(p.read_bytes(),b'foreign')
        self.assertEqual(len(self.api.libs),2)

    def test_disconnected(self):
        with patch.object(self.api,'send',side_effect=OSError):
            with self.assertRaises(OSError):self.start()
        pending=watch.read(self.db,o.PENDING,None)
        self.assertTrue(o.retry(self.api,pending))
        self.assertEqual(len(self.api.libs),2)
        self.api.sid='unexpected'
        with self.assertRaises(ValueError):o.cleanup(self.api,self.db,pending)

    def test_missing(self):
        self.start()
        self.assertFalse(o.collect(self.api,self.session,self.job))
        self.assertTrue(self.root.exists())

    def test_blocked(self):
        with patch.object(o.movies,'active',return_value=[o.norm(self.base)]):
            with self.assertRaises(ValueError):self.start()
        self.assertFalse(self.root.exists())
        self.assertFalse(self.api.calls)

    def test_removed_source(self):
        self.start()
        x=self.session['links'][0]
        (self.base/x['src']).unlink()
        with self.assertRaises(OSError):o.cleanup(self.api,self.db,self.session)
        self.assertTrue((self.root/x['dst']).exists())

    def test_probe(self):
        before=set(self.base.parent.iterdir())
        self.assertTrue(o.probe(self.base))
        self.assertEqual(before,set(self.base.parent.iterdir()))

    def test_existing_choice(self):
        rows=[dict(rel='film',kind=s.SKIP,sig=[1],title='Film',why='Выбор в Про',warning='Пропущено')]
        o.enrich(rows,{'film':[[1],'Film',s.FILM,10000]})
        self.assertEqual(rows[0]['kind'],s.SKIP)

    def test_duplicate_tie(self):
        rows=[dict(rel=k,kind=s.FILM,sig=[1],title='Film',why='По имени',warning='') for k in ('a','b')]
        o.enrich(rows,{k:[[1],'Film',s.FILM,10000] for k in ('a','b')})
        self.assertTrue(all(r['kind']==s.FILM for r in rows))

    def test_no_foreign_cleanup(self):
        self.start()
        self.api.libs[0]['Locations']=[str(self.base)]
        with self.assertRaises(ValueError):o.cleanup(self.api,self.db,self.session)
        self.assertTrue(self.root.exists())

    def test_http(self):
        with patch.object(o.http.client,'HTTPConnection') as conn:
            c=conn.return_value
            c.getresponse.return_value.status=204
            api=o.Server('credential123',8096)
            api.send('POST','Library/VirtualFolders',dict(paths=['C:/Тест'],refreshLibrary='false'),{})
            args,kw=c.request.call_args
            self.assertIn('paths=C%3A%2F',args[1])
            self.assertNotIn('credential123',args[1])
            self.assertIn('credential123',args[3]['Authorization'])
            c.getresponse.return_value.status=403
            with self.assertRaises(ValueError):api.send('POST','Library/VirtualFolders',{})
