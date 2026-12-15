"""Atmospheric refraction correction for radar range measurements.

The module implements the *range-delay* part of tropospheric refraction:

* ITU-R P.453 radio refractivity
  ``N = 77.6 * P / T + 3.73e5 * e / T**2`` (P and e in hPa, T in K);
* the ICAO typical-condition refractivity table from the source material
  (附录 B), interpolated in log(N) versus altitude;
* an exponential refractivity profile ``N(h) = N_site * exp(-(h-h0)/H)`` for
  locally measured surface weather (default scale height 8 km);
* an effective-Earth-radius (k-factor) ray geometry so that a slant path
  through the curved atmosphere is integrated, not approximated as a
  horizontal layer;
* two correction models:

  - ``path_integral`` (recommended): ``delay = 1e-6 * integral(N ds)`` along
    the radar-to-target path;
  - ``refractivity_at_target`` (附录 B simplified form): ``delay = N(h_t) * R
    * 1e-6``.

The radar range derived from round-trip delay is ``R_meas = c*tau/2 =
integral(n ds)``; therefore the two-way factor cancels and the geometric
range is ``R_true = R_meas - delay``.  In other words, atmospheric delay
makes radar-reported range *too large* and the delay is subtracted.
This also applies to TDD transponding pseudo-code ranging once the fixed
transponder/TDD turnaround delay has been removed from the measured range;
that hardware delay is a separate system calibration, not an atmospheric
term.

Attenuation (rain/oxygen/water-vapour absorption) changes SNR and detection
range, not the reported range value, and is deliberately not included here.

Frequency: the radio refractivity used for range delay is effectively
non-dispersive in the microwave/millimetre-wave bands, including Ka
(26.5-40 GHz).  Frequency-dependent complex refractivity matters mainly for
attenuation and the small dispersion near absorption lines (22.2 GHz water
vapour, 60 GHz oxygen); the range-delay correction still uses the same N.
Use ITU-R P.676 complex refractivity/group index if a frequency-resolved
dispersion correction is explicitly required.
"""

from __future__ import annotations

import math

import numpy as np

SPEED_OF_LIGHT_M_S = 299_792_458.0
EARTH_RADIUS_M = 6_371_000.0
DEFAULT_SCALE_HEIGHT_M = 8_000.0
DEFAULT_RELATIVE_HUMIDITY_PCT = 60.0
MIN_K_FACTOR = 1.0
MAX_K_FACTOR = 5.0

# 附录 B / ICAO typical-condition table (conventional refractivity column).
ICAO_ALTITUDE_KM = np.asarray([0.0, 1.0, 3.0, 10.0, 20.0, 50.0])
ICAO_PRESSURE_HPA = np.asarray([1013.0, 893.0, 701.0, 262.0, 55.0, 0.8])
ICAO_TEMPERATURE_C = np.asarray([15.0, 8.5, -4.5, -50.3, -56.3, -9.5])
ICAO_WATER_VAPOUR_HPA = np.asarray([10.2, 6.5, 2.6, 0.04, 0.0, 0.0])
ICAO_REFRACTIVITY_N = np.asarray([318.82, 276.77, 216.05, 91.59, 19.70, 0.236])

