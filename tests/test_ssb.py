"""Synthetic SSB audio candidates and end-to-end IQ import."""
import tempfile
import unittest
from pathlib import Path

import numpy as np
from scipy import signal
from scipy.io import wavfile

from iqscope import analyze_samples
from iqscope_decoders import ssb_trials


def fixture(side='USB', fs=48000, seconds=1):
    rng = np.random.default_rng(42)
    audio = signal.sosfilt(signal.butter(5, [350, 2700], btype='bandpass', fs=fs, output='sos'),
                           rng.normal(size=fs*seconds))
    analytic = signal.hilbert(audio)
    time = np.arange(len(audio))/fs
    iq = (analytic if side == 'USB' else analytic.conj())*np.exp(2j*np.pi*8500*time)
    iq += .01*(rng.normal(size=len(iq)) + 1j*rng.normal(size=len(iq)))
    return iq, fs


class SSBTests(unittest.TestCase):
    def test_recover_both_sideband_candidates_from_synthetic_iq(self):
        for side in ('USB', 'LSB'):
            with self.subTest(side=side), tempfile.TemporaryDirectory() as directory:
                x, fs = fixture(side)
                report = analyze_samples(x, fs, 100000000, directory)
                candidates = [t for band in report['signals'] for t in band['decoder_trials']
                              if t['decoder'] == 'analog_ssb']
                self.assertEqual({t['parameters']['sideband'] for t in candidates}, {'USB', 'LSB'})
                selected = next(t for t in candidates if t['parameters']['sideband'] == side)
                self.assertEqual(selected['status'], 'unvalidated_candidate')
                self.assertAlmostEqual(selected['parameters']['carrier_offset_from_iq_hz'], 8500, delta=120)
                rate, audio = wavfile.read(Path(directory)/selected['audio'])
                self.assertEqual(rate, 48000)
                self.assertGreater(np.std(audio), 500)
                tuning = selected['parameters']['carrier_offset_from_iq_hz']
                reference = (x*np.exp(-2j*np.pi*tuning*np.arange(len(x))/fs)).real
                correlation = signal.correlate(audio.astype(float), reference, mode='full', method='fft')
                normalized = np.max(np.abs(correlation))/(np.linalg.norm(audio)*np.linalg.norm(reference))
                self.assertGreater(normalized, .85)
                self.assertEqual(selected['parameters']['audio_passband_hz'], [300, 3000])
                self.assertTrue(all(b['validated_content'] is None for b in report['signals']))

    def test_bounded_candidates_and_absent_energy(self):
        # Each candidate retains its own tuning hypothesis and bounded audio.
        fs = 12000
        t = np.arange(fs)/fs
        y = np.exp(2j*np.pi*900*t) + .1*np.exp(-2j*np.pi*1200*t)
        band = dict(bandwidth_hz=2200, offset_hz=0)
        with tempfile.TemporaryDirectory() as directory:
            trials = ssb_trials(y, fs, band, directory, 1)
            self.assertEqual(len(trials), 2)
            for trial in trials:
                self.assertTrue((Path(directory)/trial['audio']).is_file())
                self.assertTrue(np.isfinite(trial['parameters']['carrier_offset_from_iq_hz']))
            longer = np.tile(y, 11)
            bounded = ssb_trials(longer, fs, band, directory, 2)
            self.assertTrue(all(c['parameters']['duration_limited'] for c in bounded))
            self.assertTrue(all(c['parameters']['analyzed_seconds'] == 10 for c in bounded))
            self.assertFalse(ssb_trials(y, fs, dict(bandwidth_hz=200,offset_hz=0), directory, 1))
            self.assertFalse(ssb_trials(np.zeros(fs, dtype=complex), fs, band, directory, 1))


if __name__ == '__main__':
    unittest.main()
