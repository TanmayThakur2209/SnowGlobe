import unittest
import numpy as np
from snow import offset,RATE

class AudioChecks(unittest.TestCase):
    def test_delayed_and_noisy(self):
        rng = np.random.default_rng(2209)
        a = rng.normal(size=RATE*10)
        b = a[2*RATE:]+rng.normal(scale=.2,size=RATE*8)
        self.assertEqual(offset(a,b)['offset_seconds'],2)
        self.assertEqual(offset(b,a)['offset_seconds'],-2)
    def test_silence(self):
        self.assertNotIn('offset_seconds',offset(np.zeros(40000),np.zeros(40000)))
    def test_repeated(self):
        beat = np.random.default_rng(424).normal(size=RATE)
        self.assertEqual(offset(np.tile(beat,6),np.tile(beat,6))['status'],'uncertain')
    def test_unrelated(self):
        a,b=np.random.default_rng(8).normal(size=(2,RATE*8))
        self.assertIsNone(offset(a,b)['offset_seconds'])

if __name__=='__main__':
    unittest.main()
