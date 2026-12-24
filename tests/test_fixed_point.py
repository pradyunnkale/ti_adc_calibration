from fractions import Fraction
from math import floor

import numpy as np
import pytest

import common
from calibration import correct_gain_offset_batch, correct_skew_fir
from config import load_config
from fixed_point import (FINE, FixedPointFormat, correct, datapath_widths, quantise_parameters,
                         register_limits, replace, saturate, shift_round, signed_bits, signed_limits, wrap)
from hardware_cost import estimate, sample_buffer

CFG = load_config()
INTS, REC = common.recommended_format(CFG)
G = np.array([1.01, .98, 1.005, .99])
O = np.array([3., -2, 5, -4])
S = np.array([10, -5, 15, -20]) * 1e-12


def test_rounding_ties():
    x = np.array([-6, -5, -3, -2, -1, 1, 2, 3, 5, 6])     # quarters -> value / 4
    assert shift_round(x, 2, "truncate").tolist() == [-2, -2, -1, -1, -1, 0, 0, 0, 1, 1]
    assert shift_round(x, 2, "nearest").tolist() == [-1, -1, -1, 0, 0, 0, 1, 1, 1, 2]
    assert shift_round(x, 2, "nearest_even").tolist() == [-2, -1, -1, 0, 0, 0, 0, 1, 1, 2]
    y = np.arange(-4096, 4096)
    assert np.array_equal(shift_round(y, 3, "nearest_even"), np.rint(y / 8).astype(int))
    assert np.array_equal(shift_round(y, 3, "nearest"), np.floor(y / 8 + .5).astype(int))
    assert shift_round(np.array([3]), -2).tolist() == [12]


def test_saturation_and_wrap():
    x = np.array([-513, -512, 511, 512, 1535])
    assert saturate(x, 10).tolist() == [-512, -512, 511, 511, 511]
    assert wrap(x, 10).tolist() == [511, -512, 511, -512, 511]
    assert [signed_bits(-512, 511), signed_bits(-513, 0), signed_bits(0, 0)] == [10, 11, 1]


@pytest.mark.parametrize("mode", ["truncate", "nearest", "nearest_even"])
@pytest.mark.parametrize("out_frac", [0, 2])
def test_datapath_equals_exact_rational_arithmetic(mode, out_frac):
    """Independent re-implementation, one sample at a time, with Fractions."""
    fmt = replace(REC, rounding=mode, out_frac=out_frac)
    regs = quantise_parameters(G, O, S, None, fmt, fir_ints=INTS)
    y = np.random.default_rng(0).integers(-512, 512, 64)

    def rnd(v, frac):
        v *= 2 ** frac
        if mode == "truncate":
            return Fraction(floor(v), 2 ** frac)
        if mode == "nearest":
            return Fraction(floor(v + Fraction(1, 2)), 2 ** frac)
        return Fraction(round(v), 2 ** frac)           # Python rounds halves to even

    q = lambda r, f: Fraction(int(r), 2 ** f)
    yc = [rnd(q(regs["C"][n % 4], fmt.gain_frac) * int(v) + q(regs["D"][n % 4], fmt.offset_frac), fmt.data_frac)
          for n, v in enumerate(y)]
    want = []
    for n in range(64):
        slope = rnd(sum(q(c, fmt.fir_frac) * (yc[(n + k) % 64] - yc[n - k]) for k, c in enumerate(INTS, 1)), fmt.slope_frac)
        v = rnd(yc[n] - q(regs["K"][n % 4], fmt.skew_frac) * slope, out_frac) * 2 ** out_frac
        lo, hi = signed_limits(10 + out_frac)
        want.append(int(min(max(v, lo), hi)))
    assert correct(y, regs, fmt).tolist() == want


@pytest.mark.parametrize("fmt", [REC, replace(REC, rounding="truncate"), FINE, FixedPointFormat()])
def test_worst_case_input_never_exceeds_declared_widths(fmt):
    ints = [int(v) << (fmt.fir_frac - REC.fir_frac) for v in INTS]
    rows = {r["node"]: r for r in datapath_widths(ints, fmt)}
    c, d, k = (register_limits(fmt.gain_span, fmt.gain_frac, 1), register_limits(fmt.offset_span, fmt.offset_frac),
               register_limits(fmt.skew_span, fmt.skew_frac))
    rng = np.random.default_rng(0)
    seen = {}
    for trial in range(200):
        # register extremes with sign-matched full-scale samples around n = 8
        regs = {"C": np.full(4, c[1]), "D": rng.choice(d, 4), "K": rng.choice(k, 4), "c": np.array(ints)}
        y = rng.choice([-512, 511], 16)
        if trial < 2:
            y[:] = 0
            for j, v in enumerate(ints, 1):
                y[8 + j], y[8 - j] = (511, -512) if (v > 0) ^ trial else (-512, 511)
            y[8] = -512
            regs["K"][:] = k[0] if trial else k[1]
        _, node = correct(y, regs, fmt, True)
        for name, key in [("C_i*y + D_i", "s"), ("yc corrected sample", "yc"), ("slope", "slope"),
                          ("K_i*slope product", "corr"), ("yc - correction", "full"), ("output before saturation", "out")]:
            assert rows[name]["min_int"] <= node[key].min() and node[key].max() <= rows[name]["max_int"], name
            seen[name] = max(seen.get(name, 0), int(np.abs(node[key]).max()))
    assert seen["slope"] > 0.95 * rows["slope"]["max_int"]    # the bound is tight, not merely safe


