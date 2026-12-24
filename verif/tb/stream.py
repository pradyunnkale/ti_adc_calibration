"""Clocked driver, monitor and trace runner for correction_top."""
import cocotb
import numpy as np
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge

from . import contract
from .coverage import sample_top
from .scoreboard import Scoreboard, predict
from .stimulus import Trace, hold_registers

PERIOD_NS = 10                     # 100 MHz


class Ports:
    """Writes only pins that change; reads valid_out and the four lanes."""

    def __init__(self, dut):
        self.dut = dut
        self.inputs = [dut.n_rst, dut.valid_in] + [
            port[i] for port in (dut.adc_in, dut.gain_delta, dut.offset_coeff, dut.skew_coeff) for i in range(4)]
        self.out = [dut.corrected_out[i] for i in range(4)]
        self.last = [None] * len(self.inputs)

    def drive(self, row):
        for i, (new, old) in enumerate(zip(row, self.last)):
            if new != old:
                self.inputs[i].value = new
        self.last = row

    def sample(self):
        if self.dut.valid_out.value != 1:
            return False, None
        return True, tuple(o.value.to_signed() for o in self.out)


def rows(trace):
    return np.column_stack([~trace.reset, trace.valid, trace.adc, trace.gain_delta, trace.offset,
                            trace.skew]).astype(int).tolist()


async def start(dut):
    """Clock plus an asynchronous reset. Returns just after a rising edge."""
    ports = Ports(dut)
    ports.drive([0] * len(ports.inputs))
    cocotb.start_soon(Clock(dut.clk, PERIOD_NS, unit="ns").start())
    for _ in range(2):
        await RisingEdge(dut.clk)
    return ports


async def play(dut, ports, trace, expected):
    """Drive one row per clock and score every cycle, valid or not.

    Inputs change right after the rising edge and are then stable, so the values
    at the falling edge are those a downstream register takes at the next edge.
    """
    board = Scoreboard(expected, dut._log)
    rise, fall = RisingEdge(dut.clk), FallingEdge(dut.clk)
    for cycle, row in enumerate(rows(trace)):
        ports.drive(row)
        await fall
        board.observe(cycle, *ports.sample())
        await rise
    return board


async def check(dut, ports, trace, engine="golden", expected=None):
    """Play a trace on a flushed datapath, require a perfect match, sample coverage."""
    idle = lambda n: Trace.constant_registers(np.zeros((n, 4)), valid=[False] * n)
    trace = Trace.join([idle(1), trace, hold_registers(idle(2 + contract.EXTRA_PIPELINE), trace)])
    if expected is None:
        expected = predict(trace, engine)
    board = await play(dut, ports, trace, expected)
    board.finish()
    sample_top(trace, predict(trace, "reference"))
    return board
