import os
os.environ['QT_QPA_PLATFORM']='offscreen'
import tempfile
import unittest
from review import *
from core import DEFAULT


class PreviewTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.src=self.root/'Сериалы'
        self.dst=self.root/'Jellyfin'
        self.dst.mkdir()
        self.src.mkdir()
        self.data=dict(DEFAULT,folders=[dict(src=str(self.src),dst=str(self.dst),on=True,kind='Сериалы')])

    def make(self,name,link=False):
        f=(self.dst if link else self.src)/name
        f.parent.mkdir(exist_ok=True,parents=True)
        f.touch()
        return f

    def scan(self):
        self.review=Review()
        self.result=self.review.scan(self.data)
        return Counter(i.state for i in self.review.items)

    def test_links(self):
        src=self.make('Гангстерленд/MobLand.S01E01.mkv')
        dst=self.dst/'MobLand (2025)/Season 01/MobLand (2025) S01E01.mkv'
        dst.parent.mkdir(parents=True)
        os.link(src,dst)
        self.make('Гангстерленд/MobLand.S01E02.mkv')
        self.make('Гангстерленд/MobLand.S01E01.other.mkv')
        self.assertEqual(self.scan(),{LINKED:1,READY:1,CONFLICT:1})
        self.assertTrue(all(i.title=='MobLand (2025)' for i in self.review.items))
        self.assertEqual(len(list(self.dst.rglob('*.mkv'))),1)

    def test_numbers(self):
        for name,expected in [('Yellowstone/S1.E2 ∙ One.mkv','S01E02'),('House/Season 06/House S06E01-E02.mkv','S06E01-E02'),('A/1 сезон/02.mkv','S01E02'),('A/[1x22, HD].mp4','S01E22'),('Sample.S01E01.mp4',''),('A/S01E01-S01E02.mkv','')]:
            self.assertEqual(detect(Path(name)),expected,name)

    def test_slots(self):
        self.make('House (2004)/Season 06/House S06E01-E02.mkv',True)
        self.make('House/House.S06E02.mkv')
        self.make('House/House.S06E04.mkv')
        self.assertEqual(self.scan(),{CONFLICT:1,READY:1})
        self.assertEqual(self.review.gaps,['House (2004) · S06E03'])

    def test_conflicts(self):
        self.make('Silo (2023)/S01E01.mkv')
        self.make('Silo (2023)/S01E01.mp4')
        self.assertEqual(self.scan(),{CONFLICT:2})
        self.review.items[0].excluded=True
        self.review.refresh()
        self.assertEqual(self.review.items[1].state,READY)

    def test_duplicate(self):
        a=self.make('Silo (2023)/S01E01.mkv')
        os.link(a,a.with_name('S01E02.mkv'))
        self.assertEqual(self.scan(),{DUP:2})

    def test_offline(self):
        self.dst.rmdir()
        self.make('Silo (2023)/S01E01.mkv')
        self.assertEqual(self.scan(),{REVIEW:1})
        self.assertTrue(self.result[1])

    def test_no_target(self):
        self.data['folders'][0]['dst']=''
        self.make('Silo (2023)/S01E01.mkv')
        self.assertEqual(self.scan(),{REVIEW:1})
        self.assertFalse(self.result[1])

    def test_no_guess(self):
        self.make('Pluribus S1/Pluribus.S01E01.mkv')
        self.assertEqual(self.scan(),{REVIEW:1})

    def test_cancel(self):
        self.assertIsNone(Review().scan(self.data,lambda:True))


if __name__=='__main__':unittest.main()
