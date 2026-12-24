"""Cycle-accurate scoreboard for the four-lane stream."""
from dataclasses import dataclass, field

import numpy as np

from . import contract, golden, reference


@dataclass
class Expected:
    """Predicted outputs. `cycle` indexes trace rows, `word` the centre word."""
    cycle: np.ndarray            # (E,)
    word: np.ndarray             # (E,) trace row that carried the centre word
    values: np.ndarray           # (E, 4)
    nodes: list = field(default_factory=list)   # reference internals, for coverage


def predict(trace, engine="golden"):
    """Expected outputs of a trace, from the golden model or the reference."""
    cycles, vals, nodes = [], [], []
    for a, b in trace.runs():
        if b - a < contract.WINDOW_WORDS:
            continue
        k = contract.SKEW_CYCLE_OFFSET
        regs = [trace.gain_delta[a:b], trace.offset[a:b], trace.skew[a + k:b + k]]
        n = reference.stream_nodes(trace.adc[a:b], *regs)
        if engine == "golden":
            if any((r != r[0]).any() for r in regs):
                raise ValueError("the golden model needs constant registers within a run")
            v = golden.stream(trace.adc[a:b], *(r[0] for r in regs))
        else:
            v = n["out"]
        cycles.append(np.arange(a + contract.WINDOW_WORDS - 1, b))
        vals.append(v)
        nodes.append((slice(a, b), n))
    cyc = np.concatenate(cycles) if cycles else np.zeros(0, int)
    val = np.concatenate(vals) if vals else np.zeros((0, 4), int)
    if contract.EXTRA_PIPELINE:                 # reset also kills words inside the pipeline
        keep = np.array([not trace.reset[c:c + contract.EXTRA_PIPELINE + 1].any() for c in cyc], bool)
        cyc, val = cyc[keep], val[keep]
    return Expected(cyc + contract.EXTRA_PIPELINE, cyc - contract.LOOKAHEAD, val, nodes)


class Scoreboard:
    """Feed observe() once per clock. Checks valid_out in EVERY cycle."""

    def __init__(self, expected, log, limit=8):
        self.queue = {int(c): (int(w), tuple(map(int, v)))
                      for c, w, v in zip(expected.cycle, expected.word, expected.values)}
        self.total, self.log, self.limit = len(self.queue), log, limit
        self.errors, self.matched = 0, 0
        self.outputs = []                   # matched words, for SFDR analysis

    def error(self, text):
        self.errors += 1
        if self.errors <= self.limit:
            self.log.error(text)

    def observe(self, cycle, valid, values):
        want = self.queue.pop(cycle, None)
        if want is None:
            if valid:
                self.error(f"cycle {cycle}: valid_out high, no output due (got {values})")
            return
        word, expect = want
        if not valid:
            self.error(f"cycle {cycle}: valid_out low, word {word} was due")
            return
        self.outputs.append(values)
        if values == expect:
            self.matched += 1
            return
        for ch in range(contract.LANES):
            if values[ch] != expect[ch]:
                self.error(f"cycle {cycle} word {word} channel {ch} (sample {4 * word + ch}): "
                           f"got {values[ch]}, expected {expect[ch]}")

    def finish(self):
        for c, (w, _) in sorted(self.queue.items()):
            self.error(f"word {w} due in cycle {c} was never observed")
        assert self.errors == 0, f"{self.errors} scoreboard errors, {self.matched}/{self.total} words matched"
        assert self.matched == self.total
        return self.matched
