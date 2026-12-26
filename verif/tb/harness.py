"""Test decorator and helper for the pipelined arithmetic modules."""
import functools

import cocotb
from cocotb.triggers import Timer

from . import coverage


def verify(suite, **options):
    """cocotb.test that saves functional coverage after a passing test."""
    def wrap(func):
        @functools.wraps(func)
        async def body(dut):
            await func(dut)
            coverage.write(suite)
        return cocotb.test(**options)(body)
    return wrap


async def compare(dut, inputs, outputs, vectors, delay, limit=8):
    """Apply (input tuple, expected tuple) pairs, one per clock, and require exact equality.

    inputs and outputs are lists of signal handles; delay is the number of registers
    between them. Inputs change just after the rising edge and outputs are read at
    the falling edge, so vector n is due exactly `delay` clocks after it was applied.
    """
    vectors = list(vectors)
    assert vectors, "no vectors were applied"
    errors = 0
    for n in range(len(vectors) + delay):
        dut.clk.value = 1
        await Timer(1, "ns")
        for pin, v in zip(inputs, vectors[n % len(vectors)][0]):   # other data follows the last vector
            pin.value = v
        await Timer(4, "ns")
        dut.clk.value = 0
        if n >= delay:
            given, want = vectors[n - delay]
            got = tuple(p.value.to_signed() for p in outputs)
            if got != want:
                errors += 1
                if errors <= limit:
                    dut._log.error(f"inputs {given}: got {got}, expected {want}")
        await Timer(5, "ns")
    assert errors == 0, f"{errors} of {len(vectors)} vectors wrong"


def tuples(*arrays):
    """Columns of integer arrays -> list of tuples of Python ints."""
    return list(zip(*(a.tolist() for a in arrays)))
