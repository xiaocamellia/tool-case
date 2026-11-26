"""频谱 / 时频分析核心：纯 numpy/scipy 计算，不依赖 Qt。

职责边界
--------
* 对单列实数序列给出主流频域与时频分析：FFT 幅度谱、功率谱（Welch / 周期图）、
  Lomb-Scargle 非均匀采样谱、STFT 瀑布图、CWT 小波尺度图、自相关与跳点检测。
* 所有函数返回纯 dict / ndarray，供 ``spectrum_panel`` 绘图与测试直接消费。
* ``inspect_series`` + ``recommend`` 提供规则式「分析工具建议」：根据数据体检
  结果推荐方法、参数补丁与理由，面板可一键应用。
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from scipy import signal as sps

# ==========================================================================
# 常量与参数默认值
# ==========================================================================

#: 可用窗函数（scipy.get_window 可解析的名字）
WINDOWS: Tuple[str, ...] = (
    'hann', 'hamming', 'blackman', 'blackmanharris', 'flattop', 'bartlett', 'boxcar',
)

#: 去趋势方式
DETRENDS: Tuple[str, ...] = ('none', 'constant', 'linear')

#: 方法 key -> 界面短标签
METHOD_LABELS: Dict[str, str] = {
    'fft': 'FFT 幅度谱',
    'welch': '功率谱（Welch）',
    'periodogram': '功率谱（周期图）',
    'lomb': 'Lomb-Scargle 谱',
    'stft': '瀑布图（STFT 时频谱）',
    'cwt': '小波尺度图（CWT）',
    'acf': '自相关（ACF）',
    'jumps': '跳点 / 阶跃检测',
}

#: 小波类型
WAVELETS: Tuple[str, ...] = ('morlet', 'mexh')

#: 色图（matplotlib 内置）
COLORMAPS: Tuple[str, ...] = ('viridis', 'jet', 'magma', 'plasma', 'inferno', 'cividis', 'gray')

#: 参数默认值（面板持久化的基准）
DEFAULT_PARAMS: Dict[str, object] = {
    'fs': 1.0,            # 采样率 Hz
    'window': 'hann',
    'nperseg': 0,         # 0 = 自动
    'overlap_pct': 50,    # 重叠百分比
    'pad_factor': 1,      # 零填充倍数（1 = 不填充）
    'detrend': 'constant',
    'db_scale': True,
    'freq_min': 0.0,      # 0 = 自动（Nyquist 以下全带）
    'freq_max': 0.0,      # 0 = 自动
    'cmap': 'viridis',
    'db_range': 80.0,     # 时频图动态范围 dB
    'wavelet': 'morlet',
    'vpo': 8,             # 每倍频程小波尺度数（voices per octave）
    'acf_max_lag': 0,     # 0 = 自动
    'jump_sigma': 6.0,    # 跳点阈值（MAD 的 σ 倍数）
    'jump_min_gap': 5,    # 跳点最小间隔（采样点）
    'top_n': 5,           # 谱峰表行数
    'method': 'welch',
}

_EPS = 1e-12

# Morlet(w0=5) 与 Ricker 的 Fourier 周期 / 尺度换算系数
_MORLET_PERIOD_PER_SCALE = 4.0 * math.pi / (5.0 + math.sqrt(2.0 + 25.0))
_RICKER_PERIOD_PER_SCALE = 2.0 * math.pi / math.sqrt(2.5)


# ==========================================================================
# 数据预处理
# ==========================================================================

def prepare_series(values: Sequence[float], detrend: str = 'constant') -> np.ndarray:
    """清洗为 float64 一维序列：NaN/Inf 线性内插、按需去趋势。"""
    y = np.asarray(values, dtype=np.float64).ravel()
    if y.size == 0:
        return y
    bad = ~np.isfinite(y)
    if bad.any():
        if bad.all():
            return y
        idx = np.arange(y.size)
        y = y.copy()
        y[bad] = np.interp(idx[bad], idx[~bad], y[~bad])
    if detrend == 'constant':
        y = y - y.mean()
    elif detrend == 'linear':
        y = sps.detrend(y, type='linear')
    return y


def _resolve_nperseg(n: int, nperseg: int, window: str) -> int:
    """把 0/非法 nperseg 解析为合理长度；至少 8 点、不超过序列长。"""
    if nperseg and 0 < nperseg <= n:
        seg = int(nperseg)
    else:
        seg = min(n, max(256, n // 8))
        seg = min(seg, 8192)
        if window in ('hann', 'hamming', 'blackman', 'blackmanharris', 'flattop'):
            seg = max(seg, 16)
    return int(max(8, min(seg, n)))


def _resolve_noverlap(nperseg: int, overlap_pct: float) -> int:
    pct = min(max(float(overlap_pct), 0.0), 95.0)
    return int(min(nperseg - 1, round(nperseg * pct / 100.0)))


def _auto_nfft(n: int, nperseg: int, pad_factor: int) -> int:
    factor = max(1, int(pad_factor))
    if factor <= 1:
        return nperseg
    return int(min(max(nperseg * factor, nperseg), 1 << 22))


def _apply_freq_range(freq: np.ndarray, arrays: List[np.ndarray],
                      fmin: float, fmax: float
                      ) -> Tuple[np.ndarray, List[np.ndarray]]:
    """按 [fmin, fmax] 裁剪频轴与配套数组；0 表示不裁。"""
    mask = np.ones(freq.shape, dtype=bool)
    if fmin and fmin > 0:
        mask &= freq >= fmin
    if fmax and fmax > 0:
        mask &= freq <= fmax
    if not mask.any():
        mask[:] = True
    return freq[mask], [a[mask] for a in arrays]


def _peak_summary(freq: np.ndarray, mag: np.ndarray, top_n: int = 5) -> List[Dict[str, float]]:
    """在幅度/功率曲线上找显著峰，按幅值降序返回 Top-N。"""
    if freq.size < 3 or top_n <= 0:
        return []
    span = float(np.max(mag) - np.min(mag)) or 1.0
    height = float(np.min(mag) + 0.15 * span)
    prominence = max(0.1 * span, _EPS)
    idx, props = sps.find_peaks(mag, height=height, prominence=prominence)
    if idx.size == 0:
        return []
    order = np.argsort(mag[idx])[::-1][: int(top_n)]
    out = []
    for k in order:
        i = int(idx[k])
        out.append({
            'freq': float(freq[i]),
            'period': float(1.0 / freq[i]) if freq[i] > 0 else float('inf'),
            'mag': float(mag[i]),
            'prominence': float(props['prominences'][k]),
        })
    return out


# ==========================================================================
# 频谱估计
# ==========================================================================

def amplitude_spectrum(
    y: Sequence[float],
    fs: float,
    *,
    window: str = 'hann',
    nperseg: int = 0,
    pad_factor: int = 1,
    detrend: str = 'constant',
    freq_min: float = 0.0,
    freq_max: float = 0.0,
) -> Dict[str, object]:
    """单段加窗 FFT 幅度谱（单边、已去直流）。"""
    x = prepare_series(y, detrend)
    n = x.size
    if n < 4:
        raise ValueError('序列太短，至少需要 4 个采样点')
    fs = float(fs) if fs and fs > 0 else 1.0
    seg = _resolve_nperseg(n, nperseg, window)
    if seg < n:
        x = x[:seg]
        n = seg
    win = sps.get_window(window, n)
    nfft = _auto_nfft(n, n, pad_factor)
    spec = np.fft.rfft(x * win, n=nfft)
    freq = np.fft.rfftfreq(nfft, d=1.0 / fs)
    # 单边幅度：除以窗相干增益，双边→单边乘 2（直流除外）
    cg = win.sum() or 1.0
    amp = np.abs(spec) / cg
    if nfft % 2 == 0:
        amp[1:-1] *= 2.0
    else:
        amp[1:] *= 2.0
    freq, (amp,) = _apply_freq_range(freq, [amp], freq_min, freq_max)
    return {
        'kind': 'fft',
        'freq': freq,
        'amp': amp,
        'peaks': _peak_summary(freq, amp, top_n=5),
        'label': 'FFT 幅度谱',
        'ylabel': '幅度',
    }


def _psd_core(y, fs, *, window, nperseg, overlap_pct, detrend, use_welch, freq_min, freq_max):
    x = prepare_series(y, detrend)
    n = x.size
    if n < 8:
        raise ValueError('序列太短，至少需要 8 个采样点')
    fs = float(fs) if fs and fs > 0 else 1.0
    seg = _resolve_nperseg(n, nperseg, window)
    win = sps.get_window(window, seg)
    if use_welch and seg < n:
        noverlap = _resolve_noverlap(seg, overlap_pct)
        freq, psd = sps.welch(x, fs=fs, window=win, nperseg=seg,
                              noverlap=noverlap, detrend=False, scaling='density')
    else:
        win_n = sps.get_window(window, n)
        freq, psd = sps.periodogram(x, fs=fs, window=win_n, detrend=False,
                                    scaling='density')
    freq, (psd,) = _apply_freq_range(freq, [psd], freq_min, freq_max)
    return freq, psd


def welch_psd(
    y: Sequence[float],
    fs: float,
    *,
    window: str = 'hann',
    nperseg: int = 0,
    overlap_pct: float = 50.0,
    detrend: str = 'constant',
    freq_min: float = 0.0,
    freq_max: float = 0.0,
    top_n: int = 5,
) -> Dict[str, object]:
    """Welch 平均周期图功率谱密度（V²/Hz）。"""
    freq, psd = _psd_core(y, fs, window=window, nperseg=nperseg, overlap_pct=overlap_pct,
                          detrend=detrend, use_welch=True,
                          freq_min=freq_min, freq_max=freq_max)
    return {
        'kind': 'welch',
        'freq': freq,
        'psd': psd,
        'peaks': _peak_summary(freq, psd, top_n=top_n),
        'label': '功率谱（Welch）',
        'ylabel': 'PSD (V²/Hz)',
    }


def periodogram_psd(
    y: Sequence[float],
    fs: float,
    *,
    window: str = 'hann',
    detrend: str = 'constant',
    freq_min: float = 0.0,
    freq_max: float = 0.0,
    top_n: int = 5,
) -> Dict[str, object]:
    """单段周期图功率谱密度。"""
    freq, psd = _psd_core(y, fs, window=window, nperseg=0, overlap_pct=0.0,
                          detrend=detrend, use_welch=False,
                          freq_min=freq_min, freq_max=freq_max)
    return {
        'kind': 'periodogram',
        'freq': freq,
        'psd': psd,
        'peaks': _peak_summary(freq, psd, top_n=top_n),
        'label': '功率谱（周期图）',
        'ylabel': 'PSD (V²/Hz)',
    }


def lomb_scargle_psd(
    t: Sequence[float],
    y: Sequence[float],
    *,
    freq_max: float = 0.0,
    oversample: float = 4.0,
    freq_min: float = 0.0,
    top_n: int = 5,
) -> Dict[str, object]:
    """Lomb-Scargle 谱，适用于非均匀 / 缺采样数据（t 单位秒）。"""
    tt = np.asarray(t, dtype=np.float64).ravel()
    x = prepare_series(y, 'constant')
    if tt.size != x.size:
        raise ValueError('时间列与数据列长度不一致')
    ok = np.isfinite(tt)
    if not ok.all():
        tt, x = tt[ok], x[ok]
    order = np.argsort(tt)
    tt, x = tt[order], x[order]
    if x.size < 8:
        raise ValueError('序列太短，至少需要 8 个采样点')
    dt = np.diff(tt)
    dt = dt[np.isfinite(dt) & (dt > 0)]
    if dt.size == 0:
        raise ValueError('时间列需要单调递增')
    duration = float(tt[-1] - tt[0]) or float(dt.mean())
    fs_eff = 1.0 / float(np.median(dt))
    f_nyq = 0.5 * fs_eff
    f_max = min(float(freq_max) if freq_max and freq_max > 0 else f_nyq, f_nyq)
    f_min = float(freq_min) if freq_min and freq_min > 0 else max(0.5 / duration, f_max * 1e-4)
    n_freq = int(min(max(512, round(oversample * x.size / 2)), 65536))
    freq = np.linspace(f_min, f_max, n_freq)
    ang = 2.0 * math.pi * freq
    power = sps.lombscargle(tt - tt[0], x, ang, normalize=True)
    return {
        'kind': 'lomb',
        'freq': freq,
        'psd': power,
        'peaks': _peak_summary(freq, power, top_n=top_n),
        'label': 'Lomb-Scargle 谱',
        'ylabel': '归一化功率',
    }


# ==========================================================================
# 时频分析
# ==========================================================================

def stft_spectrogram(
    y: Sequence[float],
    fs: float,
    *,
    window: str = 'hann',
    nperseg: int = 0,
    overlap_pct: float = 75.0,
    detrend: str = 'constant',
    freq_min: float = 0.0,
    freq_max: float = 0.0,
) -> Dict[str, object]:
    """STFT 复谱（瀑布图数据源）。返回 t、f 与 |Z|（幅度）。"""
    x = prepare_series(y, detrend)
    n = x.size
    if n < 16:
        raise ValueError('序列太短，至少需要 16 个采样点')
    fs = float(fs) if fs and fs > 0 else 1.0
    seg = _resolve_nperseg(n, nperseg, window)
    win = sps.get_window(window, seg)
    noverlap = _resolve_noverlap(seg, overlap_pct)
    f, t, zxx = sps.stft(x, fs=fs, window=win, nperseg=seg,
                         noverlap=noverlap, detrend=False, boundary=None, padded=True)
    mag = np.abs(zxx)
    f, (mag,) = _apply_freq_range(f, [mag], freq_min, freq_max)
    return {
        'kind': 'stft',
        't': t,
        'freq': f,
        'mag': mag,          # shape: (n_freq, n_time)
        'label': '瀑布图（STFT 时频谱）',
    }


def _cwt_scales_and_freqs(n: int, fs: float, wavelet: str, vpo: int,
                          fmin: float, fmax: float) -> Tuple[np.ndarray, np.ndarray]:
    """按目标频带生成尺度序列（采样点单位）与对应频率。"""
    vpo = int(min(max(vpo, 2), 32))
    period_per_scale = (_MORLET_PERIOD_PER_SCALE if wavelet == 'morlet'
                        else _RICKER_PERIOD_PER_SCALE)
    nyq = 0.5 * fs
    f_hi = min(float(fmax) if fmax and fmax > 0 else nyq, nyq)
    f_lo = float(fmin) if fmin and fmin > 0 else max(fs / max(n, 8), f_hi * 1e-3)
    f_lo = max(f_lo, fs / max(n, 8))
    if f_lo >= f_hi:
        f_lo = f_hi / 8.0
    s_min = (fs / f_hi) / period_per_scale
    s_max = (fs / f_lo) / period_per_scale
    s_min = max(s_min, 0.5)
    s_max = min(s_max, n / 2.0)
    if s_max <= s_min:
        s_max = s_min * 4.0
    octaves = math.log2(s_max / s_min)
    n_scales = int(min(max(math.ceil(octaves * vpo) + 1, 8), 96))
    scales = s_min * 2.0 ** (np.arange(n_scales) / float(vpo))
    freqs = fs / (period_per_scale * scales)
    return scales, freqs


def cwt_scalogram(
    y: Sequence[float],
    fs: float,
    *,
    wavelet: str = 'morlet',
    vpo: int = 8,
    freq_min: float = 0.0,
    freq_max: float = 0.0,
) -> Dict[str, object]:
    """连续小波变换尺度图（频域实现，Morlet / Mexican-hat）。"""
    x = prepare_series(y, 'constant')
    n = x.size
    if n < 16:
        raise ValueError('序列太短，至少需要 16 个采样点')
    fs = float(fs) if fs and fs > 0 else 1.0
    if wavelet not in WAVELETS:
        raise ValueError(f'不支持的小波类型: {wavelet}')
    scales, freqs = _cwt_scales_and_freqs(n, fs, wavelet, vpo, freq_min, freq_max)
    yf = np.fft.rfft(x)
    w = 2.0 * math.pi * np.fft.rfftfreq(n)          # rad / sample
    power = np.empty((scales.size, n), dtype=np.float64)
    for i, s in enumerate(scales):
        sw = s * w
        if wavelet == 'morlet':
            psi = (math.pi ** -0.25) * np.exp(-0.5 * (sw - 5.0) ** 2)
        else:
            psi = ((2.0 / math.sqrt(3.0)) * (math.pi ** -0.25)
                   * (sw ** 2) * np.exp(-0.5 * sw ** 2))
        coef = np.fft.irfft(yf * np.conj(psi), n)
        power[i] = (coef ** 2) * math.sqrt(s)
    # 时频图按时间降采样到 ~800 列，控制绘图体积
    max_cols = 800
    if n > max_cols:
        step = int(math.ceil(n / max_cols))
        power = power[:, ::step]
        t = np.arange(power.shape[1]) * step / fs
    else:
        t = np.arange(n) / fs
    return {
        'kind': 'cwt',
        't': t,
        'freq': freqs,
        'power': power,      # shape: (n_scales, n_time)
        'label': '小波尺度图（CWT）',
    }


# ==========================================================================
# 自相关与跳点
# ==========================================================================

def autocorrelation(
    y: Sequence[float],
    fs: float = 1.0,
    *,
    max_lag: int = 0,
) -> Dict[str, object]:
    """归一化自相关函数 + 主周期估计（首个显著正峰）。"""
    x = prepare_series(y, 'constant')
    n = x.size
    if n < 8:
        raise ValueError('序列太短，至少需要 8 个采样点')
    fs = float(fs) if fs and fs > 0 else 1.0
    lag_max = int(max_lag) if max_lag and max_lag > 0 else min(n - 1, max(64, n // 4))
    lag_max = int(min(lag_max, n - 1))
    var = float(np.dot(x, x))
    if var <= _EPS:
        raise ValueError('序列恒定，自相关无意义')
    full = np.correlate(x, x, mode='full')[n - 1:n + lag_max]
    acf = full / var
    lags = np.arange(acf.size)
    dom_period = None
    if acf.size > 3:
        rel = max(0.15 * float(acf.max()), 0.05)
        idx, _props = sps.find_peaks(acf[1:], height=rel, distance=max(1, lag_max // 50))
        if idx.size:
            dom_lag = int(idx[0]) + 1
            dom_period = dom_lag / fs
    return {
        'kind': 'acf',
        'lag': lags / fs,
        'acf': acf,
        'dominant_period': dom_period,
        'label': '自相关（ACF）',
    }


def detect_jumps(
    y: Sequence[float],
    fs: float = 1.0,
    *,
    sigma: float = 6.0,
    min_gap: int = 5,
) -> Dict[str, object]:
    """基于一阶差分 MAD 的跳点/阶跃检测，并给出间隔规律性评分。"""
    x = np.asarray(y, dtype=np.float64).ravel()
    ok = np.isfinite(x)
    if not ok.all():
        idx = np.arange(x.size)
        x = np.where(ok, x, np.interp(idx, idx[ok], x[ok]))
    n = x.size
    if n < 8:
        raise ValueError('序列太短，至少需要 8 个采样点')
    fs = float(fs) if fs and fs > 0 else 1.0
    d = np.diff(x)
    med = float(np.median(d))
    mad = float(np.median(np.abs(d - med)))
    robust_sigma = 1.4826 * mad
    if robust_sigma <= _EPS:
        robust_sigma = float(np.std(d)) or 1.0
    thresh = max(float(sigma), 1.0) * robust_sigma
    cand = np.where(np.abs(d - med) > thresh)[0] + 1   # 跳变发生后的采样序号
    merged: List[int] = []
    min_gap = max(1, int(min_gap))
    for i in cand:
        if not merged or (i - merged[-1]) >= min_gap:
            merged.append(int(i))
        elif abs(x[i] - x[merged[-1]]) > abs(x[merged[-1]] - x[merged[-1] - 1]):
            merged[-1] = int(i)
    jumps = np.asarray(merged, dtype=int)
    intervals = np.diff(jumps) / fs if jumps.size > 1 else np.empty(0)
    periodic_score = 0.0
    if intervals.size >= 2:
        mean_i = float(np.mean(intervals))
        if mean_i > 0:
            cv = float(np.std(intervals)) / mean_i
            periodic_score = float(max(0.0, 1.0 - min(cv, 1.0)))
    return {
        'kind': 'jumps',
        'indices': jumps,
        'times': jumps / fs,
        'values': x[jumps] if jumps.size else np.empty(0),
        'intervals': intervals,
        'periodic_score': periodic_score,
        'threshold': thresh,
        'label': '跳点 / 阶跃检测',
    }


# ==========================================================================
# 数据体检与分析建议
# ==========================================================================

def inspect_series(
    y: Sequence[float],
    fs: Optional[float] = None,
    t: Optional[Sequence[float]] = None,
) -> Dict[str, object]:
    """对序列做轻量体检，为 recommend() 提供特征。"""
    x = np.asarray(y, dtype=np.float64).ravel()
    ok = np.isfinite(x)
    n = int(x.size)
    nan_count = int((~ok).sum())
    if ok.sum() >= 8:
        xf = x[ok]
    else:
        xf = x
    feats: Dict[str, object] = {
        'n': n,
        'nan_count': nan_count,
        'fs': float(fs) if fs and fs > 0 else None,
        'duration': None,
        'dt_cv': 0.0,
        'uniform_sampling': True,
        'trend_ratio': 0.0,
        'var_ratio': 1.0,
        'dominant_freq': None,
        'peak_snr_db': 0.0,
        'n_jumps': 0,
        'jump_periodic_score': 0.0,
    }
    if t is not None:
        tt = np.asarray(t, dtype=np.float64).ravel()
        if tt.size == n:
            dt = np.diff(tt[np.isfinite(tt)])
            dt = dt[dt > 0]
            if dt.size >= 4:
                feats['dt_cv'] = float(np.std(dt) / (np.mean(dt) + _EPS))
                feats['uniform_sampling'] = bool(feats['dt_cv'] < 0.02)
                feats['duration'] = float(tt[-1] - tt[0])
                if feats['fs'] is None:
                    feats['fs'] = 1.0 / float(np.median(dt))
    fs_eff = feats['fs'] or 1.0
    if feats['duration'] is None:
        feats['duration'] = n / fs_eff
    if xf.size >= 16:
        k = max(1, xf.size // 10)
        head, tail = float(np.mean(xf[:k])), float(np.mean(xf[-k:]))
        feats['trend_ratio'] = abs(tail - head) / (float(np.std(xf)) + _EPS)
        half = xf.size // 2
        v1 = float(np.var(xf[:half])) + _EPS
        v2 = float(np.var(xf[half:])) + _EPS
        feats['var_ratio'] = max(v1, v2) / min(v1, v2)
        try:
            spec = amplitude_spectrum(xf, fs_eff)
            mag = np.asarray(spec['amp'])
            freq = np.asarray(spec['freq'])
            if mag.size > 4:
                i = int(np.argmax(mag))
                feats['dominant_freq'] = float(freq[i])
                floor = float(np.median(mag)) + _EPS
                feats['peak_snr_db'] = float(10.0 * math.log10((mag[i] + _EPS) / floor))
        except (ValueError, ZeroDivisionError):
            pass
        try:
            jumps = detect_jumps(xf, fs_eff)
            feats['n_jumps'] = int(np.size(jumps['indices']))
            feats['jump_periodic_score'] = float(jumps['periodic_score'])
        except ValueError:
            pass
    return feats


def recommend(features: Dict[str, object]) -> List[Dict[str, object]]:
    """规则式建议：返回 [{method, title, reason, params}, ...]（按优先级排序）。"""
    n = int(features.get('n') or 0)
    uniform = bool(features.get('uniform_sampling', True))
    trend = float(features.get('trend_ratio') or 0.0)
    var_ratio = float(features.get('var_ratio') or 1.0)
    snr = float(features.get('peak_snr_db') or 0.0)
    n_jumps = int(features.get('n_jumps') or 0)
    jump_periodic = float(features.get('jump_periodic_score') or 0.0)
    out: List[Dict[str, object]] = []

    if n < 64:
        out.append({
            'method': 'fft',
            'title': '数据很短：直接看 FFT 幅度谱',
            'reason': f'仅 {n} 点，分段平均（Welch）没有统计意义，单段 FFT 最合适。',
            'params': {'method': 'fft', 'nperseg': 0, 'pad_factor': 8},
        })

    if not uniform:
        out.append({
            'method': 'lomb',
            'title': '采样不均匀：优先 Lomb-Scargle 谱',
            'reason': '时间列抖动明显，直接 FFT 会产生混叠假峰；Lomb-Scargle 可直接用真实时间戳。',
            'params': {'method': 'lomb', 'oversample': 4},
        })

    if trend > 1.0:
        out.append({
            'method': 'welch',
            'title': '存在明显趋势：先去趋势再看功率谱',
            'reason': f'首尾均值差约为标准差的 {trend:.1f} 倍，趋势会把能量压进低频段。',
            'params': {'method': 'welch', 'detrend': 'linear', 'nperseg': 0},
        })

    if n_jumps >= 2 and jump_periodic >= 0.6:
        out.append({
            'method': 'jumps',
            'title': '疑似周期性跳点：跳点检测 + 自相关',
            'reason': f'检出 {n_jumps} 个跳点且间隔规律性 {jump_periodic:.0%}，'
                      '建议在时域标注跳点并用 ACF 验证周期。',
            'params': {'method': 'jumps', 'jump_sigma': 6.0},
        })
    elif n_jumps >= 1:
        out.append({
            'method': 'jumps',
            'title': '存在跳点/阶跃：跳点检测',
            'reason': f'检出 {n_jumps} 个突变点，先排除跳点再做频谱，避免宽频泄漏。',
            'params': {'method': 'jumps', 'jump_sigma': 6.0},
        })

    non_stationary = var_ratio > 3.0
    if non_stationary and n >= 256:
        out.append({
            'method': 'stft',
            'title': '能量随时间变化：瀑布图 + 小波尺度图',
            'reason': f'前后半段方差比 {var_ratio:.1f}，信号非平稳，整体频谱会掩盖时变结构。',
            'params': {'method': 'stft', 'overlap_pct': 75, 'nperseg': 0},
        })
        out.append({
            'method': 'cwt',
            'title': '瞬态/频率漂移：CWT 小波尺度图',
            'reason': '小波多分辨率兼顾时间与频率定位，适合看啁啾、间歇振荡与瞬态。',
            'params': {'method': 'cwt', 'wavelet': 'morlet', 'vpo': 8},
        })

    if snr >= 10.0 and n >= 64:
        out.append({
            'method': 'fft',
            'title': '存在强单频振荡：FFT 幅度谱精确定频',
            'reason': f'谱峰高出底噪约 {snr:.0f} dB，加窗 FFT + 零填充可给出精确频率与谐波。',
            'params': {'method': 'fft', 'window': 'hann', 'pad_factor': 8},
        })
    elif n >= 256 and not non_stationary:
        out.append({
            'method': 'welch',
            'title': '平稳随机信号：Welch 功率谱',
            'reason': '分段平均可显著降低谱方差，适合估计宽带噪声背景下的主频与能量分布。',
            'params': {'method': 'welch', 'overlap_pct': 50, 'nperseg': 0},
        })

    if n >= 128:
        out.append({
            'method': 'acf',
            'title': '确认周期性：自相关 ACF',
            'reason': 'ACF 对周期性最直观：等间隔重复出现的峰对应周期；可与谱峰周期互相印证。',
            'params': {'method': 'acf', 'acf_max_lag': 0},
        })

    if not out:
        out.append({
            'method': 'welch',
            'title': '默认从 Welch 功率谱开始',
            'reason': '先看整体能量分布，再按时频结构细化。',
            'params': {'method': 'welch'},
        })
    # 去掉重复 method，保持推荐条数可读
    seen = set()
    uniq = []
    for item in out:
        if item['method'] in seen:
            continue
        seen.add(item['method'])
        uniq.append(item)
    return uniq[:5]


# ==========================================================================
# 导出辅助
# ==========================================================================

def spectrum_rows(result: Dict[str, object]) -> List[Tuple[float, ...]]:
    """把频谱类结果展开为可导出 CSV 的行（freq + 幅值/功率）。"""
    kind = result.get('kind')
    if kind in ('fft',):
        return [(float(f), float(a)) for f, a in zip(result['freq'], result['amp'])]
    if kind in ('welch', 'periodogram', 'lomb'):
        return [(float(f), float(p)) for f, p in zip(result['freq'], result['psd'])]
    if kind == 'acf':
        return [(float(lag), float(a)) for lag, a in zip(result['lag'], result['acf'])]
    return []
