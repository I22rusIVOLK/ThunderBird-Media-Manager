import os
import unittest
from pathlib import Path
import test_review
from recognition import nested_root
from review import LINKED, READY, REVIEW

class Recognition(unittest.TestCase):
    setUp=test_review.PreviewTests.setUp
    scan=test_review.PreviewTests.scan
    make=test_review.PreviewTests.make

    def test_rebase(self):
        src=self.make('Show/Show.S01E01.mkv')
        root=self.dst/'Сериалы'
        dest=root/'Show (2000)'/'Season 01'
        dest.mkdir(parents=True)
        os.link(src,dest/'Show (2000) S01E01.mkv')
        self.make('Сериалы/Other (2001)/Season 01/Other S01E02.mkv',True)
        self.make('Show/Show.S01E02.mkv')
        self.assertEqual(self.scan(),{LINKED:1,READY:1})
        self.assertEqual(self.review.suggestions,{str(self.dst):str(root)})
        self.assertEqual(self.data['folders'][0]['dst'],str(self.dst))
        self.assertTrue(all(e.title=='Show (2000)' for e in self.review.items))
        self.assertEqual(len(list(root.rglob('*.mkv'))),2)

    def test_mixed(self):
        self.assertIsNone(nested_root([Path('Сериалы/A/Season 01/a.mkv'),Path('B/Season 02/b.mkv')]))
        self.assertIsNone(nested_root([Path('Сериалы/A/Season 01/a.mkv'),Path('TV/B/Season 02/b.mkv')]))

    def test_numbers(self):
        for s,(start,end) in enumerate([(1,13),(14,26),(27,52),(53,62),(63,76)],1):
            for i in range(start,end+1):
                self.make(f'X-Men/Season {s}/X-Men.S{s:02}E{i:02}.mkv')
        self.scan()
        self.assertEqual(sum(bool(e.hint) for e in self.review.items),63)
        self.assertEqual(self.review.items[-1].number,'S05E14')

    def test_gaps_and_regular(self):
        for name,nums in [('Normal',[1,2]),('Gap',[4,5]),('Partial',[3,5])]:
            for s,episodes in [(1,[1,2]),(2,nums)]:
                for i in episodes:self.make(f'{name}/S{s}E{i}.mkv')
        self.scan()
        self.assertFalse(any(e.hint for e in self.review.items))

    def test_holds(self):
        for rel in ['Сезон 3/S01E01','Сезон 0,9/S01E02','Specials/S01E03','S03E0','Extras/S01E04','VIDEO_TS/VTS_01_1','trailer']:
            self.make('Show (2000)/'+rel+'.mkv')
        self.assertEqual(self.scan(),{REVIEW:7})
        self.assertTrue(all(e.hold and not e.number for e in self.review.items))
