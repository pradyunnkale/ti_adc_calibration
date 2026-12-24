"""Independent integer reference, written from the RTL specification table.

It must not import model/. Python and int64 floor division are exact, and
round_half_up is checked against fractions.Fraction in the directed tests.
"""
import numpy as np

from .contract import GAIN_ONE, OUT_DEN, OUTPUT, REACH, SLOPE_DEN, TAPS, YC_DEN


def round_half_up(num, den):
    return (2 * num + den) // (2 * den)


def yc_numerator(y, gain_delta, offset):
    return y * (GAIN_ONE + gain_delta) + offset * 512


def gain_offset(y, gain_delta, offset):
    return round_half_up(yc_numerator(y, gain_delta, offset), YC_DEN)


def slope_numerator(window):
    """window: (..., 9) with the centre at index 4."""
    return sum(c * (window[..., REACH + k] - window[..., REACH - k]) for k, c in enumerate(TAPS, 1))


def slope(window):
    return round_half_up(slope_numerator(window), SLOPE_DEN)


def out_numerator(center, derivative, skew):
    return center * 8192 - skew * derivative


def timing_unsaturated(center, derivative, skew):
    return round_half_up(out_numerator(center, derivative, skew), OUT_DEN)


def timing(center, derivative, skew):
    return np.clip(timing_unsaturated(center, derivative, skew), *OUTPUT)


def stream_nodes(adc, gain_delta, offset, skew):
    """Every node for a run of M contiguous words, arrays of shape (M, 4).

    Row r of the result is what the RTL shows in the cycle that captures word
    r + 2, i.e. it belongs to centre word r + 1. Gain and offset act on the word
    being captured; skew acts combinationally on the word being output.
    """
    yc = gain_offset(adc, gain_delta, offset)
    flat = yc.reshape(-1)
    m = len(adc)
    idx = 4 * np.arange(m - 2)[:, None, None] + np.arange(4)[:, None] + np.arange(9)
    win = flat[idx]
    num_s = slope_numerator(win)
    s = round_half_up(num_s, SLOPE_DEN)
    c, k = win[..., REACH], skew[2:]
    return {"yc": yc, "center": c, "slope_num": num_s, "slope": s,
            "out_num": out_numerator(c, s, k), "unsat": timing_unsaturated(c, s, k),
            "out": timing(c, s, k)}
