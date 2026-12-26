"""Constrained-random values and stream traces."""
from dataclasses import dataclass

import numpy as np

from .contract import ADC, GAIN_DELTA, LOOKAHEAD, OFFSET, OUTPUT_DELAY, PIPELINE, SKEW


def values(rng, limits, shape):
    """Uniform, with extra weight on the corners and around zero."""
    lo, hi = limits
    corners = np.array([lo, lo + 1, -2, -1, 0, 1, 2, hi - 1, hi])
    kind = rng.random(shape)
    v = rng.integers(lo, hi + 1, shape)
    v = np.where(kind < 0.2, rng.choice(corners, shape), v)
    return np.where(kind > 0.9, rng.integers(-16, 17, shape), v)


def registers(rng, shape):
    return values(rng, GAIN_DELTA, shape), values(rng, OFFSET, shape), values(rng, SKEW, shape)


def waveform(rng, n):
    """One of several signal shapes, all legal 10-bit codes."""
    kind = rng.integers(6)
    t = np.arange(n)
    if kind == 0:
        y = 511 * np.sin(2 * np.pi * rng.uniform(0, .5) * t + rng.uniform(0, 7))
    elif kind == 1:
        y = rng.choice([ADC[0], ADC[1]], n)
    elif kind == 2:
        y = np.full(n, rng.integers(ADC[0], ADC[1] + 1))
    elif kind == 3:
        y = (t * rng.integers(-40, 41) + rng.integers(1024)) % 1024 - 512
    else:
        y = values(rng, ADC, n)
    return np.clip(np.round(y), *ADC).astype(np.int64)


@dataclass
class Trace:
    """One row per clock cycle: what is on the pins at that rising edge."""
    valid: np.ndarray       # (R,)
    reset: np.ndarray       # (R,) True = n_rst low
    adc: np.ndarray         # (R, 4)
    gain_delta: np.ndarray
    offset: np.ndarray
    skew: np.ndarray

    def __len__(self):
        return len(self.valid)

    @classmethod
    def constant_registers(cls, adc, gain_delta=0, offset=0, skew=0, valid=None):
        adc = np.asarray(adc, dtype=np.int64).reshape(-1, 4)
        r = len(adc)
        reg = lambda v: np.broadcast_to(np.asarray(v, dtype=np.int64), (r, 4)).copy()
        return cls(np.ones(r, bool) if valid is None else np.asarray(valid, bool), np.zeros(r, bool),
                   adc, reg(gain_delta), reg(offset), reg(skew))

    @classmethod
    def join(cls, traces):
        return cls(*(np.concatenate([getattr(t, f) for t in traces]) for f in cls.__dataclass_fields__))

    def runs(self):
        """(start, stop) of every maximal run of accepted words."""
        ok = np.concatenate([[False], self.valid & ~self.reset, [False]])
        edges = np.flatnonzero(ok[1:] != ok[:-1])
        return list(zip(edges[::2], edges[1::2]))


def idle(rng, rows, reset=False):
    """Invalid cycles with junk on every data pin: nothing may leak through."""
    g, o, s = registers(rng, (rows, 4))
    return Trace(np.zeros(rows, bool), np.full(rows, reset), values(rng, ADC, (rows, 4)), g, o, s)


def hold_registers(gap, burst):
    """Registers stay put until the last word is out; they may change after that."""
    rows = OUTPUT_DELAY - LOOKAHEAD
    for name in ("gain_delta", "offset", "skew"):
        getattr(gap, name)[:rows] = getattr(burst, name)[-1]
    return gap


def random_trace(rng, rows):
    """Bursts of random length, registers constant within a burst.

    New registers need a reset or a gap long enough to empty the pipeline. Short
    gaps, which leave words of two bursts in flight, keep the registers.
    """
    parts, used, regs = [], 0, None
    while used < rows:
        m = int(rng.choice([1, 2, 3, 4, 5, rng.integers(6, 40), rng.integers(40, 200)],
                           p=[.1, .1, .1, .1, .1, .35, .15]))
        regs = regs or registers(rng, 4)
        burst = Trace.constant_registers(waveform(rng, 4 * m), *regs)
        parts.append(burst)
        kind, n = rng.random(), int(rng.choice([1, 2, 3, rng.integers(4, 9)]))
        reset = kind >= 0.9 and m >= 3      # a short reset between bursts
        if reset:
            n = int(rng.integers(1, 3))
        elif kind < 0.12:                   # reset while the burst is still arriving
            burst.reset[int(rng.integers(m)):] = True
        elif kind < 0.5:                    # drain, then change registers
            n += PIPELINE
        parts.append(hold_registers(idle(rng, n, reset), burst))
        if reset or kind < 0.5:
            regs = None
        else:                               # still in use by the next burst
            for name, v in zip(("gain_delta", "offset", "skew"), regs):
                getattr(parts[-1], name)[:] = v
        used += m + n
    return Trace.join(parts)
