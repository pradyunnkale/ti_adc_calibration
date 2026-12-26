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
        # registers are static until the last output of the run has been taken
        held = slice(a, b + contract.OUTPUT_DELAY - contract.LOOKAHEAD)
        live = ~np.logical_or.accumulate(trace.reset[held])          # a reset ends the processing
        regs = [getattr(trace, f)[a:b] for f in ("gain_delta", "offset", "skew")]
        if any((getattr(trace, f)[held][live] != r[0]).any() for f, r in zip(("gain_delta", "offset", "skew"), regs)):
            raise ValueError("illegal stimulus: registers changed while data was being processed")
        n = reference.stream_nodes(trace.adc[a:b], *regs)
        if engine == "golden":
            v = golden.stream(trace.adc[a:b], *(r[0] for r in regs))
        else:
            v = n["out"]
        word = np.arange(a + 1, b - 1)
        # an asynchronous reset kills words that are captured but not yet output
        keep = np.array([not trace.reset[w + 2:w + contract.OUTPUT_DELAY + 1].any() for w in word])
        cycles.append(word[keep])
        vals.append(v[keep])
        nodes.append((word[keep], {k: a_[keep] for k, a_ in n.items() if k != "yc"}))
    cyc = np.concatenate(cycles) if cycles else np.zeros(0, int)
    val = np.concatenate(vals) if vals else np.zeros((0, 4), int)
    return Expected(cyc + contract.OUTPUT_DELAY, cyc, val, nodes)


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
