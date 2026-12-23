"""Arithmetic complexity ESTIMATES for the four-lane steady-state datapath.

These are operation counts and a unit-gate style proxy, not area, power or
timing. PPA must come from synthesis and place-and-route.

Proxy ("adder bits"): a w-bit add/subtract counts w, an a x b multiplier
counts a*b (one full adder per partial-product bit). Registers are reported
separately in bits.
"""
from math import ceil

from adc import ADC_BITS, NUM_CHANNELS
from coefficient_search import csd_digits
from fixed_point import datapath_widths, register_limits, signed_bits

LANES = NUM_CHANNELS


def sample_buffer(reach, lanes=LANES):
    """Corrected-sample storage for a non-causal FIR of the given reach.

    To output block n (lanes samples) the FIR needs `reach` samples from both
    neighbours. With the newest block taken directly from the preceding
    pipeline register, the buffer keeps lookahead*lanes samples plus the last
    `reach` samples before the block.
    """
    lookahead = ceil(reach / lanes)
    return {"window_samples": lanes + 2 * reach,
            "lookahead_clocks": lookahead,
            "delay_samples": lookahead * lanes + reach}


def estimate(fir_ints, fmt, shift_add=True):
    """Counts for all four lanes. shift_add=False uses real FIR multipliers."""
    w = {r["node"]: r["total_bits"] for r in datapath_widths(fir_ints, fmt)}
    ints = [int(c) for c in fir_ints if c]
    reach = max(k for k, c in enumerate(fir_ints, 1) if c)
    digits = sum(len(csd_digits(c)) for c in ints)
    wd, wacc = w["d_k difference"], w["FIR accumulator"]
    # C_i - 1 is stored, so C*y = y + (C-1)*y: narrower multiplier, one adder.
    span_ints = register_limits(fmt.gain_span, fmt.gain_frac)
    span_bits = signed_bits(*span_ints)
    c_bits = max(abs(c) for c in ints).bit_length() + 1

    general = 2                                   # C_i and K_i, per lane
    const_mult = 0 if shift_add else len(ints)
    diffs = len(ints)
    fir_adds = digits - 1 if shift_add else len(ints) - 1
    other_adds = 3                                # +y, +D_i, final subtract
    sa_ops = digits - len(ints) if shift_add else 0

    mult_bits = ADC_BITS * span_bits + w["K_i skew register"] * w["slope"]
    if not shift_add:
        mult_bits += len(ints) * wd * c_bits
    add_bits = (diffs * wd + fir_adds * wacc + 2 * w["C_i*y + D_i"] + w["yc - correction"])
    buf = sample_buffer(reach)
    return {
        "taps_used": 2 * reach + 1,
        "general_multipliers": LANES * general,
        "constant_multipliers": LANES * const_mult,
        "adders_subtractors": LANES * (diffs + fir_adds + other_adds),
        "shift_add_operations": LANES * sa_ops,
        "nonzero_digits": digits,
        "gain_multiplier": f"{ADC_BITS}x{span_bits}",
        "skew_multiplier": f"{w['slope']}x{w['K_i skew register']}",
        "fir_accumulator_bits": wacc,
        **buf,
        "delay_register_bits": buf["delay_samples"] * w["yc corrected sample"],
        "coefficient_register_bits": NUM_CHANNELS * (
            span_bits + w["D_i offset register"] + w["K_i skew register"]),
        "fir_adder_bits_proxy": LANES * (diffs * wd + fir_adds * wacc
                                         + (0 if shift_add else len(ints) * wd * c_bits)),
        "adder_bits_proxy": LANES * (mult_bits + add_bits),
    }
