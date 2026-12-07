import unittest
import numpy as np
from adaptive import features, Adaptive
from voice import DEFAULT, RATE, BLOCK, Voice, sanitize

class AdaptiveTest(unittest.TestCase):
    def test_pitch_estimate(self):
        x=.2*np.sin(2*np.pi*180*np.arange(480)/12000)
        f=features(x)
        self.assertIsNotNone(f)
        self.assertAlmostEqual(100*2**(f[0]/12),180,delta=5)
        self.assertIsNone(features(np.zeros(480)))
    def test_correction(self):
        a=Adaptive();p=sanitize(dict(adaptive=100,target_pitch=180))
        for i in range(160):
            x=.2*np.sin(2*np.pi*120*(np.arange(BLOCK)+i*BLOCK)/RATE)
            out=a.adjust(x,p)
        self.assertGreater(out["pitch"],5)
        self.assertLess(out["pitch"],9)
        self.assertEqual(a.adjust(x,DEFAULT)["pitch"],0)
    def test_stream(self):
        v=Voice();p=sanitize(dict(adaptive=100,target_pitch=180))
        for i in range(150):
            x=.2*np.sin(2*np.pi*120*(np.arange(BLOCK)+i*BLOCK)/RATE)
            y=v.process(x,p)
            self.assertTrue(np.isfinite(y).all())
            self.assertEqual(len(y),BLOCK)
