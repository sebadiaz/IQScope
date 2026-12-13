import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
from scipy.io import wavfile

from iqscope_decoders import analog_trials
from iqscope_tones import scan_tones


def tone(freq, ms=100):
    return np.sin(2*np.pi*freq*np.arange(ms*8)/8000)


def keypad(keys):
    segments = []
    for key in keys:
        row,col = divmod('123A456B789C*0#D'.index(key),4)
        segments.extend([.35*(tone([697,770,852,941][row])+tone([1209,1336,1477,1633][col])),np.zeros(480)])
    return np.concatenate(segments)


class ToneTests(unittest.TestCase):
    def test_keypad_and_times(self):
        keys = '123A456B789C*0#D11'
        x = keypad(keys)
        events = scan_tones(x+np.random.default_rng(42).normal(0,.04,len(x)))['events']
        self.assertEqual(''.join(e['value'] for e in events), keys)
        for i,event in enumerate(events):
            self.assertAlmostEqual(event['start_s'], .16*i, delta=.015)
            self.assertAlmostEqual(event['end_s'], .16*i+.1, delta=.015)

    def test_five_tone_plans(self):
        for system,ms,group,expected in [('ZVEI-1',70,[1060,2600,1160,1270,2400],'11230'),
                                          ('CCIR',100,[1124,1197,1275,1358,1446],'12345')]:
            x = np.concatenate([tone(f,ms) for f in group])
            event, = scan_tones(x)['events']
            self.assertEqual((event['system'],event['value']),(system,expected))
            np.testing.assert_allclose(event['measured_hz'],group,atol=.2)
            self.assertFalse(scan_tones(x[:-ms*8])['events'])

    def test_subtone(self):
        for freq in (67,88.5,123,254.1):
            event, = scan_tones(.3*tone(freq,1200)+tone(900,1200))['events']
            self.assertEqual(event['system'],'CTCSS')
            self.assertEqual(float(event['value']),freq)
            self.assertAlmostEqual(event['measured_hz'][0],freq,delta=.1)

    def test_abstain(self):
        for x in (np.zeros(8000), np.random.default_rng(6).normal(size=160000),
                  tone(697),tone(697,25)+tone(1209,25),tone(697)+.1*tone(1209),
                  tone(720)+tone(1209),tone(90,1200),tone(88.5,700)):
            self.assertEqual(scan_tones(x)['events'],[])

    def test_limits(self):
        x = np.tile(np.r_[tone(697,60)+tone(1209,60),np.zeros(320)],210)
        scan = scan_tones(x)
        self.assertTrue(scan['duration_limited'])
        self.assertEqual(len(scan['events']),128)
        self.assertEqual(scan['omitted'],72)
        json.dumps(scan,allow_nan=False)

    def test_demodulated_previews(self):
        from scipy.signal import resample_poly
        audio = resample_poly(keypad('8#'),6,1)
        with tempfile.TemporaryDirectory() as directory:
            for cv,y in [(0,np.exp(2j*np.pi*1800*np.cumsum(audio)/48000)),(.5,1+audio)]:
                trial, = analog_trials(y,48000,dict(envelope_variation=cv,frequency_deviation_p90_hz=700),
                                       10000,Path(directory),1)
                self.assertEqual([e['value'] for e in trial['tone_scan']['events']],['8','#'])

    def test_receiver_report(self):
        import shutil
        from iqscope_audio import analyze_audio
        if not shutil.which('ffmpeg'):
            self.skipTest('ffmpeg unavailable')
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'keys.wav'
            wavfile.write(path,8000,keypad('52#').astype('float32'))
            report = analyze_audio(path,directory)
            self.assertEqual([e['value'] for e in report['tone_scan']['events']],list('52#'))
            self.assertEqual(json.loads((path.parent/'report.json').read_text())['tone_scan'],report['tone_scan'])

    def test_synthetic_fm_discovery_and_tones(self):
        from iqscope import discover, analyze_channel
        from scripts.tone_demo import demo
        audio, iq = demo()
        band, = discover(iq,48000)[0]
        self.assertAlmostEqual(band['offset_hz'],9000,delta=20)
        with tempfile.TemporaryDirectory() as directory:
            result = analyze_channel(iq,48000,band,directory,1)
            fm = next(t for t in result['decoder_trials'] if t['decoder']=='analog_fm')
            self.assertIsNone(result['validated_content'])
            for scan in (scan_tones(audio),fm['tone_scan']):
                events = scan['events']
                self.assertEqual([e['value'] for e in events],['5','2','#','11230','12345','88.5'])
                self.assertAlmostEqual(events[-1]['start_s'],2.35,delta=.11)
                self.assertAlmostEqual(events[-1]['end_s'],3.55,delta=.11)
