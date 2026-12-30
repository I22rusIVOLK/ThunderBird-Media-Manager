from pathlib import Path
import unittest
from unittest.mock import Mock
import simple as s
import onboarding as o

class Release(unittest.TestCase):
    def episode(self,season,num):
        return dict(kind=s.TV,title='Крёстный отец Гарлема',rel=f'Godfather.{season}.{num}.mkv',
                    num=f'S{season:02}E{num:02}',why='По имени',note='')

    def test_harlem_order_and_count(self):
        rows=[self.episode(a,b) for a in (2,4,1,3) for b in range(10,0,-1)]
        rows.sort(key=s.plan_order)
        self.assertEqual([x['num'] for x in rows],[f'S{i:02}E{j:02}' for i in range(1,5) for j in range(1,11)])
        self.assertEqual(s.genre_summary(rows),'сериалов — 1')
        self.assertEqual(s.genre_summary(rows[:3]),'сериалов — 1')
        self.assertEqual(s.genre_summary([dict(r,note='В журнале') for r in rows]),'')

    def test_large_numbers_and_missing(self):
        rows=[self.episode(10,i) for i in (100,99)]+[self.episode(2,3),dict(self.episode(1,0),num='')]
        self.assertEqual([r['num'] for r in sorted(rows,key=s.plan_order)],['S02E03','S10E99','S10E100',''])

    def test_genre_groups(self):
        row=self.episode(1,1)
        rows=[row,dict(row,title='Другой'),dict(row,kind=s.FILM),dict(row,kind=s.CARTOON,why='Вручную'),
              dict(row,title='Скрытый',note='Пропущено')]
        self.assertEqual(s.genre_summary(rows),'сериалов — 2, фильмов — 1')

    def test_partial(self):
        targets={k:Path('Media')/k for k in s.KINDS}
        plans=[dict(kind=k,dst=str(path/'test.mkv')) for k,path in targets.items()]
        receipts=[('Создано' if r['kind']==s.TV else 'Пропуск',r['dst'],'') for r in plans]
        self.assertEqual(s.created_sections(plans,receipts,targets),{s.TV:targets[s.TV]})
        self.assertEqual(s.created_sections(plans,[],targets),{})

    def test_refresh_by_location(self):
        api=Mock()
        api.get.return_value=[dict(Name='Series',Locations=['Media/TV','Media/Animation'],ItemId='abcd',CollectionType='tvshows'),
                              dict(Name='Films',Locations=['Media/Movies'],ItemId='defa',CollectionType='movies')]
        result=o.refresh_import(api,{s.TV:'Media/TV',s.SHOW:'Media/Animation',s.FILM:'Media/Movies2'})
        api.send.assert_called_once_with('POST','Items/abcd/Refresh',dict(recursive='true',metadataRefreshMode='Default',
                imageRefreshMode='Default',replaceAllMetadata='false',replaceAllImages='false'))
        self.assertEqual(len(result),2)

    def test_ambiguous(self):
        api=Mock()
        lib=dict(Name='TV',Locations=['Media'],ItemId='abcd',CollectionType='tvshows')
        for libs in ([lib,lib],[dict(lib,CollectionType='movies')],[dict(lib,ItemId='')],[]):
            api.get.return_value=libs
            self.assertTrue(o.refresh_import(api,{s.TV:'Media/TV'}))
        api.send.assert_not_called()

    def test_failed_refresh(self):
        api=Mock()
        api.get.return_value=[dict(Name='TV',Locations=['Media'],ItemId='abcd',CollectionType='tvshows')]
        api.send.side_effect=ValueError('HTTP 401')
        self.assertIn('401',o.refresh_import(api,{s.TV:'Media/TV'})[0])