# Convenience location presets.  Altitudes are approximate station elevations
# (metres above mean sea level) and are always user-editable; latitude and
# longitude are recorded for traceability but do not enter the refractivity
# formula.  Use the measured station altitude whenever available.
SITE_PRESETS = (
    {'name': '北京', 'latitude': 39.90, 'longitude': 116.41, 'altitude_m': 44.0},
    {'name': '上海', 'latitude': 31.23, 'longitude': 121.47, 'altitude_m': 4.0},
    {'name': '广州', 'latitude': 23.13, 'longitude': 113.26, 'altitude_m': 21.0},
    {'name': '深圳', 'latitude': 22.54, 'longitude': 114.06, 'altitude_m': 6.0},
    {'name': '成都', 'latitude': 30.57, 'longitude': 104.07, 'altitude_m': 500.0},
    {'name': '重庆', 'latitude': 29.56, 'longitude': 106.55, 'altitude_m': 250.0},
    {'name': '西安', 'latitude': 34.34, 'longitude': 108.94, 'altitude_m': 400.0},
    {'name': '武汉', 'latitude': 30.59, 'longitude': 114.31, 'altitude_m': 30.0},
    {'name': '南京', 'latitude': 32.06, 'longitude': 118.80, 'altitude_m': 10.0},
    {'name': '杭州', 'latitude': 30.27, 'longitude': 120.15, 'altitude_m': 10.0},
    {'name': '哈尔滨', 'latitude': 45.80, 'longitude': 126.53, 'altitude_m': 145.0},
    {'name': '沈阳', 'latitude': 41.80, 'longitude': 123.43, 'altitude_m': 50.0},
    {'name': '乌鲁木齐', 'latitude': 43.83, 'longitude': 87.62, 'altitude_m': 800.0},
    {'name': '拉萨', 'latitude': 29.65, 'longitude': 91.14, 'altitude_m': 3650.0},
    {'name': '昆明', 'latitude': 24.88, 'longitude': 102.83, 'altitude_m': 1890.0},
    {'name': '兰州', 'latitude': 36.06, 'longitude': 103.83, 'altitude_m': 1520.0},
    {'name': '敦煌', 'latitude': 40.14, 'longitude': 94.66, 'altitude_m': 1139.0},
    {'name': '敦煌（试验场）', 'latitude': 40.14, 'longitude': 94.66, 'altitude_m': 4500.0},
    {'name': '酒泉', 'latitude': 39.74, 'longitude': 98.49, 'altitude_m': 1477.0},
    {'name': '嘉峪关', 'latitude': 39.77, 'longitude': 98.29, 'altitude_m': 1620.0},
    {'name': '张掖', 'latitude': 38.93, 'longitude': 100.45, 'altitude_m': 1480.0},
    {'name': '武威', 'latitude': 37.93, 'longitude': 102.64, 'altitude_m': 1530.0},
    {'name': '金昌', 'latitude': 38.52, 'longitude': 102.19, 'altitude_m': 1500.0},
    {'name': '玉门', 'latitude': 40.29, 'longitude': 97.05, 'altitude_m': 1500.0},
    {'name': '瓜州', 'latitude': 40.52, 'longitude': 95.78, 'altitude_m': 1170.0},
    {'name': '格尔木', 'latitude': 36.40, 'longitude': 94.90, 'altitude_m': 2815.0},
    {'name': '德令哈', 'latitude': 37.37, 'longitude': 97.37, 'altitude_m': 2980.0},
    {'name': '哈密', 'latitude': 42.83, 'longitude': 93.51, 'altitude_m': 740.0},
    {'name': '吐鲁番', 'latitude': 42.95, 'longitude': 89.19, 'altitude_m': 30.0},
    {'name': '库尔勒', 'latitude': 41.76, 'longitude': 86.15, 'altitude_m': 930.0},
    {'name': '阿克苏', 'latitude': 41.17, 'longitude': 80.26, 'altitude_m': 1100.0},
    {'name': '喀什', 'latitude': 39.47, 'longitude': 75.99, 'altitude_m': 1290.0},
    {'name': '和田', 'latitude': 37.11, 'longitude': 79.92, 'altitude_m': 1370.0},
    {'name': '中卫', 'latitude': 37.50, 'longitude': 105.20, 'altitude_m': 1225.0},
    {'name': '阿拉善左旗', 'latitude': 38.83, 'longitude': 105.67, 'altitude_m': 1550.0},
    {'name': '额济纳旗', 'latitude': 41.95, 'longitude': 101.07, 'altitude_m': 940.0},
    {'name': '日喀则', 'latitude': 29.27, 'longitude': 88.88, 'altitude_m': 3840.0},
    {'name': '那曲', 'latitude': 31.48, 'longitude': 92.05, 'altitude_m': 4500.0},
    {'name': '林芝', 'latitude': 29.65, 'longitude': 94.36, 'altitude_m': 3000.0},
    {'name': '昌都', 'latitude': 31.14, 'longitude': 97.17, 'altitude_m': 3240.0},
    {'name': '西宁', 'latitude': 36.62, 'longitude': 101.78, 'altitude_m': 2260.0},
    {'name': '银川', 'latitude': 38.49, 'longitude': 106.23, 'altitude_m': 1100.0},
    {'name': '呼和浩特', 'latitude': 40.84, 'longitude': 111.75, 'altitude_m': 1050.0},
    {'name': '太原', 'latitude': 37.87, 'longitude': 112.55, 'altitude_m': 800.0},
    {'name': '石家庄', 'latitude': 38.04, 'longitude': 114.51, 'altitude_m': 80.0},
    {'name': '郑州', 'latitude': 34.75, 'longitude': 113.63, 'altitude_m': 110.0},
    {'name': '济南', 'latitude': 36.65, 'longitude': 117.12, 'altitude_m': 50.0},
    {'name': '青岛', 'latitude': 36.07, 'longitude': 120.38, 'altitude_m': 20.0},
    {'name': '合肥', 'latitude': 31.82, 'longitude': 117.23, 'altitude_m': 30.0},
    {'name': '南昌', 'latitude': 28.68, 'longitude': 115.86, 'altitude_m': 25.0},
    {'name': '长沙', 'latitude': 28.23, 'longitude': 112.94, 'altitude_m': 50.0},
    {'name': '福州', 'latitude': 26.07, 'longitude': 119.30, 'altitude_m': 20.0},
    {'name': '厦门', 'latitude': 24.48, 'longitude': 118.09, 'altitude_m': 20.0},
    {'name': '南宁', 'latitude': 22.82, 'longitude': 108.32, 'altitude_m': 80.0},
    {'name': '海口', 'latitude': 20.04, 'longitude': 110.20, 'altitude_m': 15.0},
    {'name': '三亚', 'latitude': 18.25, 'longitude': 109.51, 'altitude_m': 7.0},
    {'name': '贵阳', 'latitude': 26.65, 'longitude': 106.63, 'altitude_m': 1100.0},
    {'name': '香港', 'latitude': 22.32, 'longitude': 114.17, 'altitude_m': 30.0},
    {'name': '澳门', 'latitude': 22.20, 'longitude': 113.55, 'altitude_m': 10.0},
    {'name': '台北', 'latitude': 25.03, 'longitude': 121.57, 'altitude_m': 10.0},
)
SITE_BY_NAME = {preset['name']: preset for preset in SITE_PRESETS}

