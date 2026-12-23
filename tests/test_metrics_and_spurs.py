import numpy as np
import pytest

from adc import FS, coherent_bin, convert, sine_input
from calibration import correct_skew_fir
from metrics import (analyse_samples, band_summary, clopper_pearson, compute_fft,
                     interleaving_spur_bins, power_spectrum)
from theory import image_sfdr

N = 4096


def tone(k, a, n=N):
    return a * np.sin(2 * np.pi * ((k * np.arange(n)) % n) / n)


@pytest.mark.parametrize("n", [4096, 4095])
def test_parseval_with_dc_and_nyquist(n):
    x = np.random.default_rng(0).normal(3, 2, n)
    x += 5 * (-1.0) ** np.arange(n)
    assert power_spectrum(x).sum() == pytest.approx(np.mean(x ** 2), rel=1e-12)


def test_sine_dc_and_nyquist_normalisation():
    p = power_spectrum(tone(321, 400))
    assert p[321] == pytest.approx(400 ** 2 / 2)
    x = 7 + 3 * (-1.0) ** np.arange(N)
    p = power_spectrum(x)
    assert p[0] == pytest.approx(49) and p[-1] == pytest.approx(9)
    _, db = compute_fft(x)                    # original amplitude display
    assert db[-1] == pytest.approx(20 * np.log10(3 / 512))


def test_sndr_and_enob_convention():
    rng = np.random.default_rng(1)
    x = tone(321, 400) + rng.normal(0, 1, N)
    m = analyse_samples(x, 321)
    assert m["sndr"] == pytest.approx(10 * np.log10(80000), abs=0.15)
    assert m["enob"] == pytest.approx((m["sndr"] - 1.76) / 6.02)
    assert m["enob_fs"] - m["enob"] == pytest.approx(20 * np.log10(512 / 400) / 6.02, abs=1e-3)


def test_ideal_ten_bit_quantiser_enob():
    x = np.round(tone(1021, 511))
    assert analyse_samples(x, 1021)["enob_fs"] == pytest.approx(10, abs=0.05)


def test_coherent_bins_are_odd_and_leakage_free():
    for f in (1e6, 31.25e6, 100e6, 149.8e6, 199e6):
        k = coherent_bin(f, N)
        assert k % 2 == 1 and abs(k * FS / N - f) <= FS / N
        p = power_spectrum(tone(k, 400))
        assert np.delete(p, k).sum() < 1e-20 * p[k] + 1e-15


def test_original_sine_and_batched_sine_agree():
    n = np.arange(N)
    s = np.array([10, -5, 15, -20]) * 1e-12
    ref = 400 * np.sin(2 * np.pi * 31.25e6 * (n / FS + s[n % 4]))
    np.testing.assert_allclose(sine_input(320, 400, N, s), ref, atol=1e-6)


Z = np.zeros(4)
GAIN = np.array([.01, -.02, .005, -.01])
OFF = np.array([3., -2, 5, -4])
SKEW = np.array([10, -5, 15, -20]) * 1e-12


@pytest.mark.parametrize("g,o,s,kinds", [
    (GAIN, Z, Z, {"image"}), (Z, OFF, Z, {"offset"}), (Z, Z, SKEW, {"image"}),
    (GAIN, OFF, SKEW, {"image", "offset"}), (Z, Z, Z, set())])
def test_spurs_appear_only_where_predicted(g, o, s, kinds):
    k = 321
    ch = np.arange(N) % 4
    x = (1 + g[ch]) * sine_input(k, 400, N, s) + o[ch]        # no noise, no quantiser
    p = power_spectrum(x)
    expected = {int(b) for name, b in interleaving_spur_bins(np.array(k), N).items()
                if name.split("_")[0] in kinds}
    lines = set(np.flatnonzero(p > 1e-12 * p[k]).tolist()) - {0, k}
    assert lines == expected


def test_analytic_spur_level_matches_simulation():
    c = [15 / 16, -6 / 16, 3 / 16, -1 / 16]
    est = SKEW + np.array([60, -30, 10, 80]) * 1e-15
    for k in (101, 801, 1201, 1531):
        x = (1 + 1e-4 * np.arange(4)[np.arange(N) % 4]) * sine_input(k, 400, N, SKEW)
        w = 2 * np.pi * k / N
        for coeffs in (None, c):
            y = x if coeffs is None else correct_skew_fir(x, est, coeffs)
            p = power_spectrum(y)
            # amplitude convention at Nyquist is irrelevant: odd bins never alias there
            sim = 10 * np.log10(p[k] / np.delete(p, [0, k]).max())
            used = est if coeffs is not None else Z
            assert sim == pytest.approx(image_sfdr(w, 1 + 1e-4 * np.arange(4), SKEW, used, coeffs)[0], abs=1e-3)


def test_zero_additive_noise_and_full_scale_conversion():
    x = np.array([511., 600, -512, -700, 0.5, 1.5, -0.5, -1.5])
    y = convert(x, Z, Z, 0.0)
    assert y.tolist() == [511, 511, -512, -512, 0, 2, 0, -2]
    clean = analyse_samples(convert(sine_input(321, 400, N, Z), Z, Z, 0.0), 321)
    assert clean["sndr"] == pytest.approx(10 * np.log10(80000 * 12), abs=0.3)


def test_band_summary_and_confidence_interval():
    f = np.arange(1, 11) * 1e6
    s = np.array([70, 70, 50, 70, 70, 70, 40, 70, 70, 10.])
    r = band_summary(f, s, 9e6, 60)
    assert r["bandwidth_from_lowest_tone_mhz"] == 2
    assert (r["longest_run_start_mhz"], r["longest_run_stop_mhz"]) == (4, 6)
    assert r["min_sfdr"] == 40 and r["fraction_meeting"] == pytest.approx(7 / 9)
    lo, hi = clopper_pearson(1000, 1000)
    assert hi == 1 and lo == pytest.approx(0.025 ** (1 / 1000))
