import unittest
from remote import Remote
import numpy as np
from voice import Voice, RATE, BLOCK, DEFAULT, PRESETS, sanitize, EXTRA_CONTROLS

class EffectsTest(unittest.TestCase):
    def test_natural_and_bypass(self):
        x=(.15*np.sin(2*np.pi*220*np.arange(BLOCK)/RATE)).astype(np.float32)
        np.testing.assert_allclose(Voice().process(x,DEFAULT),x,atol=1e-6)
        np.testing.assert_array_equal(Voice().process(x,sanitize(PRESETS["Ancient Dragon"]),True),x)
    def test_all_presets(self):
        for name,preset in PRESETS.items():
            v=Voice()
            p=sanitize(preset)
            for b in range(100):
                x=(.3*np.sin(2*np.pi*220*(np.arange(BLOCK)+b*BLOCK)/RATE)).astype(np.float32)
                y=v.process(x,p)
                self.assertEqual(y.shape,x.shape,name)
                self.assertTrue(np.isfinite(y).all(),name)
                self.assertLessEqual(np.max(np.abs(y)),.981,name)
    def test_pitch(self):
        for semitones,expected in [(12,440),(-12,110)]:
            v=Voice(); p=sanitize({"pitch":semitones})
            blocks=[]
            for b in range(150):
                x=(.2*np.sin(2*np.pi*220*(np.arange(BLOCK)+b*BLOCK)/RATE)).astype(np.float32)
                blocks.append(v.process(x,p))
            y=np.concatenate(blocks)[RATE//2:]
            spectrum=np.abs(np.fft.rfft(y*np.hanning(len(y))))
            peak=np.argmax(spectrum)*RATE/len(y)
            self.assertLess(abs(peak-expected),30)
    def test_extra_effects(self):
        t=np.arange(BLOCK*90)/RATE
        x=(.18*np.sin(2*np.pi*220*t)+.04*np.sin(2*np.pi*4700*t)).astype(np.float32)
        for key,_,lo,hi,_ in EXTRA_CONTROLS:
            if key in ("tremolo_hz","vibrato_hz"):continue
            engine=Voice();p=sanitize({key:lo if key=="lowpass" else hi})
            y=np.concatenate([engine.process(x[i:i+BLOCK],p) for i in range(0,len(x),BLOCK)])
            self.assertTrue(np.isfinite(y).all(),key)
            self.assertEqual(y.shape,x.shape,key)
            self.assertGreater(np.max(np.abs(y-x)),.001,key)
    def test_validation(self):
        p=sanitize({"pitch":500,"echo":float("nan"),"gain":"bad"})
        self.assertEqual(p["pitch"],12)
        self.assertEqual(p["echo"],0)
        self.assertEqual(p["gain"],0)

class RemoteTest(unittest.TestCase):
    def test_rejects_bind_addresses_outside_private_lan(self):
        for address in ("0.0.0.0", "127.0.0.1", "203.0.113.1", "169.254.20.1"):
            with self.subTest(address=address):
                with self.assertRaisesRegex(ValueError, "private LAN IPv4"):
                    Remote(address)

if __name__=="__main__":
    unittest.main()
