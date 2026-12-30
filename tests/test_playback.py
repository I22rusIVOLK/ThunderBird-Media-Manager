import os
os.environ['QT_QPA_PLATFORM']='offscreen'
import unittest,tempfile
from unittest.mock import patch
from pathlib import Path
from review import Entry,LINKED,Review
from playback import launch,findings
from diagnostics import source
from app import setup,Window,QApplication,QPushButton
from inspect_ui import Comparison

class MediaChecks(unittest.TestCase):
    def setUp(self):
        self.rows=[Entry('/source','/dest',Path(f'Test/S03E{i:02}.mkv'),(1,i),'Test',f'S03E{i:02}',LINKED) for i in [20,21,22,23]]
        self.media={source(e):dict(seconds=s*60) for e,s in zip(self.rows,[43,42,44,85])}
        self.last=source(self.rows[-1])

    def test_final(self):
        self.assertIn('S03E23-E24',findings(self.rows,self.media)[self.last])
        self.assertEqual(self.rows[-1].number,'S03E23')

    def test_gap(self):
        e=self.rows[0]
        e.number='S03E25'
        self.assertIn('Пропуск',findings(self.rows,self.media)[self.last])
        e.number='S03E24'
        self.assertNotIn('E24',findings(self.rows,self.media)[self.last])

    def test_merged(self):
        self.rows[-1].number='S03E23-E24'
        self.assertFalse(findings(self.rows,self.media))

    def test_insufficient(self):
        self.rows[0].number='S02E20'
        self.assertFalse(findings(self.rows,self.media))

    def test_zero(self):
        self.rows.append(Entry('/source','/dest',Path('Test/S03E0.mkv'),(1,0),'Test',hold='Нулевая серия'))
        self.rows[0].number='S03E02'
        self.assertIn('S03E01',findings(self.rows,{})[source(self.rows[-1])])

    def test_launch(self):
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/'Серия & [1].mkv'
            with self.assertRaises(ValueError):launch(f)
            f.touch()
            with patch('PySide6.QtGui.QDesktopServices.openUrl',return_value=True) as mock,patch('os.startfile',create=True) as shell:
                launch(f)
                if os.name=='nt':shell.assert_called_once_with(str(f),'open')
                else:self.assertEqual(mock.call_args.args[0].toLocalFile(),str(f))
                for ext in ('.cmd','.exe','.lnk','.url'):
                    f.with_suffix(ext).touch()
                    with self.assertRaises(ValueError):launch(f.with_suffix(ext))

    def test_highlight_and_play(self):
        app=QApplication.instance() or setup()
        with tempfile.TemporaryDirectory() as d:
            w=Window(Path(d)/'settings.json')
            r=Review()
            r.items=self.rows
            r.media=self.media
            dlg=Comparison(w,r,{source(e):e.number for e in self.rows})
            dlg.finished_read()
            self.assertIn('S03E23-E24',dlg.detail.toPlainText())
            with patch('inspect_ui.play') as fn:
                next(b for b in dlg.findChildren(QPushButton) if 'Смотреть' in b.text()).click()
                fn.assert_called_once_with(dlg,self.last)
            dlg.close()
            w.close()

    def test_season_dialog(self):
        from inspect_ui import check_season
        from types import SimpleNamespace
        from PySide6.QtCore import QTimer
        import sys
        app=QApplication.instance() or setup()
        with tempfile.TemporaryDirectory() as d:
            w=Window(Path(d)/'settings.json')
            w.ui.setValue('ffprobe',sys.executable)
            r=Review()
            r.items=self.rows
            tree=SimpleNamespace(review=r,selected_entries=lambda:self.rows[:1])
            def close():
                dlg=app.activeModalWidget()
                if dlg and getattr(dlg,'changed',False):dlg.reject()
                else:QTimer.singleShot(20,close)
            QTimer.singleShot(20,close)
            with patch('media_cache.signature',return_value='mock'),patch('inspect_ui.probe',side_effect=lambda exe,p:self.media[p]):
                check_season(w,tree)
            self.assertEqual(len(r.media),4)
            self.assertIn(self.last,r.alerts)
            w.close()