MODEL_PATH_INTEGRAL = 'path_integral'
MODEL_REFRACTIVITY_AT_TARGET = 'refractivity_at_target'
MODEL_CHOICES = (
    ('路径积分（推荐）', MODEL_PATH_INTEGRAL),
    ('折射率×距离（简化）', MODEL_REFRACTIVITY_AT_TARGET),
)

WEATHER_STANDARD = 'standard'
WEATHER_MANUAL = 'manual'

DEFAULT_ATMOSPHERE_CONFIG = {
    'enabled': False,
    'model': MODEL_PATH_INTEGRAL,
    'site_name': '自定义',
    'site_altitude_m': 0.0,
    'site_latitude': None,
    'site_longitude': None,
    'weather_mode': WEATHER_STANDARD,
    'temperature_c': 15.0,
    'pressure_hpa': 1013.25,
    'relative_humidity_pct': DEFAULT_RELATIVE_HUMIDITY_PCT,
    'target_altitude_m': None,
    'scale_height_m': DEFAULT_SCALE_HEIGHT_M,
}


def icao_standard_atmosphere(altitude_m):
    """Return ``(pressure_hPa, temperature_C)`` from the ICAO standard atmosphere.

    Valid for the troposphere and lower stratosphere (0-32 km), which covers
    radar targets handled by this tool.
    """
    altitude_m = float(altitude_m)
    h = min(max(altitude_m, 0.0), 32_000.0)
    if h <= 11_000.0:
        temperature_k = 288.15 - 0.0065 * h
        pressure_pa = 101_325.0 * (temperature_k / 288.15) ** 5.2558797
    elif h <= 20_000.0:
        temperature_k = 216.65
        pressure_pa = 22_632.06 * math.exp(-(h - 11_000.0) / 6_341.62)
    else:
        temperature_k = 216.65 + 0.001 * (h - 20_000.0)
        pressure_pa = 5_474.89 * (216.65 / temperature_k) ** 34.1632
    return pressure_pa / 100.0, temperature_k - 273.15


