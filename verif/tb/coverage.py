"""Functional coverage: declared bins, vectorised sampling, JSON per test.

Bins are declared up front so an unhit bin is reported as a hole. Sampling runs
after the scoreboard passed, so a bin counts only stimulus that was CHECKED.
"""
import json
from collections import Counter

import numpy as np

from . import contract, reference
from .env import OUT, SEED

ROUND = ["exact", "below_half", "tie", "above_half"]
SIGN = ["neg", "pos"]
LEVEL = ["min", "neg", "minus1", "zero", "plus1", "pos", "max"]
SAT = ["neg_clipped", "at_min", "inside", "at_max", "pos_clipped"]


def _cross(*axes):
    names = [""]
    for axis in axes:
        names = [f"{a}{'/' if a else ''}{b}" for a in names for b in axis]
    return names


CH = [f"ch{i}" for i in range(4)]
DECLARED = {
    "gain_offset.adc": LEVEL, "gain_offset.gain_delta": LEVEL, "gain_offset.offset": LEVEL,
    "gain_offset.round": _cross(SIGN, ROUND), "gain_offset.signs": _cross(SIGN, SIGN, SIGN),
    "gain_offset.result": ["at_min", "inside", "at_max"],
    "fir.round": _cross(SIGN, ROUND), "fir.slope": LEVEL,
    "fir.tap_signs": [f"d{k}/{s}" for k in range(1, 5) for s in SIGN],
    "timing.skew": LEVEL, "timing.slope": LEVEL, "timing.round": _cross(SIGN, ROUND),
    "timing.saturation": SAT, "timing.signs": _cross(SIGN, SIGN, SIGN),
    "buffer.control": ["first_valid", "gap_1", "gap_long", "reset_while_valid", "reset_idle", "short_burst"],
    "top.adc": _cross(CH, LEVEL), "top.gain_delta": _cross(CH, LEVEL), "top.offset": _cross(CH, LEVEL),
    "top.skew": _cross(CH, LEVEL), "top.saturation": _cross(CH, SAT),
    "top.round_yc": _cross(CH, ROUND), "top.round_slope": _cross(CH, ROUND), "top.round_out": _cross(CH, ROUND),
    "top.slope_x_skew": _cross(CH, SIGN, SIGN),
    "top.registers": ["all_channels_equal", "all_channels_different", "changed_in_gap", "changed_while_valid"],
    "top.burst": ["1", "2", "3", "4", "5_to_39", "40_plus"],
    "top.gap": ["1", "2", "3_plus"],
    "top.reset": ["while_output_valid", "while_filling", "while_idle", "with_valid_in_high"],
}
_hits = {p: Counter() for p in DECLARED}


def hit(point, name, count=1):
    if name not in DECLARED[point]:
        raise KeyError(f"{point}: undeclared bin {name}")
    if count:
        _hits[point][name] += int(count)


def _masks(point, masks, prefix=""):
    for name, mask in masks.items():
        hit(point, prefix + name, np.count_nonzero(mask))


def _level(v, limits):
    lo, hi = limits
    return {"min": v == lo, "neg": (v > lo) & (v < -1), "minus1": v == -1, "zero": v == 0, "plus1": v == 1,
            "pos": (v > 1) & (v < hi), "max": v == hi}


def _round(num, den):
    r = np.mod(num, den)
    return {"exact": r == 0, "below_half": (r > 0) & (2 * r < den), "tie": 2 * r == den, "above_half": 2 * r > den}


def _sat(v):
    lo, hi = contract.OUTPUT
    return {"neg_clipped": v < lo, "at_min": v == lo, "inside": (v > lo) & (v < hi), "at_max": v == hi,
            "pos_clipped": v > hi}


def _signed(masks, num):
    return {f"{s}/{k}": m & side for s, side in (("neg", num < 0), ("pos", num > 0)) for k, m in masks.items()}


def _signs(*vs):
    out = {"": np.ones(np.shape(vs[0]), bool)}
    for v in vs:
        out = {f"{k}{'/' if k else ''}{s}": m & side for k, m in out.items()
               for s, side in (("neg", v < 0), ("pos", v > 0))}
    return out


def sample_gain_offset(y, g, o):
    num = reference.yc_numerator(y, g, o)
    yc = reference.gain_offset(y, g, o)
    _masks("gain_offset.adc", _level(y, contract.ADC))
    _masks("gain_offset.gain_delta", _level(g, contract.GAIN_DELTA))
    _masks("gain_offset.offset", _level(o, contract.OFFSET))
    _masks("gain_offset.round", _signed(_round(num, contract.YC_DEN), num))
    _masks("gain_offset.signs", _signs(y, g, o))
    lo, hi = contract.YC
    _masks("gain_offset.result", {"at_min": yc == lo, "inside": (yc > lo) & (yc < hi), "at_max": yc == hi})


