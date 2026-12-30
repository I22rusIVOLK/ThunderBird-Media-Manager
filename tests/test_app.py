import os
os.environ['QT_QPA_PLATFORM']='offscreen'
import tempfile
import unittest
from app import *
from core import validate
from PySide6.QtTest import QTest


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or setup()

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.cfg=self.root/'settings.json'
        self.src=self.root/'Сериалы [HD]'
        self.src.mkdir()
        self.dest=self.root/'JellyfinMedia'
        self.data=deepcopy(DEFAULT)
        self.data['folders'].append(dict(src=str(self.src),dst=str(self.dest),on=True,kind=TYPES[0]))

    def test_windows_paths(self):
        from core import windows_scan_path
        for path, expected in [
            ('E:/Сериалы/Марко Поло. 2014г.', r'\\?\E:\Сериалы\Марко Поло. 2014г.'),
            ('E:\\тест. ', '\\\\?\\E:\\тест. '),
            (r'\\nas\media\Аватар.', r'\\?\UNC\nas\media\Аватар.'),
            ('E:\\', '\\\\?\\E:\\'),
        ]:
            self.assertEqual(windows_scan_path(path),expected)
            self.assertEqual(windows_scan_path(expected),expected)

    def test_literal_names(self):
        from core import windows_scan_path
        root = str(self.src)
        if os.name == 'nt':
            root = windows_scan_path(root)
        for name in ['Шоу Фрая и Лори. S01-04. 1987-1995гг.', 'Марко Поло. 2014г.', 'Аватар. Легенда об Аанге. 2005г.']:
            folder = os.path.join(root, name)
            os.mkdir(folder)
            self.addCleanup(os.rmdir, folder)
            video = os.path.join(folder, 'S01E01.mkv')
            with open(video, 'xb'):
                pass
            self.addCleanup(os.unlink, video)
        self.assertEqual(inventory(self.data), ([(str(self.src), 3, 0, 0)], []))

    def test_target_controls(self):
        from unittest.mock import patch
        self.dest.mkdir()
        video = self.dest/'existing.mkv'
        video.touch()
        self.data['folders'][0]['dst']=''
        save(self.cfg,self.data)
        w=Window(self.cfg)
        w.navigate(3)
        w.show()
        def click(text):
            next(b for b in w.centralWidget().findChildren(QPushButton) if b.text()==text).click()
        with patch.object(QFileDialog,'getExistingDirectory',return_value=str(self.dest)):
            click('Выбрать папку для жёстких ссылок')
        self.assertEqual(load(self.cfg)['folders'][0]['dst'],str(self.dest))
        with patch.object(QFileDialog,'getExistingDirectory',return_value=''):
            click('Изменить папку для жёстких ссылок')
        self.assertEqual(load(self.cfg)['folders'][0]['dst'],str(self.dest))
        with patch.object(QMessageBox,'question',return_value=QMessageBox.Yes):
            click('Отвязать')
        self.assertTrue(video.is_file())
        self.assertEqual(load(self.cfg)['folders'][0]['dst'],'')
        w.close()

    def test_shared_destination(self):
        self.data['folders'].append(dict(self.data['folders'][0],src=str(self.root/'Другое')))
        validate(self.data)
        self.data['folders'][1]['src']=str(self.dest)
        with self.assertRaises(ValueError):
            validate(self.data)

    def test_device_check(self):
        from core import check_target
        from unittest.mock import patch
        from types import SimpleNamespace
        with patch('core.os.stat',side_effect=[SimpleNamespace(st_dev=i) for i in [1,2]]):
            with self.assertRaises(ValueError):
                check_target(str(self.src),str(self.dest))

    def test_startup(self):
        folder = self.root / 'Параметры'
        first = start_window(folder)
        self.assertIsNotNone(first)
        first.show()
        self.app.processEvents()
        self.assertTrue(first.isVisible())
        self.assertIsNone(start_window(folder))
        first.close()
        first.settings_lock.unlock()
        second = start_window(folder)
        self.assertIsNotNone(second)
        second.close()
        second.settings_lock.unlock()

    def test_roundtrip(self):
        save(self.cfg,self.data)
        self.assertEqual(self.data,load(self.cfg))

    def test_validation(self):
        save(self.cfg,self.data)
        for bad in [str(self.src/'Season 01'),str(self.src),str(self.root)]:
            self.data['folders'][0]['dst']=bad
            with self.assertRaises(ValueError):
                save(self.cfg,self.data)
        self.assertEqual(load(self.cfg)['folders'][0]['dst'],str(self.dest))

    def test_disabled(self):
        self.data['folders'][0]['on']=False
        self.assertEqual(inventory(self.data),([],[]))

    def test_cancel(self):
        self.assertIsNone(inventory(self.data,lambda:True))

    def test_missing(self):
        self.src.rmdir()
        self.assertTrue(inventory(self.data)[1])

    def test_scan(self):
        for name in ['a.MKV','б.mp4','в.txt','a.mkv.part']:
            (self.src/name).touch()
        self.assertEqual(inventory(self.data)[0][0][1],2)
        self.assertFalse(self.dest.exists())

    def test_gui(self):
        w=Window(self.cfg)
        w.show()
        def accept():
            e=QApplication.activeModalWidget()
            e.paths[0].setText(str(self.src))
            e.paths[1].setText(str(self.dest))
            e.accept()
        from PySide6.QtCore import QTimer
        QTimer.singleShot(20,accept)
        w.edit()
        self.assertEqual(w.data,self.data)
        w.navigate(3)
        w.centralWidget().findChild(QCheckBox).click()
        self.assertFalse(load(self.cfg)['folders'][0]['on'])
        w.close()
        w=Window(self.cfg)
        w.show()
        self.assertFalse(w.enabled())
        w.toggle(0,True)
        (self.src/'Пилот.mkv').touch()
        w.start()
        for i in range(100):
            if not w.worker:
                break
            QTest.qWait(20)
        self.assertEqual(w.result[0][0][1],1)
        w.navigate(2)
        w.navigate(3)
        w.expand()
        def confirm():
            dialog = QApplication.activeModalWidget()
            dialog.button(QMessageBox.Yes).click()
        QTimer.singleShot(20,confirm)
        w.remove(0)
        self.assertEqual(load(self.cfg)['folders'],[])
        self.assertTrue((self.src/'Пилот.mkv').exists())
        w.close()


if __name__=='__main__':
    unittest.main()
