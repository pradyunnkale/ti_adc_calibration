"""timing_correction: out = saturate(round(center / 2 - skew * slope / 2^14))."""
from fractions import Fraction
from math import floor

import numpy as np

from tb import contract, golden, reference
from tb.coverage import sample_timing
from tb.env import LENGTH, rng
from tb.harness import compare, tuples, verify
from tb.stimulus import registers, values

SUITE = "timing_correction"


async def apply(dut, c, d, k, want):
    c, d, k, want = np.broadcast_arrays(*(np.asarray(v, dtype=np.int64) for v in (c, d, k, want)))
    pins = [dut.center, dut.derivative, dut.skew_coeff]
    await compare(dut, pins, [dut.corrected_out], [(v[:3], v[3:]) for v in tuples(c, d, k, want)],
                  contract.TIMING_DELAY)
    sample_timing(c, d, k)


async def literal(dut, cases):
    await apply(dut, *np.array(cases).T)


@verify(SUITE)
async def directed_center_ties(dut):
    """No correction: out = center / 2, ties toward +infinity."""
    await literal(dut, [(8, 0, 0, 4), (1, 0, 0, 1), (-1, 0, 0, 0), (2, 0, 0, 1), (-2, 0, 0, -1), (3, 0, 0, 2),
                        (-3, 0, 0, -1), (-5, 1848, 0, -2), (5, 0, 2047, 3)])


@verify(SUITE)
async def directed_product_signs_and_ties(dut):
    """slope 8 x skew 1024 is exactly half an output LSB, and is SUBTRACTED."""
    await literal(dut, [
        (0, 16, 1024, -1), (0, -16, 1024, 1), (0, 16, -1024, 1), (0, -16, -1024, -1),
        (0, 8, 1024, 0), (0, -8, 1024, 1), (0, 8, -1024, 1), (0, -8, -1024, 0),
        (0, 8, 1023, 0), (0, 8, 1025, -1), (0, -8, 1023, 0), (0, -8, 1025, 1),
        (0, 1848, 2047, -231), (0, -1848, -2048, -231), (0, 1848, -2048, 231), (0, -1848, 2047, 231),
        (100, 160, 1024, 40), (-100, 160, 1024, -60)])


@verify(SUITE)
async def directed_saturation(dut):
    """One code either side of each limit, and saturation caused or undone by the correction."""
    await literal(dut, [
        (4094, 0, 0, 2047), (4095, 0, 0, 2047), (4096, 0, 0, 2047), (4727, 0, 0, 2047),
        (-4096, 0, 0, -2048), (-4097, 0, 0, -2048), (-4098, 0, 0, -2048), (-4736, 0, 0, -2048),
        (4092, 0, 0, 2046), (-4094, 0, 0, -2047),
        (4094, 8, -1024, 2047), (4096, 16, 1024, 2047), (4096, 32, 1024, 2046),
        (-4096, 16, 1024, -2048), (-4096, 16, -1024, -2047),
        (4727, 1848, -2048, 2047), (-4736, -1848, -2048, -2048)])


@verify(SUITE)
async def saturation_boundary_sweep(dut):
    """Every center code across both limits: monotonic, no wrap."""
    c = np.r_[np.arange(contract.YC[0], -4000), np.arange(4000, contract.YC[1] + 1)]
    await apply(dut, c, 0, 0, [max(-2048, min(2047, floor(Fraction(int(v), 2) + Fraction(1, 2)))) for v in c])


@verify(SUITE)
async def random_against_exact_rationals(dut):
    r = rng("timing.rational")
    c, d, k = values(r, contract.YC, LENGTH), values(r, contract.SLOPE, LENGTH), values(r, contract.SKEW, LENGTH)
    want = [max(-2048, min(2047, floor(Fraction(a, 2) - Fraction(b * e, 2 ** 14) + Fraction(1, 2))))
            for a, b, e in tuples(c, d, k)]
    await apply(dut, c, d, k, want)


@verify(SUITE)
async def random_against_golden(dut):
    r = rng("timing.golden")
    t = max(LENGTH // 4, 1)
    y = values(r, contract.ADC, (t, 12))
    g, o, k = registers(r, (t, 4))
    out, node = golden.run(y, g, o, k, internal=True)
    c, d, want = (v[:, 4:8] for v in (node["yc"], node["slope"], out))
    assert np.array_equal(want, reference.timing(c, d, k))
    await apply(dut, c.ravel(), d.ravel(), k.ravel(), want.ravel())