def sample_fir(window):
    num = reference.slope_numerator(window)
    _masks("fir.round", _signed(_round(num, contract.SLOPE_DEN), num))
    _masks("fir.slope", _level(reference.slope(window), contract.SLOPE))
    for k in range(1, 5):
        d = window[..., 4 + k] - window[..., 4 - k]
        _masks("fir.tap_signs", _signs(d), f"d{k}/")


def sample_timing(c, d, k):
    num = reference.out_numerator(c, d, k)
    _masks("timing.skew", _level(k, contract.SKEW))
    _masks("timing.slope", _level(d, contract.SLOPE))
    _masks("timing.round", _signed(_round(num, contract.OUT_DEN), num))
    _masks("timing.saturation", _sat(reference.timing_unsaturated(c, d, k)))
    _masks("timing.signs", _signs(c, d, k))


def _stream_control(trace):
    runs = trace.runs()
    for i, (a, b) in enumerate(runs):
        m = b - a
        hit("top.burst", str(m) if m < 5 else "5_to_39" if m < 40 else "40_plus")
        if i:
            gap = a - runs[i - 1][1]
            hit("top.gap", str(gap) if gap < 3 else "3_plus")
    regs = np.concatenate([trace.gain_delta, trace.offset, trace.skew], axis=1)
    change = (regs[1:] != regs[:-1]).any(1)
    live = trace.valid & ~trace.reset
    hit("top.registers", "changed_while_valid", (change & live[1:] & live[:-1]).sum())
    hit("top.registers", "changed_in_gap", (change & ~(live[1:] & live[:-1])).sum())
    fill = 0
    for r in range(len(trace)):
        if trace.reset[r]:
            if r == 0 or not trace.reset[r - 1]:
                hit("top.reset", ["while_idle", "while_filling", "while_filling", "while_output_valid"][min(fill, 3)])
            hit("top.reset", "with_valid_in_high", trace.valid[r])
            fill = 0
        else:
            fill = fill + 1 if trace.valid[r] else 0


def sample_top(trace, expected):
    """`expected` must come from predict(trace, 'reference')."""
    _stream_control(trace)
    for rows, n in expected.nodes:
        y, g, o, k = (getattr(trace, f)[rows] for f in ("adc", "gain_delta", "offset", "skew"))
        # words 1..M-2 are output centres; count registers and samples only there
        num = reference.yc_numerator(y, g, o)[1:-1]
        y, g, o, k_out = y[1:-1], g[1:-1], o[1:-1], k[2:]
        for i, ch in enumerate(CH):
            _masks("top.adc", _level(y[:, i], contract.ADC), ch + "/")
            _masks("top.gain_delta", _level(g[:, i], contract.GAIN_DELTA), ch + "/")
            _masks("top.offset", _level(o[:, i], contract.OFFSET), ch + "/")
            _masks("top.skew", _level(k_out[:, i], contract.SKEW), ch + "/")
            _masks("top.saturation", _sat(n["unsat"][:, i]), ch + "/")
            _masks("top.round_yc", _round(num[:, i], contract.YC_DEN), ch + "/")
            _masks("top.round_slope", _round(n["slope_num"][:, i], contract.SLOPE_DEN), ch + "/")
            _masks("top.round_out", _round(n["out_num"][:, i], contract.OUT_DEN), ch + "/")
            _masks("top.slope_x_skew", _signs(n["slope"][:, i], k_out[:, i]), ch + "/")
        regs = np.stack([g, o, k_out], -1)
        hit("top.registers", "all_channels_equal", (regs == regs[:, :1]).all((1, 2)).sum())
        differ = [(regs[:, i] != regs[:, j]).any(1) for i in range(4) for j in range(i)]
        hit("top.registers", "all_channels_different", np.logical_and.reduce(differ).sum())


def write(suite):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "functional.json").write_text(json.dumps(
        {"suite": suite, "seed": SEED, "hits": {p: dict(c) for p, c in _hits.items() if c}}, indent=1))


def merge(paths):
    total = {p: Counter() for p in DECLARED}
    for path in paths:
        for point, c in json.loads(path.read_text())["hits"].items():
            total[point].update(c)
    return total


def report(total, only=None):
    """(markdown text, bins hit, bins declared)."""
    lines, hit_n, all_n = ["| Point | Bins hit | Missing |", "|---|---|---|"], 0, 0
    for point, names in DECLARED.items():
        if only and not any(point.startswith(o) for o in only):
            continue
        missing = [n for n in names if not total[point][n]]
        hit_n += len(names) - len(missing)
        all_n += len(names)
        lines.append(f"| {point} | {len(names) - len(missing)}/{len(names)} | {', '.join(missing) or '-'} |")
    return "\n".join(lines) + "\n", hit_n, all_n
