"""Adapter to the bit-accurate model in model/fixed_point.py (never modified).

The model stores the full coefficient C (16 bits). The RTL stores
gain_delta = C - 2^14 (12 bits). The conversion exists only here.
"""
import numpy as np

from config import load_config
from fixed_point import FixedPointFormat, correct, register_limits

from .contract import GAIN_DELTA, GAIN_ONE

CFG = load_config()
_REC = CFG["recommended"]
_CAND = CFG["candidates"][_REC["candidate"]]
INTS = tuple(_CAND["ints"])
FMT = FixedPointFormat(**{k: _REC[k] for k in ("gain_frac", "offset_frac", "skew_frac", "data_frac",
                                               "slope_frac", "out_frac")}, fir_frac=_CAND["frac"])
C_LIMITS = register_limits(FMT.gain_span, FMT.gain_frac, 1)


def model_regs(gain_delta, offset, skew):
    as64 = lambda v: np.asarray(v, dtype=np.int64)
    return {"C": as64(gain_delta) + GAIN_ONE, "D": as64(offset), "K": as64(skew),
            "c": np.array(INTS, dtype=np.int64)}


def rtl_regs(regs):
    """Model registers -> (gain_delta, offset, skew) for the RTL ports."""
    delta = np.asarray(regs["C"]) - GAIN_ONE
    if delta.min() < GAIN_DELTA[0] or delta.max() > GAIN_DELTA[1]:
        raise ValueError("C - 1 does not fit the 12-bit gain_delta port")
    return delta, np.asarray(regs["D"]), np.asarray(regs["K"])


def run(samples, gain_delta, offset, skew, internal=False):
    """Circular correction of (..., N) samples with (..., 4) registers."""
    return correct(np.asarray(samples), model_regs(gain_delta, offset, skew), FMT, internal)


def stream(adc, gain_delta, offset, skew):
    """(M, 4) words, one register set -> (M - 2, 4) outputs with a full window.

    correct() uses np.roll, so its first and last 4 samples mix opposite ends
    of the record. No streaming hardware sees those windows; they are dropped.
    """
    return run(np.asarray(adc).reshape(-1), gain_delta, offset, skew).reshape(-1, 4)[1:-1]
