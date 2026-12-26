"""fir_differentiator: slope = round(sum c_k (s[4+k] - s[4-k]) / 2^7), integer."""
from fractions import Fraction
from math import floor

import numpy as np

from tb import contract, golden, reference
from tb.coverage import sample_fir
from tb.env import LENGTH, rng
from tb.harness import compare, tuples, verify
from tb.stimulus import registers, values

SUITE = "fir_differentiator"


async def apply(dut, windows, slopes):
    w = np.asarray(windows, dtype=np.int64).reshape(-1, 9)
    pins = [dut.samples[i] for i in range(9)]
    want = tuples(np.broadcast_to(slopes, len(w)), w[:, 4])
    await compare(dut, pins, [dut.derivative, dut.center], zip(tuples(*w.T), want, strict=True),
                  contract.FIR_DELAY)
    sample_fir(w)


@verify(SUITE)
async def directed_impulse_response(dut):
    """An impulse of 128 at each position returns the integer taps."""
    taps = [1, -3, 6, -15, 0, 15, -6, 3, -1]
    await apply(dut, 128 * np.eye(9, dtype=int), taps)
    await apply(dut, -128 * np.eye(9, dtype=int), [-t for t in taps])


@verify(SUITE)
async def directed_constant_and_ramp(dut):
    levels = np.array([contract.YC[0], -1000, -1, 0, 1, 999, contract.YC[1]])
    await apply(dut, levels[:, None] * np.ones(9, int), 0)
    # DC gain of the slope is exactly 1/8 per LSB of step: 2 (15 - 12 + 9 - 4) / 128
    steps = 8 * np.arange(-140, 141)
    await apply(dut, steps[:, None] * (np.arange(9) - 4), steps // 8)


@verify(SUITE)
async def directed_rounding_ties(dut):
    """Differences (d1..d4) chosen so the accumulator is a known integer."""
    cases = [((4, 0, 0, -4), 64, 1), ((-4, 0, 0, 4), -64, 0), ((4, 0, 1, 0), 63, 0), ((-4, 0, -1, 0), -63, 0),
             ((5, 1, 0, 4), 65, 1), ((-5, -1, 0, -4), -65, -1), ((12, 0, 4, 0), 192, 2), ((-12, 0, -4, 0), -192, -1),
             ((8, 0, 2, -2), 128, 1), ((-8, 0, -2, 2), -128, -1)]
    windows = []
    for d, acc, _ in cases:
        assert 15 * d[0] - 6 * d[1] + 3 * d[2] - d[3] == acc
        windows.append([0, 0, 0, 0, 77, *d])                       # all of d on the later samples
    await apply(dut, windows, [c[2] for c in cases])


@verify(SUITE)
async def directed_extremes(dut):
    """Alternating full-scale window: largest reachable accumulator, +-236575."""
    lo, hi = contract.YC
    up = [hi, lo, hi, lo, 0, hi, lo, hi, lo]                       # every term adds
    await apply(dut, [up, [hi + lo - v if i != 4 else 0 for i, v in enumerate(up)]], [1848, -1848])


@verify(SUITE)
async def random_against_exact_rationals(dut):
    r = rng("fir.rational")
    w = values(r, contract.YC, (LENGTH, 9))
    taps = [Fraction(c, 128) for c in (15, -6, 3, -1)]
    want = [floor(sum(c * (v[4 + k] - v[4 - k]) for k, c in enumerate(taps, 1)) + Fraction(1, 2)) for v in w.tolist()]
    await apply(dut, w, want)


@verify(SUITE)
async def random_against_golden(dut):
    """Windows the real datapath produces, taken from the model's own yc."""
    r = rng("fir.golden")
    t = max(LENGTH // 4, 1)
    y = values(r, contract.ADC, (t, 12))
    _, node = golden.run(y, *registers(r, (t, 4)), internal=True)
    w = np.stack([node["yc"][:, i:i + 9] for i in range(4)], 1)    # samples 4..7 never wrap
    want = node["slope"][:, 4:8]
    assert np.array_equal(want, reference.slope(w))
    await apply(dut, w, want.ravel())
