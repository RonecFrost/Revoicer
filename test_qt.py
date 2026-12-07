import os, tempfile, unittest
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from pathlib import Path
from PySide6.QtWidgets import QApplication,QDialog,QListWidget
from revoicer_qt import Library, Main, Editor, SetupProgress, ConversionProgress, art, STYLE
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

    def test_small_editor_footer(self):
        with tempfile.TemporaryDirectory() as d:
            w=Main(Library(Path(d)),smoke=True)
            e=Editor(w);e.resize(400,240);e.show();self.app.processEvents()
            self.assertTrue(e.save_button.isVisible())
            self.assertLessEqual(e.save_button.mapTo(e,e.save_button.rect().bottomRight()).y(),e.height())
            self.assertGreater(e.scroll.verticalScrollBar().maximum(),0)
            e.effects_search.setText("radio");self.assertTrue(e.spins["telephone"].isVisible());self.assertFalse(e.spins["pitch"].isVisible())
            e.effects_search.clear();self.assertTrue(e.spins["pitch"].isVisible())
            e.spins["cave"].setValue(42)
            e.name.setText("Test voice");e.save();self.assertIn("Test voice",w.lib.custom);self.assertEqual(w.lib.custom["Test voice"]["cave"],42)
            p=SetupProgress(w,w.seed);p.show();p.cancel();self.assertTrue(w.seed.cancel_event.is_set());p.finish(None,"cancelled");p.close();w.close()

    def test_conversion_progress(self):
        with tempfile.TemporaryDirectory() as d:
            w=Main(Library(Path(d)),smoke=True)
            e=Editor(w);w.seed.root.mkdir(parents=True,exist_ok=True)
            w.seed.convert_log.write_text("REVOICER_STAGE=Loading models\n",encoding="utf8")
            p=ConversionProgress(e,w.seed);e.conversion_dialog=p;p.refresh()
            self.assertEqual(p.stage.text(),"Loading models")
            self.assertFalse(p.play_btn.isEnabled())
            p.cancel();self.assertTrue(w.seed.convert_cancel.is_set())
            p.finish(None,"cancelled");self.assertFalse(p.play_btn.isEnabled())
            p.close();e.reject();w.close()
