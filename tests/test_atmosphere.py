"""Unit tests for the radar-range atmospheric refraction correction."""

import numpy as np
import pytest

from radar_tool.atmosphere import (
    ICAO_REFRACTIVITY_N,
    MODEL_PATH_INTEGRAL,
    MODEL_REFRACTIVITY_AT_TARGET,
    apply_range_correction,
    build_profile,
    estimate_target_altitudes,
    icao_standard_atmosphere,
    normalize_atmosphere_config,
    range_delay_m,
    refractivity_from_weather,
    saturation_vapour_pressure_hpa,
    standard_surface_weather,
    surface_summary,
)


def _enabled(**overrides):
    config = {
        'enabled': True,
        'site_altitude_m': 0.0,
        'weather_mode': 'standard',
        'model': MODEL_PATH_INTEGRAL,
    }
    config.update(overrides)
    return config


def test_radio_refractivity_matches_itu_formula_at_sea_level():
    n_value = refractivity_from_weather(1013.25, 15.0, 60.0)
    assert 318.0 < n_value < 320.0
    # The appendix-B table uses 318.82 for the conventional formula.
    assert abs(n_value - 318.82) < 0.5
    # Humidity is the wet term and must increase refractivity.
    assert refractivity_from_weather(1013.25, 15.0, 90.0) > n_value
    # Higher temperature lowers the dry term at fixed pressure (dry only).
    assert (
        refractivity_from_weather(1013.25, 30.0, 0.0)
        < refractivity_from_weather(1013.25, 15.0, 0.0)
    )


def test_saturation_vapour_pressure_known_values():
    assert abs(saturation_vapour_pressure_hpa(15.0) - 17.04) < 0.1
    assert abs(saturation_vapour_pressure_hpa(0.0) - 6.11) < 0.1


def test_icao_standard_atmosphere_matches_appendix_table():
    for altitude, expected_temp in ((0, 15.0), (1000, 8.5), (3000, -4.5),
                                    (10000, -50.0)):
        _pressure, temperature = icao_standard_atmosphere(altitude)
        assert abs(temperature - expected_temp) < 0.1
    pressure_3km, _ = icao_standard_atmosphere(3000)
    assert abs(pressure_3km - 701.0) < 2.0


def test_icao_table_refractivity_is_interpolated_by_altitude():
    profile = build_profile(_enabled(weather_mode='standard'))
    heights = np.array([0.0, 1000.0, 3000.0, 10000.0, 20000.0, 50000.0])
    np.testing.assert_allclose(
        profile.refractivity(heights), ICAO_REFRACTIVITY_N, rtol=1e-12
    )
    # Above the table the contribution is zero.
    assert profile.refractivity(60_000.0) == 0.0
    # Monotonic for the first 20 km.
    values = profile.refractivity(np.linspace(0.0, 20_000.0, 20))
    assert np.all(np.diff(values) <= 0.0)


def test_site_preset_sets_altitude_and_standard_weather():
    cfg = normalize_atmosphere_config({'site_name': '拉萨'})
    assert cfg['site_altitude_m'] == 3650.0
    assert cfg['site_latitude'] == pytest.approx(29.65)
    assert cfg['weather_mode'] == 'standard'
    expected = standard_surface_weather(3650.0)
    assert cfg['temperature_c'] == pytest.approx(expected['temperature_c'])
    assert cfg['pressure_hpa'] == pytest.approx(expected['pressure_hpa'])
    # Higher station altitude has smaller surface refractivity.
    assert surface_summary(cfg)['n_site'] < surface_summary({})['n_site']


def test_simplified_appendix_formula_matches_table():
    config = _enabled(
        model=MODEL_REFRACTIVITY_AT_TARGET, target_altitude_m=1000.0
    )
    corrected, delay, _info = apply_range_correction(
        np.array([10_000.0]), config
    )
    expected = 276.77e-6 * 10_000.0  # table N at 1 km, appendix-B form
    assert delay[0] == pytest.approx(expected, rel=1e-12)
    assert corrected[0] == pytest.approx(10_000.0 - expected, rel=1e-12)


def test_horizontal_path_integral_equals_surface_refractivity_times_range():
    config = _enabled()
    delay, profile, _targets = range_delay_m(np.array([10_000.0]), config)
    # No elevation/target altitude -> a horizontal launch; with effective
    # Earth curvature the ray slowly climbs, so the integral is slightly
    # smaller than N(0) * R.
    assert delay[0] == pytest.approx(
        profile.n_site * 10_000.0 * 1e-6, rel=1e-3
    )
    # At sea level the delay is ~0.32 m/km.
    assert 3.0 < delay[0] < 3.3


def test_path_integral_accounts_for_atmospheric_layer_not_only_target():
    path_config = _enabled(target_altitude_m=2500.0)
    target_config = _enabled(
        model=MODEL_REFRACTIVITY_AT_TARGET, target_altitude_m=2500.0
    )
    _corr, path_delay, _info = apply_range_correction(
        np.array([100_000.0]), path_config
    )
    _corr, target_delay, _info = apply_range_correction(
        np.array([100_000.0]), target_config
    )
    assert path_delay[0] > target_delay[0]
    # The path spends most of its length in the dense lower atmosphere.
    assert 20.0 < path_delay[0] < 35.0


