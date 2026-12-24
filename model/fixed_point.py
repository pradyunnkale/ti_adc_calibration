"""Bit-accurate integer model of the steady-state correction datapath.

Runtime equations (all signals are integers with an implied binary point):

    s     = C_i * y  +  D_i                    C_i = 1/G_i,  D_i = -o_i/G_i
    yc    = round(s -> FI)                     gain/offset corrected sample
    d_k   = yc[n+k] - yc[n-k]                  exact
    acc   = sum_k c_k d_k                      exact, FI + FH fractional bits
    slope = round(acc -> FS)                   derivative per sample period
    corr  = K_i * slope                        K_i = tau_i * Fs (folded, no divide)
    out   = saturate(round(yc - corr -> FO))

Folding Fs into K_i makes K_i dimensionless (skew in sample periods), so the
datapath has no division and no Fs. folded=True instead stores the products
h_ik = K_i c_k and skips the slope/K stage.

Only the foreground calibration step (quantise_parameters) touches floating
point. correct() rejects non-integer input.
"""
from dataclasses import dataclass, replace

import numpy as np

from adc import ADC_BITS, FS, NUM_CHANNELS

ROUNDING_MODES = ("truncate", "nearest", "nearest_even")


def shift_round(x, shift, mode="nearest"):
    """x / 2**shift with explicit integer rounding; negative shift is exact."""
    if shift <= 0:
        return x << -shift
    if mode == "truncate":                    # floor, i.e. drop the LSBs
        return x >> shift
    half = 1 << (shift - 1)
    if mode == "nearest":                     # ties toward +infinity
        return (x + half) >> shift
    if mode == "nearest_even":
        q = (x + half) >> shift
        tie = (x & ((1 << shift) - 1)) == half
        return q - (tie & (q & 1))
    raise ValueError(mode)


def signed_limits(bits):
    return -(1 << (bits - 1)), (1 << (bits - 1)) - 1


def saturate(x, bits):
    lo, hi = signed_limits(bits)
    return np.clip(x, lo, hi)


def wrap(x, bits):
    """Two's-complement wrap: what hardware without saturation would output."""
    lo, _ = signed_limits(bits)
    return ((x - lo) & ((1 << bits) - 1)) + lo


def signed_bits(lo, hi):
    """Smallest two's-complement width that holds every integer in [lo, hi]."""
    bits = 1
    while not (signed_limits(bits)[0] <= lo and hi <= signed_limits(bits)[1]):
        bits += 1
    return bits


@dataclass(frozen=True)
class FixedPointFormat:
    gain_frac: int = 14          # C_i
    offset_frac: int = 6         # D_i
    skew_frac: int = 16          # K_i
    fir_frac: int = 10           # c_k
    data_frac: int = 4           # yc
    slope_frac: int = 4          # slope
    out_frac: int = 0            # final output; 0 = signed 10-bit
    rounding: str = "nearest"
    saturate_output: bool = True
    folded: bool = False
    # programmable register ranges (half-open for the upper end)
    gain_span: float = 0.125     # C_i in [1 - span, 1 + span)
    offset_span: float = 16.0    # LSB
    skew_span: float = 2.0 ** -5  # sample periods, 78.1 ps at 400 MS/s


# Every other source far below the one under study; still fits in 63 bits.
FINE = FixedPointFormat(gain_frac=22, offset_frac=16, skew_frac=24, fir_frac=20,
                        data_frac=12, slope_frac=12, out_frac=12)


def quantise(value, frac, lo=None, hi=None):
    """Offline coefficient quantisation: nearest, then clamp to the register."""
    q = np.floor(np.asarray(value, dtype=float) * 2.0 ** frac + 0.5).astype(np.int64)
    return q if lo is None else np.clip(q, lo, hi)


def register_limits(span, frac, centre=0.0):
    lo = int(np.ceil((centre - span) * 2 ** frac))
    hi = max(int(np.ceil((centre + span) * 2 ** frac)) - 1, lo)
    return lo, hi