def standard_surface_weather(altitude_m):
    """ICAO standard-atmosphere surface weather used as the default."""
    pressure_hpa, temperature_c = icao_standard_atmosphere(altitude_m)
    return {
        'pressure_hpa': pressure_hpa,
        'temperature_c': temperature_c,
        'relative_humidity_pct': DEFAULT_RELATIVE_HUMIDITY_PCT,
    }


def saturation_vapour_pressure_hpa(temperature_c):
    """Saturation water-vapour pressure over water (Magnus formula, hPa)."""
    t = float(temperature_c)
    if t <= -243.12:
        raise ValueError('温度超出饱和水汽压公式适用范围')
    return 6.112 * math.exp(17.62 * t / (243.12 + t))


def refractivity_from_weather(pressure_hpa, temperature_c, relative_humidity_pct):
    """Radio refractivity N from surface weather (ITU-R P.453 conventional form)."""
    pressure = float(pressure_hpa)
    temperature = float(temperature_c)
    humidity = float(relative_humidity_pct)
    if not all(np.isfinite([pressure, temperature, humidity])):
        raise ValueError('气象参数必须是有限数值')
    if pressure <= 0.0:
        raise ValueError('气压必须大于 0 hPa')
    if temperature <= -100.0 or temperature >= 100.0:
        raise ValueError('温度超出可用范围（-100 ~ 100 °C）')
    humidity = min(max(humidity, 0.0), 100.0)
    t_kelvin = temperature + 273.15
    vapour_pressure = (
        humidity / 100.0 * saturation_vapour_pressure_hpa(temperature)
    )
    refr = (
        77.6 * pressure / t_kelvin
        + 3.73e5 * vapour_pressure / (t_kelvin * t_kelvin)
    )
    return float(refr)


def _icao_table_refractivity(altitude_m):
    """Log-linear interpolation of the appendix-B conventional N table."""
    h = np.asarray(altitude_m, dtype=float)
    clipped = np.clip(h, 0.0, 50_000.0) / 1000.0
    log_n = np.interp(clipped, ICAO_ALTITUDE_KM, np.log(ICAO_REFRACTIVITY_N))
    result = np.exp(log_n)
    return np.where(h > 50_000.0, 0.0, result)


def site_preset(name):
    """Return a location preset dict or ``None`` for ``自定义``/unknown names."""
    return SITE_BY_NAME.get(name)