def test_elevation_infers_target_height_and_lower_elevation_has_more_delay():
    config = _enabled()
    target_height = estimate_target_altitudes(
        np.array([100_000.0]), config, elevation_deg=np.array([1.43])
    )[0]
    assert 2500.0 < target_height < 3500.0
    delay_low = range_delay_m(
        np.array([100_000.0]), config, elevation_deg=np.array([0.5])
    )[0][0]
    delay_high = range_delay_m(
        np.array([100_000.0]), config, elevation_deg=np.array([10.0])
    )[0][0]
    assert delay_low > delay_high > 0.0


def test_manual_weather_and_scale_height_change_delay():
    standard = _enabled()
    manual = _enabled(
        weather_mode='manual', temperature_c=30.0, pressure_hpa=1000.0,
        relative_humidity_pct=90.0,
    )
    standard_delay = range_delay_m(np.array([10_000.0]), standard)[0][0]
    manual_delay = range_delay_m(np.array([10_000.0]), manual)[0][0]
    assert manual_delay > 0.0
    assert manual_delay != pytest.approx(standard_delay)
    tall = _enabled(weather_mode='manual', scale_height_m=12_000.0)
    short = _enabled(weather_mode='manual', scale_height_m=5_000.0)
    # For an elevated path a larger scale height means more delay aloft.
    tall_delay = range_delay_m(
        np.array([50_000.0]), tall, elevation_deg=np.array([5.0])
    )[0][0]
    short_delay = range_delay_m(
        np.array([50_000.0]), short, elevation_deg=np.array([5.0])
    )[0][0]
    assert tall_delay > short_delay


def test_disabled_config_leaves_ranges_untouched():
    config = _enabled(enabled=False)
    ranges = np.array([1000.0, 2000.0])
    corrected, delay, info = apply_range_correction(ranges, config)
    np.testing.assert_array_equal(corrected, ranges)
    np.testing.assert_array_equal(delay, np.zeros_like(ranges))
    assert info['enabled'] is False


def test_non_finite_and_zero_ranges_are_handled():
    config = _enabled()
    ranges = np.array([0.0, 1000.0, np.nan, -10.0])
    corrected, delay, _info = apply_range_correction(ranges, config)
    assert delay[0] == 0.0
    assert np.isfinite(delay[1]) and delay[1] > 0.0
    assert np.isnan(delay[2]) and np.isnan(corrected[2])
    assert np.isnan(delay[3])
    # Non-finite inputs never manufacture finite corrected values.
    assert not np.isfinite(corrected[2])


def test_chunked_path_integral_matches_single_evaluation():
    config = _enabled()
    ranges = np.full(20_000, 50_000.0)
    ranges[::7] = 100_000.0
    delays, _profile, _targets = range_delay_m(ranges, config)
    # All samples with equal range must produce identical delays.
    assert delays[0] == pytest.approx(delays[7], rel=1e-12)
    assert delays[1] == pytest.approx(delays[2], rel=1e-12)
    assert np.all(delays > 0.0)
    # One scalar evaluation for a representative range matches the array.
    scalar = range_delay_m(np.array([ranges[1]]), config)[0][0]
    assert delays[1] == pytest.approx(scalar, rel=1e-6)


@pytest.mark.parametrize(
    'overrides, message',
    [
        ({'model': 'bogus'}, '模型'),
        ({'site_altitude_m': 20_000.0}, '海拔'),
        ({'weather_mode': 'manual', 'relative_humidity_pct': 150.0}, '湿度'),
        ({'weather_mode': 'manual', 'pressure_hpa': 10.0}, '气压'),
        ({'target_altitude_m': -1000.0}, '目标海拔'),
    ],
)
def test_invalid_configs_are_rejected(overrides, message):
    with pytest.raises(ValueError) as error:
        normalize_atmosphere_config(overrides)
    assert message in str(error.value)


def test_surface_summary_reports_positive_delay_per_km():
    info = surface_summary({'site_name': '北京', 'weather_mode': 'standard'})
    assert 0.2 < info['delay_per_km_m'] < 0.4
    assert 1.0 <= info['k_factor'] <= 5.0
    assert info['profile'] == 'icao_table'
    assert info['site_altitude_m'] == pytest.approx(44.0)


def test_dunhuang_high_altitude_preset_is_available_and_editable():
    city = normalize_atmosphere_config({'site_name': '敦煌'})
    station = normalize_atmosphere_config({'site_name': '敦煌（试验场）'})
    assert city['site_altitude_m'] == pytest.approx(1139.0)
    assert station['site_altitude_m'] == pytest.approx(4500.0)
    info = surface_summary(station)
    # Around 4.5 km the standard-atmosphere refractivity is near 180 N-units,
    # not the 216 N-units of the 2.5/3 km example in appendix B.
    assert 165.0 < info['n_site'] < 195.0
    assert info['n_site'] != pytest.approx(216.05)
    # The altitude remains editable in the normalised config.
    editable = normalize_atmosphere_config({
        'site_name': '敦煌（试验场）', 'site_altitude_m': 4300.0,
    })
    assert editable['site_altitude_m'] == pytest.approx(4300.0)
