"""spectrum_core 单元测试：合成信号验证频率、周期、跳点与建议器。"""

from __future__ import annotations

import unittest

import numpy as np

from radar_tool import spectrum_core as sc


FS = 1000.0
DURATION = 2.0


def _time():
    return np.arange(0, DURATION, 1.0 / FS)


class SpectrumCoreTests(unittest.TestCase):
    def test_fft_finds_injected_sines(self):
        t = _time()
        y = 1.5 * np.sin(2 * np.pi * 50 * t) + 0.6 * np.sin(2 * np.pi * 120 * t)
        result = sc.amplitude_spectrum(y, FS, pad_factor=8)
        peaks = result['peaks']
        self.assertGreaterEqual(len(peaks), 2)
        freqs = sorted(p['freq'] for p in peaks[:2])
        self.assertAlmostEqual(freqs[0], 50.0, delta=1.0)
        self.assertAlmostEqual(freqs[1], 120.0, delta=1.0)
        amp_by_freq = {round(p['freq'], 1): p['mag'] for p in peaks[:2]}
        top = max(amp_by_freq.values())
        self.assertAlmostEqual(top, 1.5, delta=0.1)

    def test_welch_psd_dominant_peak(self):
        t = _time()
        y = np.sin(2 * np.pi * 80 * t)
        result = sc.welch_psd(y, FS, nperseg=512, overlap_pct=50)
        self.assertIn('psd', result)
        self.assertGreater(len(result['freq']), 8)
        self.assertAlmostEqual(result['peaks'][0]['freq'], 80.0, delta=2.0)

    def test_periodogram_runs(self):
        y = np.sin(2 * np.pi * 30 * _time())
        result = sc.periodogram_psd(y, FS)
        self.assertEqual(result['kind'], 'periodogram')
        self.assertAlmostEqual(result['peaks'][0]['freq'], 30.0, delta=2.0)

    def test_lomb_irregular_sampling(self):
        rng = np.random.default_rng(7)
        t = np.sort(rng.uniform(0, 2.0, 800))
        y = np.sin(2 * np.pi * 50 * t)
        result = sc.lomb_scargle_psd(t, y)
        self.assertEqual(result['kind'], 'lomb')
        self.assertAlmostEqual(result['peaks'][0]['freq'], 50.0, delta=1.5)

    def test_stft_shapes(self):
        t = _time()
        y = np.sin(2 * np.pi * 60 * t)
        result = sc.stft_spectrogram(y, FS, nperseg=256, overlap_pct=75)
        self.assertEqual(result['mag'].shape[0], result['freq'].size)
        self.assertEqual(result['mag'].shape[1], result['t'].size)
        avg = result['mag'].mean(axis=1)
        self.assertAlmostEqual(result['freq'][int(np.argmax(avg))], 60.0, delta=4.0)

    def test_cwt_peak_frequency(self):
        t = _time()
        y = np.sin(2 * np.pi * 40 * t)
        result = sc.cwt_scalogram(y, FS, vpo=6)
        power = result['power']
        i, _j = np.unravel_index(int(np.argmax(power)), power.shape)
        self.assertAlmostEqual(float(result['freq'][i]), 40.0, delta=3.0)

    def test_cwt_mexh_runs(self):
        y = np.sin(2 * np.pi * 25 * _time())
        result = sc.cwt_scalogram(y, FS, wavelet='mexh', vpo=4)
        self.assertGreater(result['power'].size, 0)

    def test_acf_dominant_period(self):
        t = _time()
        y = np.sin(2 * np.pi * 10 * t)          # 周期 0.1 s
        result = sc.autocorrelation(y, FS)
        self.assertIsNotNone(result['dominant_period'])
        self.assertAlmostEqual(result['dominant_period'], 0.1, delta=0.01)

    def test_detect_periodic_jumps(self):
        t = _time()
        y = np.zeros_like(t)
        for k in range(1, 4):                    # 每 0.5 s 阶跃 +1
            y[t >= 0.5 * k] += 1.0
        result = sc.detect_jumps(y, FS, sigma=6.0)
        self.assertEqual(int(np.size(result['indices'])), 3)
        self.assertGreaterEqual(result['periodic_score'], 0.8)
        np.testing.assert_allclose(result['times'], [0.5, 1.0, 1.5], atol=0.02)

    def test_jump_detection_is_quiet_on_clean_sine(self):
        y = np.sin(2 * np.pi * 5 * _time())
        result = sc.detect_jumps(y, FS, sigma=6.0)
        self.assertEqual(int(np.size(result['indices'])), 0)

    def test_prepare_series_fills_nan_and_detrends(self):
        y = np.arange(20, dtype=float)
        y[3] = np.nan
        out = sc.prepare_series(y, 'linear')
        self.assertTrue(np.all(np.isfinite(out)))
        self.assertLess(abs(float(np.mean(out))), 1e-6)

    def test_short_series_raises(self):
        with self.assertRaises(ValueError):
            sc.amplitude_spectrum([1.0, 2.0], FS)

    def test_spectrum_rows_export(self):
        y = np.sin(2 * np.pi * 20 * _time())
        rows = sc.spectrum_rows(sc.amplitude_spectrum(y, FS))
        self.assertGreater(len(rows), 4)
        self.assertEqual(len(rows[0]), 2)

    def test_inspect_series_features(self):
        t = _time()
        y = 2.0 * np.sin(2 * np.pi * 55 * t)
        feats = sc.inspect_series(y, FS, t)
        self.assertEqual(feats['n'], t.size)
        self.assertTrue(feats['uniform_sampling'])
        self.assertAlmostEqual(feats['dominant_freq'], 55.0, delta=2.0)
        self.assertGreater(feats['peak_snr_db'], 10.0)

    def test_recommend_lomb_for_nonuniform(self):
        feats = {
            'n': 1000, 'fs': 100.0, 'uniform_sampling': False, 'trend_ratio': 0.1,
            'var_ratio': 1.2, 'peak_snr_db': 3.0, 'n_jumps': 0,
            'jump_periodic_score': 0.0, 'dominant_freq': None,
        }
        recs = sc.recommend(feats)
        methods = [r['method'] for r in recs]
        self.assertIn('lomb', methods)
        self.assertEqual(methods[0], 'lomb')

    def test_recommend_jumps_and_tf(self):
        feats = {
            'n': 5000, 'fs': 200.0, 'uniform_sampling': True, 'trend_ratio': 0.2,
            'var_ratio': 5.0, 'peak_snr_db': 6.0, 'n_jumps': 4,
            'jump_periodic_score': 0.85, 'dominant_freq': 10.0,
        }
        recs = sc.recommend(feats)
        methods = [r['method'] for r in recs]
        self.assertIn('jumps', methods)
        self.assertIn('stft', methods)
        self.assertIn('cwt', methods)

    def test_recommend_short_series_fft(self):
        feats = {
            'n': 40, 'fs': 10.0, 'uniform_sampling': True, 'trend_ratio': 0.0,
            'var_ratio': 1.0, 'peak_snr_db': 20.0, 'n_jumps': 0,
            'jump_periodic_score': 0.0, 'dominant_freq': 3.0,
        }
        recs = sc.recommend(feats)
        self.assertEqual(recs[0]['method'], 'fft')


if __name__ == '__main__':
    unittest.main()
