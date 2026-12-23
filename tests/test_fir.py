import numpy as np
import pytest

from adc import FS
from coefficient_search import csd_digits, integer_minimax, max_error
from fir_design import (METHODS, characterise_fir, dc_slope, design_constrained_ls_fir, design_fir,
                        design_ls_fir, design_taylor, fir_response, load_or_design)

BAND = 150e6
WC = 2 * np.pi * BAND / FS
TAPS = [3, 5, 7, 9, 11, 13, 15]


def test_taylor_known_coefficients_and_flatness():
    np.testing.assert_allclose(design_taylor(3), [1 / 2])
    np.testing.assert_allclose(design_taylor(5), [8 / 12, -1 / 12])
    np.testing.assert_allclose(design_taylor(7), [45 / 60, -9 / 60, 1 / 60])
    # maximally flat: sum c_k k^(2j+1) = 0 for j = 1..M-1
    c = design_taylor(9)
    k = np.arange(1, 5)
    for j in (1, 2, 3):
        assert abs(np.sum(c * k ** (2 * j + 1.0))) < 1e-9


@pytest.mark.parametrize("taps", TAPS)
@pytest.mark.parametrize("method", ["taylor", "cls", "cminimax"])
def test_unity_slope_constraint(method, taps):
    assert dc_slope(design_fir(method, taps, FS, BAND, 512)) == pytest.approx(1, abs=1e-7)


def test_general_ls_matches_original_five_tap_designs():
    np.testing.assert_allclose(design_fir("ls", 5, FS, BAND), design_ls_fir(FS, BAND), rtol=1e-9)
    np.testing.assert_allclose(design_fir("cls", 5, FS, BAND), design_constrained_ls_fir(FS, BAND), rtol=1e-9)


@pytest.mark.parametrize("taps", [5, 7, 9, 11])
def test_minimax_is_optimal_and_equiripple(taps):
    c = design_fir("minimax", taps, FS, BAND, 4096)
    best = characterise_fir(c, FS, BAND)["max_abs_error"]
    for m in METHODS:
        other = characterise_fir(design_fir(m, taps, FS, BAND, 1024), FS, BAND)["max_abs_error"]
        assert best <= other + 1e-5
    # Chebyshev alternation: at least M + 1 extrema of alternating sign at +-E
    w = np.linspace(0, WC, 40001)
    e = fir_response(c, w) - w
    signs = np.sign(e[np.abs(e) > best * (1 - 1e-3)])
    assert 1 + np.count_nonzero(np.diff(signs)) >= taps // 2 + 1


@pytest.mark.parametrize("taps", [2, 4, 1])
def test_invalid_tap_counts(taps):
    with pytest.raises(ValueError):
        design_fir("minimax", taps, FS, BAND)


def test_csd_is_exact_and_nonadjacent():
    for v in range(-600, 601):
        d = csd_digits(v)
        assert sum(s << sh for sh, s in d) == v
        shifts = [sh for sh, _ in d]
        assert all(b - a >= 2 for a, b in zip(shifts, shifts[1:]))


def test_integer_minimax_equals_exhaustive_search():
    r = integer_minimax(5, 4, WC, grid=400)
    brute = min(max_error(np.array([a, b]) / 16, WC, 400) for a in range(5, 25) for b in range(-15, 6))
    assert r["proven_optimal"]
    assert max_error(np.array(r["ints"]) / 16, WC, 400) == pytest.approx(brute, abs=1e-3)


def test_digit_limited_search_respects_limit():
    r = integer_minimax(9, 4, WC, max_digits=7)
    assert sum(len(csd_digits(v)) for v in r["ints"]) <= 7
    assert r["ints"] == [15, -6, 3, -1]


def test_coefficient_cache_is_written_once_and_reused(tmp_path):
    path = tmp_path / "cache.json"
    first = load_or_design([3, 5], FS, BAND, 256, path)
    stamp = path.stat().st_mtime_ns
    second = load_or_design([3, 5], FS, BAND, 256, path)
    assert path.stat().st_mtime_ns == stamp and list(tmp_path.iterdir()) == [path]
    assert all(np.array_equal(first[k], second[k]) for k in first)
    assert load_or_design([5], FS, 100e6, 256, path)["ls-5"][0] != first["ls-5"][0]   # new key, new design