def quantise_parameters(gain_est, offset_est, skew_est, coeffs, fmt, fir_ints=None):
    """Float estimates -> integer registers. Channel arrays are (..., 4)."""
    gain_est, offset_est = np.asarray(gain_est), np.asarray(offset_est)
    k = np.asarray(skew_est) * FS
    c = quantise(coeffs, fmt.fir_frac) if fir_ints is None else np.asarray(fir_ints, np.int64)
    regs = {
        "C": quantise(1 / gain_est, fmt.gain_frac, *register_limits(fmt.gain_span, fmt.gain_frac, 1)),
        "D": quantise(-offset_est / gain_est, fmt.offset_frac, *register_limits(fmt.offset_span, fmt.offset_frac)),
        "K": quantise(k, fmt.skew_frac, *register_limits(fmt.skew_span, fmt.skew_frac)),
        "c": c,
    }
    if fmt.folded:
        regs["h"] = quantise(k[..., None] * np.asarray(coeffs), fmt.skew_frac)
    return regs


def _per_sample(reg, ndim_samples, n):
    """(..., 4) register -> broadcastable (..., 1.., n) sample array.

    Widened to int64 here: shifting a narrower register would overflow silently.
    """
    reg = np.asarray(reg, dtype=np.int64)
    reg = reg.reshape(reg.shape[:-1] + (1,) * (ndim_samples - reg.ndim) + (NUM_CHANNELS,))
    return reg[..., np.arange(n) % NUM_CHANNELS]


def correct(samples, regs, fmt, return_internal=False):
    """Integer-only correction of (..., N) samples; circular FIR boundary."""
    samples = np.asarray(samples)
    if not np.issubdtype(samples.dtype, np.integer):
        raise TypeError("the bit-accurate datapath accepts integers only")
    for name, reg in regs.items():
        if not np.issubdtype(np.asarray(reg).dtype, np.integer):
            raise TypeError(f"register {name} is not an integer")
    widths = datapath_widths(regs["c"], fmt)
    if max(row["total_bits"] for row in widths) > 63:
        raise OverflowError("format exceeds the 64-bit simulation word")

    y = samples.astype(np.int64)
    n, nd = y.shape[-1], y.ndim
    f = fmt

    # Gain and offset: align binary points, add, round once.
    fs = max(f.gain_frac, f.offset_frac)
    s = ((_per_sample(regs["C"], nd, n) * y) << (fs - f.gain_frac)) \
        + (_per_sample(regs["D"], nd, n) << (fs - f.offset_frac))
    yc = shift_round(s, fs - f.data_frac, f.rounding)

    def diff(k):
        return np.roll(yc, -k, -1) - np.roll(yc, k, -1)

    if f.folded:
        h = regs["h"]
        corr = np.zeros_like(yc)
        for k in range(1, h.shape[-1] + 1):
            corr += _per_sample(h[..., k - 1], nd, n) * diff(k)
        corr_frac = f.data_frac + f.skew_frac
        slope = None
    else:
        acc = np.zeros_like(yc)
        for k, c in enumerate(regs["c"], start=1):
            acc += int(c) * diff(k)
        slope = shift_round(acc, f.data_frac + f.fir_frac - f.slope_frac, f.rounding)
        corr = _per_sample(regs["K"], nd, n) * slope
        corr_frac = f.slope_frac + f.skew_frac

    fr = max(corr_frac, f.data_frac)
    full = (yc << (fr - f.data_frac)) - (corr << (fr - corr_frac))
    out = shift_round(full, fr - f.out_frac, f.rounding)
    bits = ADC_BITS + f.out_frac
    result = saturate(out, bits) if f.saturate_output else wrap(out, bits)
    if return_internal:
        return result, {"s": s, "yc": yc, "slope": slope, "corr": corr,
                        "full": full, "out": out}
    return result


