"""sample_buffer: three-word window, valid only after three consecutive words."""
from collections import deque

import cocotb
import numpy as np
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, Timer

from tb import contract
from tb.coverage import hit
from tb.env import LENGTH, rng
from tb.harness import verify
from tb.stimulus import values

SUITE = "sample_buffer"


class Bench:
    def __init__(self, dut):
        self.dut = dut
        self.inp = [dut.corrected_in[i] for i in range(4)]
        self.win = [dut.window[i] for i in range(12)]

    async def start(self):
        self.dut.n_rst.value = 0
        self.dut.valid_in.value = 0
        cocotb.start_soon(Clock(self.dut.clk, 10, unit="ns").start())
        await RisingEdge(self.dut.clk)
        await RisingEdge(self.dut.clk)
        await Timer(1, "ns")
        self.dut.n_rst.value = 1

    async def word(self, w, valid=1):
        """Present one word for one rising edge; return (window_valid, window)."""
        for p, v in zip(self.inp, w):
            p.value = int(v)
        self.dut.valid_in.value = valid
        await RisingEdge(self.dut.clk)
        await Timer(1, "ns")                   # inputs then change 1 ns after the edge, like flip-flops
        return int(self.dut.window_valid.value), [p.value.to_signed() for p in self.win]


@verify(SUITE)
async def directed_order_and_fill(dut):
    """window[0] is the oldest sample, window[11] the newest."""
    b = Bench(dut)
    await b.start()
    seen = [await b.word(range(4 * n, 4 * n + 4)) for n in range(6)]
    assert [v for v, _ in seen] == [0, 0, 1, 1, 1, 1]
    for n in range(2, 6):
        assert seen[n][1] == list(range(4 * (n - 2), 4 * (n + 1))), f"window after word {n}: {seen[n][1]}"
    hit("buffer.control", "first_valid")
    # negative and extreme codes survive the port and the shift
    lo, hi = contract.YC
    for w in ([lo, -1, 0, hi], [hi, lo, 1, -2], [-8192, 8191, lo, hi]):
        valid, window = await b.word(w)
    assert valid and window == [lo, -1, 0, hi, hi, lo, 1, -2, -8192, 8191, lo, hi]


@verify(SUITE)
async def directed_gap_flushes_history(dut):
    """After any gap, three new words are needed: no window may span the gap."""
    b = Bench(dut)
    await b.start()
    for gap in (1, 2, 5):
        flags = [(await b.word([n] * 4))[0] for n in range(4)]
        assert flags == [0, 0, 1, 1]
        for _ in range(gap):
            assert (await b.word([-999] * 4, valid=0))[0] == 0
        hit("buffer.control", "gap_1" if gap == 1 else "gap_long")
    for m in (1, 2):
        assert [(await b.word([m] * 4))[0] for _ in range(m)] == [0] * m
        assert (await b.word([0] * 4, valid=0))[0] == 0
        hit("buffer.control", "short_burst")


@verify(SUITE)
async def directed_reset(dut):
    """Reset is asynchronous, dominates valid_in, and clears the fill count."""
    b = Bench(dut)
    await b.start()
    for n in range(3):
        valid, _ = await b.word([n] * 4)
    assert valid
    dut.n_rst.value = 0
    await Timer(1, "ns")                       # no clock edge in between
    assert int(dut.window_valid.value) == 0, "reset did not act asynchronously"
    hit("buffer.control", "reset_while_valid")
    for _ in range(4):                         # valid_in held high through reset
        assert (await b.word([7] * 4))[0] == 0
    dut.n_rst.value = 1
    assert [(await b.word([n] * 4))[0] for n in range(4)] == [0, 0, 1, 1]
    await b.word([0] * 4, valid=0)
    dut.n_rst.value = 0
    await b.word([0] * 4, valid=0)
    hit("buffer.control", "reset_idle")
    dut.n_rst.value = 1
    assert [(await b.word([n] * 4))[0] for n in range(3)] == [0, 0, 1]


@verify(SUITE)
async def directed_latency(dut):
    """The third word's own rising edge raises window_valid."""
    b = Bench(dut)
    await b.start()
    for n in range(2):
        await b.word([n] * 4)
    for p in b.inp:
        p.value = 2
    dut.valid_in.value = 1
    await Timer(1, "ns")
    assert int(dut.window_valid.value) == 0    # inputs alone do nothing
    await RisingEdge(dut.clk)
    await Timer(1, "ns")
    assert int(dut.window_valid.value) == 1


@verify(SUITE)
async def random_against_queue(dut):
    """Random valid and reset; the reference is a Python deque."""
    r = rng("buffer.random")
    b = Bench(dut)
    await b.start()
    words = values(r, (-8192, 8191), (LENGTH, 4)).tolist()     # storage is value-agnostic
    history = deque(maxlen=3)
    seen = 0
    for w, valid, reset in zip(words, (r.random(LENGTH) < 0.85).tolist(), (r.random(LENGTH) < 0.02).tolist()):
        dut.n_rst.value = int(not reset)
        flag, window = await b.word(w, int(valid))
        if reset or not valid:
            history.clear()
        else:
            history.append(w)
        assert flag == (len(history) == 3)
        if flag:
            assert window == [v for old in history for v in old]
            seen += 1
    assert seen > LENGTH // 4