def normalize_atmosphere_config(config=None):
    """Validate/normalise an atmosphere configuration to plain Python values."""
    if config is None:
        config = {}
    if not isinstance(config, dict):
        raise ValueError('大气修正配置必须是字典')
    merged = dict(DEFAULT_ATMOSPHERE_CONFIG)
    for key in DEFAULT_ATMOSPHERE_CONFIG:
        if key in config:
            merged[key] = config[key]

    enabled = bool(merged['enabled'])
    model = str(merged['model'] or MODEL_PATH_INTEGRAL)
    if model not in (MODEL_PATH_INTEGRAL, MODEL_REFRACTIVITY_AT_TARGET):
        raise ValueError(f'不支持的大气修正模型: {model}')

    def finite_float(value, label, default):
        if value is None or value == '':
            return float(default)
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f'{label}必须是数值') from exc
        if not np.isfinite(number):
            raise ValueError(f'{label}必须是有限数值')
        return number

    site_name = str(merged.get('site_name') or '自定义')
    preset = site_preset(site_name) or {}
    requested_altitude = config.get('site_altitude_m')
    if requested_altitude is None or requested_altitude == '':
        requested_altitude = preset.get('altitude_m', 0.0)
    altitude = finite_float(requested_altitude, '雷达站海拔', 0.0)
    if not -500.0 <= altitude <= 9_000.0:
        raise ValueError('雷达站海拔应在 -500 ~ 9000 m 之间')
    latitude = merged.get('site_latitude')
    longitude = merged.get('site_longitude')
    if latitude is None and 'latitude' in preset:
        latitude = preset['latitude']
    if longitude is None and 'longitude' in preset:
        longitude = preset['longitude']
    latitude = None if latitude is None else finite_float(
        latitude, '站点纬度', 0.0
    )
    longitude = None if longitude is None else finite_float(
        longitude, '站点经度', 0.0
    )

    weather_mode = str(merged.get('weather_mode') or WEATHER_STANDARD)
    if weather_mode not in (WEATHER_STANDARD, WEATHER_MANUAL):
        raise ValueError(f'不支持的气象来源: {weather_mode}')
    if weather_mode == WEATHER_STANDARD:
        standard = standard_surface_weather(altitude)
        temperature = standard['temperature_c']
        pressure = standard['pressure_hpa']
        humidity = standard['relative_humidity_pct']
    else:
        temperature = finite_float(merged.get('temperature_c'), '地面温度', 15.0)
        pressure = finite_float(merged.get('pressure_hpa'), '地面气压', 1013.25)
        humidity = finite_float(
            merged.get('relative_humidity_pct'),
            '相对湿度',
            DEFAULT_RELATIVE_HUMIDITY_PCT,
        )
        if not -80.0 <= temperature <= 60.0:
            raise ValueError('地面温度应在 -80 ~ 60 °C 之间')
        if not 100.0 <= pressure <= 1_200.0:
            raise ValueError('地面气压应在 100 ~ 1200 hPa 之间')
        if not 0.0 <= humidity <= 100.0:
            raise ValueError('相对湿度应在 0 ~ 100 % 之间')

    target_value = merged.get('target_altitude_m')
    if target_value is None or target_value == '':
        target_altitude = None
    else:
        target_altitude = finite_float(target_value, '目标海拔', 0.0)
        if not -500.0 <= target_altitude <= 30_000.0:
            raise ValueError('目标海拔应在 -500 ~ 30000 m 之间')

    scale_height = finite_float(
        merged.get('scale_height_m'), '折射率标高', DEFAULT_SCALE_HEIGHT_M
    )
    if not 1_000.0 <= scale_height <= 20_000.0:
        raise ValueError('折射率标高应在 1000 ~ 20000 m 之间')

    return {
        'enabled': enabled,
        'model': model,
        'site_name': site_name,
        'site_altitude_m': altitude,
        'site_latitude': latitude,
        'site_longitude': longitude,
        'weather_mode': weather_mode,
        'temperature_c': temperature,
        'pressure_hpa': pressure,
        'relative_humidity_pct': humidity,
        'target_altitude_m': target_altitude,
        'scale_height_m': scale_height,
    }


class AtmosphereProfile:
    """Refractivity profile N(h) plus the effective-Earth-radius k-factor."""

    __slots__ = (
        'mode', 'site_altitude_m', 'n_site', 'k_factor', 'scale_height_m',
        'weather_mode', 'temperature_c', 'pressure_hpa',
        'relative_humidity_pct',
    )

    def __init__(
        self, *, mode, site_altitude_m, n_site, k_factor, scale_height_m,
        weather_mode, temperature_c, pressure_hpa, relative_humidity_pct,
    ):
        self.mode = mode
        self.site_altitude_m = float(site_altitude_m)
        self.n_site = float(n_site)
        self.k_factor = float(k_factor)
        self.scale_height_m = float(scale_height_m)
        self.weather_mode = weather_mode
        self.temperature_c = float(temperature_c)
        self.pressure_hpa = float(pressure_hpa)
        self.relative_humidity_pct = float(relative_humidity_pct)

    def refractivity(self, heights_m):
        """Vectorised N at geometric heights (metres above mean sea level)."""
        heights = np.asarray(heights_m, dtype=float)
        if self.mode == 'icao_table':
            return _icao_table_refractivity(heights)
        effective_height = np.maximum(heights - self.site_altitude_m, -5_000.0)
        return self.n_site * np.exp(-effective_height / self.scale_height_m)


