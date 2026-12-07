import tempfile, unittest
from pathlib import Path
import numpy as np
import soundfile as sf
from seed_runtime import extract_reference, SeedRuntime, WORKER
class SeedTest(unittest.TestCase):
    def test_reference(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);sr=12000
            tone=.15*np.sin(2*np.pi*180*np.arange(sr*3)/sr)
            sf.write(root/"long.wav",np.concatenate([np.zeros(sr*3),tone,np.zeros(sr*3)]),sr)
            p=extract_reference(root/"long.wav",root/"ref.wav")
            x,rate=sf.read(p)
            self.assertEqual(rate,sr);self.assertEqual(len(x),sr*3)
            self.assertGreater(np.std(x),.05)
    def test_silence(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);sf.write(root/"silent.wav",np.zeros(36000),12000)
            with self.assertRaises(ValueError):extract_reference(root/"silent.wav",root/"ref.wav")
    def test_worker_syntax_and_uninstalled(self):
        compile(WORKER,"revoicer_worker.py","exec")
        with tempfile.TemporaryDirectory() as d:self.assertFalse(SeedRuntime(d).ready())

    def test_raw_download_progress(self):
        import sys
        with tempfile.TemporaryDirectory() as d:
            r=SeedRuntime(d)
            r.run([sys.executable,"-c","print('Progress 100 of 500',flush=True);print('Progress 500 of 500',flush=True)"])
            self.assertEqual(r.download_fraction,1)
            self.assertEqual(r.transfer[:2],(500,500))
