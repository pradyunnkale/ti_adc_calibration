"""gain_offset: yc = round(y (1 + gain_delta / 2^14) + offset / 2^5), 3 fraction bits."""
from fractions import Fraction
from math import floor

import numpy as np

from tb import contract, golden, reference
from tb.coverage import sample_gain_offset
from tb.env import LENGTH, rng
from tb.harness import compare, tuples, verify
from tb.stimulus import registers, values

SUITE = "gain_offset"


async def apply(dut, y, g, o, want):
    y, g, o, want = np.broadcast_arrays(*(np.asarray(v, dtype=np.int64) for v in (y, g, o, want)))
    pins = [dut.adc_in, dut.gain_delta, dut.offset_coeff]
    await compare(dut, pins, [dut.corrected_out], [(v[:3], v[3:]) for v in tuples(y, g, o, want)],
                  contract.GAIN_OFFSET_DELAY)
    sample_gain_offset(y, g, o)


async def literal(dut, cases):
    await apply(dut, *np.array(cases).T)


@verify(SUITE)
async def directed_offset_and_ties(dut):
    """y = 0: yc = offset / 4, ties toward +infinity. Hand-computed."""
    await literal(dut, [
        # adc, gain_delta, offset, yc
        (0, 0, 0, 0), (0, 0, 1, 0), (0, 0, 2, 1), (0, 0, 3, 1), (0, 0, 4, 1), (0, 0, 6, 2),
        (0, 0, -1, 0), (0, 0, -2, 0), (0, 0, -3, -1), (0, 0, -4, -1), (0, 0, -6, -1), (0, 0, -7, -2),
        # +-64 * 2^9 is where a 16-bit alignment shift would overflow
        (0, 0, 63, 16), (0, 0, 64, 16), (0, 0, -64, -16), (0, 0, -65, -16), (0, 0, 511, 128), (0, 0, -512, -128)])


@verify(SUITE)
async def directed_gain_signs_and_ties(dut):
    """y = +-1: yc = +-(8 + gain_delta / 2048), all four sign combinations."""
    await literal(dut, [
        (1, 1023, 0, 8), (1, 1024, 0, 9), (1, 1025, 0, 9), (1, -1023, 0, 8), (1, -1024, 0, 8), (1, -1025, 0, 7),
        (-1, 1023, 0, -8), (-1, 1024, 0, -8), (-1, 1025, 0, -9),
        (-1, -1023, 0, -8), (-1, -1024, 0, -7), (-1, -1025, 0, -7),
        (100, 1024, 0, 850), (-100, 1024, 0, -850), (100, -1024, 0, 750), (-100, -1024, 0, -750)])


@verify(SUITE)
async def directed_extremes(dut):
    """Corners of all three inputs, including the reachable output extremes."""
    await literal(dut, [
        (511, 2047, 511, 4727), (-512, 2047, -512, -4736), (511, -2048, 0, 3577), (-512, -2048, 0, -3584),
        (-512, 2047, 511, -4480), (511, 0, 0, 4088), (-512, 0, 0, -4096), (511, -2048, -512, 3449),
        (-512, -2048, 511, -3456)])


@verify(SUITE)
async def gain_delta_is_c_minus_one(dut):
    """The port holds C - 1, not C.

    gain_delta = 0 must mean unity gain (a port holding C would give zero), and
    the 12-bit port must cover exactly the model's 16-bit C register range.
    """
    y = np.arange(contract.ADC[0], contract.ADC[1] + 1)
    await apply(dut, y, 0, 0, 8 * y)

    assert golden.C_LIMITS == (14336, 18431)
    assert tuple(c - contract.GAIN_ONE for c in golden.C_LIMITS) == contract.GAIN_DELTA
    # every register code, against exact rationals with the FULL coefficient
    c = np.arange(golden.C_LIMITS[0], golden.C_LIMITS[1] + 1)
    for sample in (-512, -333, -1, 1, 257, 511):
        want = [floor(Fraction(int(v), 2 ** 14) * sample * 8 + Fraction(1, 2)) for v in c]
        await apply(dut, sample, c - 2 ** 14, 0, want)
    # the conversion helper refuses what the port cannot hold
    for bad in (golden.C_LIMITS[0] - 1, golden.C_LIMITS[1] + 1):
        try:
            golden.rtl_regs({"C": np.array([bad] * 4), "D": np.zeros(4, int), "K": np.zeros(4, int)})
        except ValueError:
            continue
        raise AssertionError(f"C = {bad} was accepted")


@verify(SUITE)
async def exhaustive_offset_codes(dut):
    o = np.arange(contract.OFFSET[0], contract.OFFSET[1] + 1)
    for y in (-512, 0, 511):
        await apply(dut, y, 0, o, [floor(Fraction(8 * y) + Fraction(int(v), 4) + Fraction(1, 2)) for v in o])


@verify(SUITE)
async def random_against_golden(dut):
    r = rng("gain_offset.random")
    n = LENGTH // 4 * 4
    y = values(r, contract.ADC, (n // 4, 4))
    g, o, _ = registers(r, y.shape)
    _, node = golden.run(y, g, o, np.zeros_like(y), internal=True)
    yc = node["yc"].ravel()
    assert np.array_equal(yc, reference.gain_offset(y, g, o).ravel())   # two independent predictions
    await apply(dut, y.ravel(), g.ravel(), o.ravel(), yc)