def build_profile(config):
    """Build :class:`AtmosphereProfile` from a normalised/partial config."""
    cfg = normalize_atmosphere_config(config)
    site_altitude = cfg['site_altitude_m']
    if cfg['weather_mode'] == WEATHER_STANDARD:
        mode = 'icao_table'
        n_site = float(_icao_table_refractivity(site_altitude))
        step = 250.0
        lower = max(0.0, site_altitude - step)
        upper = min(50_000.0, site_altitude + step)
        if upper > lower:
            gradient = (
                float(_icao_table_refractivity(upper))
                - float(_icao_table_refractivity(lower))
            ) / (upper - lower)
        else:
            gradient = 0.0
        k_factor = 1.0 / (1.0 + EARTH_RADIUS_M * gradient * 1e-6)
    else:
        mode = 'exponential'
        n_site = refractivity_from_weather(
            cfg['pressure_hpa'], cfg['temperature_c'],
            cfg['relative_humidity_pct'],
        )
        # dN/dh = -N_site / H (N per metre)
        denominator = 1.0 - (
            EARTH_RADIUS_M * n_site / cfg['scale_height_m'] * 1e-6
        )
        k_factor = 1.0 / denominator if abs(denominator) > 1e-9 else MAX_K_FACTOR
    k_factor = min(max(k_factor, MIN_K_FACTOR), MAX_K_FACTOR)
    return AtmosphereProfile(
        mode=mode,
        site_altitude_m=site_altitude,
        n_site=n_site,
        k_factor=k_factor,
        scale_height_m=cfg['scale_height_m'],
        weather_mode=cfg['weather_mode'],
        temperature_c=cfg['temperature_c'],
        pressure_hpa=cfg['pressure_hpa'],
        relative_humidity_pct=cfg['relative_humidity_pct'],
    )


def surface_summary(config):
    """Small summary used by the UI and diagnostics (no arrays)."""
    cfg = normalize_atmosphere_config(config)
    profile = build_profile(cfg)
    return {
        'n_site': profile.n_site,
        'k_factor': profile.k_factor,
        'delay_per_km_m': profile.n_site * 1e-6 * 1_000.0,
        'profile': profile.mode,
        'site_name': cfg['site_name'],
        'site_altitude_m': cfg['site_altitude_m'],
        'weather_mode': cfg['weather_mode'],
        'temperature_c': profile.temperature_c,
        'pressure_hpa': profile.pressure_hpa,
        'relative_humidity_pct': profile.relative_humidity_pct,
    }


def _solve_elevation_sine(ranges, target_altitude, site_altitude, k_factor):
    """Sine of the launch elevation that reaches ``target_altitude`` at range R.

    Uses the effective-Earth-radius ray geometry: h(R) = h0 + R sin(theta)
    + R**2 cos(theta)**2 / (2 k Re).  Falls back to straight geometry when the
    target is beyond the effective horizon (no real solution).
    """
    radius = np.asarray(ranges, dtype=float)
    target = np.full_like(radius, float(target_altitude))
    delta_h = target - float(site_altitude)
    a_term = 2.0 * k_factor * EARTH_RADIUS_M
    discriminant = a_term * a_term - 4.0 * (
        a_term * delta_h - radius * radius
    )
    safe_radius = np.where(radius > 0.0, radius, 1.0)
    root = np.where(
        discriminant >= 0.0,
        (a_term - np.sqrt(np.maximum(discriminant, 0.0))) / (2.0 * safe_radius),
        delta_h / safe_radius,
    )
    root = np.where(radius > 0.0, root, 0.0)
    return np.clip(root, -1.0, 1.0)