@pytest.mark.parametrize("value", [511, -512])
def test_full_scale_dc_saturates_instead_of_wrapping(value):
    y = np.full(64, value, dtype=np.int16)
    regs = quantise_parameters(np.full(4, .95), np.zeros(4), S, None, replace(REC, out_frac=0), fir_ints=INTS)
    assert set(correct(y, regs, replace(REC, out_frac=0))) == {value}
    wrapped = correct(y, regs, replace(REC, out_frac=0, saturate_output=False))
    assert np.all(np.sign(wrapped) == -np.sign(value))


def test_float_samples_are_rejected():
    regs = quantise_parameters(G, O, S, None, REC, fir_ints=INTS)
    with pytest.raises(TypeError):
        correct(np.zeros(16), regs, REC)
    with pytest.raises(TypeError):
        correct(np.zeros(16, int), regs | {"C": np.ones(4)}, REC)


@pytest.mark.parametrize("folded", [False, True])
def test_fixed_point_converges_to_float(folded):
    y = np.random.default_rng(1).integers(-450, 450, 4096)
    c = np.array(INTS) / 2 ** REC.fir_frac
    ref = correct_skew_fir(correct_gain_offset_batch(y, G, O), S, c)
    fine = replace(FINE, folded=folded)
    got = correct(y, quantise_parameters(G, O, S, c, fine), fine) / 2 ** fine.out_frac
    assert np.abs(got - ref).max() < 2e-3
    got = correct(y, quantise_parameters(G, O, S, None, REC, fir_ints=INTS), REC) / 2 ** REC.out_frac
    # half-ulp output + data rounding + coefficient errors at |y| <= 450
    assert np.abs(got - ref).max() < 0.125 + 0.0625 * 1.1 + 512 * 2 ** -15 + 2 ** -6 + 2 ** -6 + 1850 * 2 ** -17


def test_batched_correction_equals_single_records():
    rng = np.random.default_rng(2)
    y = rng.integers(-450, 450, (3, 2, 256))
    est = (G + rng.normal(0, .01, (3, 4)), O + rng.normal(0, 1, (3, 4)), S * rng.normal(1, .1, (3, 4)))
    batch = correct(y, quantise_parameters(*est, None, REC, fir_ints=INTS), REC)
    for t in range(3):
        regs = quantise_parameters(*(e[t] for e in est), None, REC, fir_ints=INTS)
        assert np.array_equal(batch[t], np.stack([correct(v, regs, REC) for v in y[t]]))


@pytest.mark.parametrize("dtype", [np.int16, np.int32])
@pytest.mark.parametrize("folded", [False, True])
def test_register_dtype_does_not_change_the_result(dtype, folded):
    """D_i << (gain_frac - offset_frac) needs more than 16 bits above 2 LSB."""
    fmt = replace(REC, folded=folded)
    regs = quantise_parameters(G, O, S, np.array(INTS) / 2 ** REC.fir_frac, fmt, fir_ints=INTS)
    narrow = {name: r.astype(dtype) for name, r in regs.items()}
    assert all(np.array_equal(narrow[name], r) for name, r in regs.items())   # values fit the dtype
    y = np.random.default_rng(3).integers(-450, 450, 256)
    assert np.array_equal(correct(y, narrow, fmt), correct(y, regs, fmt))


def test_buffer_and_cost_counts():
    assert sample_buffer(2) == {"window_samples": 8, "lookahead_clocks": 1, "delay_samples": 6}
    assert sample_buffer(4)["delay_samples"] == 8 and sample_buffer(5)["delay_samples"] == 13
    e = estimate([15, -6, 3, -1], REC)
    # per lane: 4 pre-subtractors, 6 FIR adds, 3 other; 2 programmable multipliers
    assert (e["adders_subtractors"], e["general_multipliers"], e["nonzero_digits"]) == (52, 8, 7)


def test_labelled_output_widths_are_the_simulated_widths():
    import monte_carlo
    assert REC.out_frac == CFG["recommended"]["out_frac"]
    widths = {k: 10 + f.out_frac for k, (_, f) in monte_carlo.fixed_variants(CFG).items()}
    assert widths == {"fixed_10b_out": 10, "fixed_12b_out": 12}
