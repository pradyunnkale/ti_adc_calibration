import numpy as np
import pytest

import common
from calibration import estimate_skew_batch, skew_estimator_std
from config import load_config, rng_stream

CFG = load_config()
Z = np.zeros((1, 4))
G, O, S = common.baseline_mismatch()


@pytest.mark.parametrize("mm", [(Z, Z, Z), (G, Z, Z), (Z, O, Z), (Z, Z, S), (G, O, S)],
                         ids=["zero", "gain", "offset", "timing", "combined"])
def test_calibration_recovers_mismatch_and_spec(mm):
    g, o, s = common.calibrate(CFG, mm, [0])
    assert np.abs(g - 1 - mm[0]).max() < 2e-4
    assert np.abs(o - mm[1]).max() < 0.08
    assert np.abs(s - mm[2]).max() < 4e-13
    bins = np.array([101, 801, 1201, 1531])
    raw = common.acquire(CFG, mm, [0], bins)
    r = common.evaluate_float(raw, (g, o, s), bins, {"f": np.array([15, -6, 3, -1]) / 16}, 400.)
    assert r["f"]["sfdr"].min() > 63
    assert r["ideal_derivative"]["sfdr"].min() > 70


def test_skew_estimation_variance_matches_theory():
    c = CFG["calibration"]
    trials = list(range(400))
    mm = common.draw_mismatch(CFG, trials)
    err = common.calibrate(CFG, mm, trials)[2] - mm[2]
    theory = skew_estimator_std(0.5, 1, c["timing_freq_hz"], 400, 1024)
    assert err.std() == pytest.approx(theory, rel=0.08)          # 1600 samples: 1.8 % std error


def test_streams_are_reproducible_and_independent():
    a = rng_stream(1, "test_noise", 5).standard_normal(20000)
    assert np.array_equal(a, rng_stream(1, "test_noise", 5).standard_normal(20000))
    for other in (rng_stream(1, "calibration_noise", 5), rng_stream(1, "test_noise", 6), rng_stream(2, "test_noise", 5)):
        assert abs(np.corrcoef(a, other.standard_normal(20000))[0, 1]) < 0.04


def test_calibration_tones_at_multiples_of_fs_over_8_are_singular():
    n = np.arange(4096)
    for f, singular in ((50e6, True), (100e6, True), (150e6, True), (156.25e6, False)):
        energy = (np.cos(2 * np.pi * f * n / 4e8) ** 2).reshape(-1, 4).mean(0)
        assert (energy.min() < 1e-20) == singular


def test_common_delay_removal_keeps_relative_skew():
    n = np.arange(4096)
    s = S[0] + 50e-12
    y = 400 * np.sin(2 * np.pi * 156.25e6 * (n / 4e8 + s[n % 4]))
    est = estimate_skew_batch(y, 156.25e6, 400., remove_common=True)
    assert est.mean() == pytest.approx(0, abs=1e-20)
    np.testing.assert_allclose(est, s - s.mean(), atol=3e-14)


def test_skew_estimate_reduces_to_one_correlation():
    """Hardware form: K = sum(y cos) * 2 / (N A w Fs^-1...) since sum(sin cos) = 0."""
    rng = np.random.default_rng(0)
    n, f, a = np.arange(4096), 156.25e6, 400.
    y = a * np.sin(2 * np.pi * f * (n / 4e8 + S[0][n % 4])) + rng.normal(0, .5, 4096)
    corr = (y * np.cos(2 * np.pi * f * n / 4e8)).reshape(-1, 4).sum(0)
    tau = corr * 2 / (1024 * a * 2 * np.pi * f)
    np.testing.assert_allclose(tau, estimate_skew_batch(y, f, a), rtol=1e-9)
    # the reference phase repeats every 64 aggregate samples (16 per channel)
    np.testing.assert_allclose(np.cos(2 * np.pi * f * (n + 64) / 4e8), np.cos(2 * np.pi * f * n / 4e8), atol=1e-9)