def _sine_from_elevation(elevation_deg, size):
    if elevation_deg is None:
        return None
    elevation = np.asarray(elevation_deg, dtype=float)
    if elevation.shape != (size,):
        if elevation.size == 1:
            elevation = np.full(size, float(elevation.reshape(-1)[0]))
        else:
            raise ValueError('俯仰角数组长度与雷达测距值不一致')
    sine = np.sin(np.radians(elevation))
    return np.where(np.isfinite(sine), sine, 0.0)


def range_delay_m(ranges_m, config, elevation_deg=None):
    """Return the positive tropospheric range delay (metres) per sample.

    The caller subtracts it from radar-reported range.  ``elevation_deg`` is
    the radar-reported target elevation, only used when the configuration has
    no explicit target altitude (``target_altitude_m is None``).  Without
    elevation the path is treated as horizontal at the site altitude.
    """
    cfg = normalize_atmosphere_config(config)
    profile = build_profile(cfg)
    ranges = np.asarray(ranges_m, dtype=float)
    flat = ranges.reshape(-1)
    count = len(flat)
    delay = np.full(count, np.nan, dtype=float)
    valid = np.isfinite(flat) & (flat >= 0.0)
    if not np.any(valid):
        target_heights = np.zeros(count, dtype=float)
        return delay.reshape(ranges.shape), profile, target_heights

    site_altitude = cfg['site_altitude_m']
    sine = None
    if cfg['target_altitude_m'] is not None:
        sine = _solve_elevation_sine(
            flat, cfg['target_altitude_m'], site_altitude, profile.k_factor
        )
    else:
        sine = _sine_from_elevation(elevation_deg, count)
        if sine is None:
            sine = np.zeros(count, dtype=float)

    sine = np.where(np.isfinite(sine), sine, 0.0)
    cos_sq = np.maximum(1.0 - sine * sine, 0.0)
    effective_radius = profile.k_factor * EARTH_RADIUS_M

    if cfg['model'] == MODEL_REFRACTIVITY_AT_TARGET:
        heights = (
            site_altitude
            + flat * sine
            + flat * flat * cos_sq / (2.0 * effective_radius)
        )
        if cfg['target_altitude_m'] is not None:
            heights = np.full(count, float(cfg['target_altitude_m']))
        n_target = profile.refractivity(heights)
        computed = 1e-6 * n_target * np.where(valid, flat, 0.0)
    else:
        # 32-node Gauss-Legendre quadrature on s in [0, R].  Chunking keeps
        # memory bounded for long radar recordings.
        nodes, weights = np.polynomial.legendre.leggauss(32)
        nodes = (nodes + 1.0) * 0.5  # map [-1, 1] -> [0, 1]
        weights = weights * 0.5
        computed = np.zeros(count, dtype=float)
        chunk_size = 16_384
        valid_indices = np.flatnonzero(valid)
        for start in range(0, len(valid_indices), chunk_size):
            index = valid_indices[start:start + chunk_size]
            radius = flat[index][:, None]
            sine_chunk = sine[index][:, None]
            cos_sq_chunk = cos_sq[index][:, None]
            s_node = radius * nodes[None, :]
            heights = (
                site_altitude
                + s_node * sine_chunk
                + s_node * s_node * cos_sq_chunk / (2.0 * effective_radius)
            )
            n_values = profile.refractivity(heights)
            integral = radius[:, 0] * (n_values @ weights)
            computed[index] = 1e-6 * integral
    delay[valid] = computed[valid]
    # Target heights for diagnostics; independent of the model.
    target_heights = (
        site_altitude
        + flat * sine
        + flat * flat * cos_sq / (2.0 * effective_radius)
    )
    if cfg['target_altitude_m'] is not None:
        target_heights = np.full(count, float(cfg['target_altitude_m']))
    return delay.reshape(ranges.shape), profile, target_heights.reshape(ranges.shape)