def datapath_widths(fir_ints, fmt):
    """Analytical worst-case integer bounds and widths of every node.

    Bounds use register ranges (not estimated values) and an adversarial
    input, so widths taken from here cannot overflow for ANY 10-bit input and
    ANY register contents.
    """
    f = fmt
    y_lo, y_hi = signed_limits(ADC_BITS)
    rows = []

    def add(name, lo, hi, frac, note=""):
        bits = signed_bits(lo, hi)
        rows.append({"node": name, "signed": True, "total_bits": bits,
                     "integer_bits": bits - frac, "fraction_bits": frac,
                     "min_int": lo, "max_int": hi,
                     "min_value": lo / 2 ** frac, "max_value": hi / 2 ** frac,
                     "note": note})
        return lo, hi

    def product(a, b):
        p = [x * y for x in a for y in b]
        return min(p), max(p)

    def rounded(rng, shift):
        return tuple(int(shift_round(v, shift, f.rounding)) for v in rng)

    y = add("y (ADC input)", y_lo, y_hi, 0)
    C = add("C_i gain register", *register_limits(f.gain_span, f.gain_frac, 1), f.gain_frac,
            "store C_i - 1 to drop the redundant leading bits")
    D = add("D_i offset register", *register_limits(f.offset_span, f.offset_frac), f.offset_frac)
    K = add("K_i skew register", *register_limits(f.skew_span, f.skew_frac), f.skew_frac,
            "negative integer_bits: leading bits are implied sign copies")
    p = add("C_i*y product", *product(C, y), f.gain_frac)
    fs = max(f.gain_frac, f.offset_frac)
    s = add("C_i*y + D_i", (p[0] << fs - f.gain_frac) + (D[0] << fs - f.offset_frac),
            (p[1] << fs - f.gain_frac) + (D[1] << fs - f.offset_frac), fs)
    yc = add("yc corrected sample", *rounded(s, fs - f.data_frac), f.data_frac, "rounded")
    d = add("d_k difference", yc[0] - yc[1], yc[1] - yc[0], f.data_frac)

    if f.folded:
        l1 = sum(abs(int(c)) for c in fir_ints) / 2 ** f.fir_frac
        peak = int(np.ceil(l1 * max(abs(K[0]), K[1]) + len(fir_ints))) * d[1]
        corr, corr_frac = add("folded correction", -peak, peak, f.data_frac + f.skew_frac), \
            f.data_frac + f.skew_frac
    else:
        l1 = sum(abs(int(c)) for c in fir_ints)
        largest = max(abs(int(c)) for c in fir_ints)
        add("c_k*d_k largest product", -largest * d[1], largest * d[1], f.data_frac + f.fir_frac)
        guard = int(np.ceil(np.log2(len(fir_ints)))) if len(fir_ints) > 1 else 0
        acc = add("FIR accumulator", -l1 * d[1], l1 * d[1], f.data_frac + f.fir_frac,
                  f"L1 bound; the generic rule would add {guard} guard bits to the largest product")
        slope = add("slope", *rounded(acc, f.data_frac + f.fir_frac - f.slope_frac),
                    f.slope_frac, "rounded")
        corr = add("K_i*slope product", *product(K, slope), f.slope_frac + f.skew_frac)
        corr_frac = f.slope_frac + f.skew_frac
    fr = max(corr_frac, f.data_frac)
    full = add("yc - correction", (yc[0] << fr - f.data_frac) - (corr[1] << fr - corr_frac),
               (yc[1] << fr - f.data_frac) - (corr[0] << fr - corr_frac), fr)
    add("output before saturation", *rounded(full, fr - f.out_frac), f.out_frac,
        f"rounded; saturates to {ADC_BITS + f.out_frac} bits")
    return rows


__all__ = ["FixedPointFormat", "FINE", "replace", "quantise_parameters", "correct",
           "datapath_widths", "shift_round", "saturate", "wrap", "signed_limits",
           "signed_bits", "quantise", "register_limits", "ROUNDING_MODES"]
