import os, tempfile, unittest
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from pathlib import Path
from PySide6.QtWidgets import QApplication,QDialog,QListWidget
from revoicer_qt import Library, Main, Editor, art, STYLE
from voice import PRESETS
class UiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        cls.app.setStyle("Fusion");cls.app.setStyleSheet(STYLE)
    def test_library_window(self):
        with tempfile.TemporaryDirectory() as d:
            lib=Library(Path(d));lib.save("Campaign/Town/Guard",{"pitch":2},{"tags":["guard"]})
            w=Main(lib,smoke=True);w.show();self.app.processEvents()
            self.assertEqual(w.cards.count(),len(PRESETS))
            w.search.setText("guard");self.assertEqual(w.cards.count(),1)
            w.activate("Campaign/Town/Guard");self.assertEqual(w.audio.params["pitch"],2)
            e=Editor(w,"Campaign/Town/Guard");self.assertEqual(e.params()["pitch"],2)
            e.reject()
            self.assertFalse(art("Ancient Dragon",lib).isNull())
            w.close()
    def test_legacy(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/"presets.json").write_text('{"Old":{"pitch":3}}')
            lib=Library(root);self.assertEqual(lib.custom["Old"]["pitch"],3)
            lib.move("Old","Campaign/New");self.assertIn("Campaign/New",lib.custom)
            lib.delete("Campaign/New");self.assertNotIn("Campaign/New",lib.custom)