def apply_range_correction(ranges_m, config, elevation_deg=None):
    """Return ``(corrected_ranges, delay_m, diagnostics)``.

    ``delay_m`` is positive and is subtracted from the measured range:
    ``corrected_ranges = ranges_m - delay_m``.  Non-finite inputs stay NaN.
    """
    cfg = normalize_atmosphere_config(config)
    ranges = np.asarray(ranges_m, dtype=float)
    if not cfg['enabled']:
        return (
            ranges.copy(),
            np.zeros_like(ranges, dtype=float),
            {
                'enabled': False,
                'model': cfg['model'],
                'site_name': cfg['site_name'],
                'site_altitude_m': cfg['site_altitude_m'],
                'weather_mode': cfg['weather_mode'],
            },
        )
    delay, profile, target_heights = range_delay_m(
        ranges, cfg, elevation_deg=elevation_deg
    )
    corrected = ranges - delay
    finite = np.isfinite(delay)
    if cfg['target_altitude_m'] is not None:
        target_source = 'target_altitude'
    elif elevation_deg is not None and np.any(
        np.isfinite(np.asarray(elevation_deg, dtype=float))
    ):
        target_source = 'radar_elevation'
    else:
        target_source = 'horizontal_site_altitude'
    diagnostics = {
        'enabled': bool(cfg['enabled']),
        'model': cfg['model'],
        'site_name': cfg['site_name'],
        'site_altitude_m': cfg['site_altitude_m'],
        'site_latitude': cfg['site_latitude'],
        'site_longitude': cfg['site_longitude'],
        'weather_mode': cfg['weather_mode'],
        'temperature_c': profile.temperature_c,
        'pressure_hpa': profile.pressure_hpa,
        'relative_humidity_pct': profile.relative_humidity_pct,
        'target_altitude_m': cfg['target_altitude_m'],
        'scale_height_m': cfg['scale_height_m'],
        'n_site': profile.n_site,
        'k_factor': profile.k_factor,
        'profile': profile.mode,
        'sample_count': int(ranges.size),
        'finite_sample_count': int(np.count_nonzero(np.isfinite(ranges))),
        'mean_delay_m': (
            float(np.mean(delay[finite])) if np.any(finite) else None
        ),
        'max_delay_m': (
            float(np.max(delay[finite])) if np.any(finite) else None
        ),
        'mean_target_altitude_m': (
            float(np.nanmean(target_heights))
            if np.any(np.isfinite(target_heights)) else None
        ),
        'target_altitude_source': target_source,
        'sign_convention': 'delay subtracted from measured range',
    }
    return corrected, delay, diagnostics


def estimate_target_altitudes(ranges_m, config, elevation_deg=None):
    """Expose inferred target heights for callers that want to display them."""
    cfg = normalize_atmosphere_config(config)
    _delay, _profile, heights = range_delay_m(
        ranges_m, cfg, elevation_deg=elevation_deg
    )
    return heights


__all__ = [
    'SPEED_OF_LIGHT_M_S', 'EARTH_RADIUS_M', 'DEFAULT_SCALE_HEIGHT_M',
    'SITE_PRESETS', 'SITE_BY_NAME', 'MODEL_PATH_INTEGRAL',
    'MODEL_REFRACTIVITY_AT_TARGET', 'MODEL_CHOICES', 'WEATHER_STANDARD',
    'WEATHER_MANUAL', 'DEFAULT_ATMOSPHERE_CONFIG', 'AtmosphereProfile',
    'apply_range_correction', 'build_profile', 'estimate_target_altitudes',
    'icao_standard_atmosphere', 'normalize_atmosphere_config',
    'range_delay_m', 'refractivity_from_weather',
    'saturation_vapour_pressure_hpa', 'site_preset',
    'standard_surface_weather', 'surface_summary',
]
