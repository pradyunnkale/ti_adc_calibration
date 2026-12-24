"""Test decorator and helper for combinational modules."""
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


async def compare(dut, inputs, outputs, vectors, limit=8):
    """Apply (input tuple, expected tuple) pairs and require exact equality.

    inputs and outputs are lists of signal handles.
    """
    errors = count = 0
    for given, want in vectors:
        for pin, v in zip(inputs, given):
            pin.value = v
        await Timer(1, "ns")
        got = tuple(p.value.to_signed() for p in outputs)
        count += 1
        if got != want:
            errors += 1
            if errors <= limit:
                dut._log.error(f"inputs {given}: got {got}, expected {want}")
    assert count > 0, "no vectors were applied"
    assert errors == 0, f"{errors} of {count} vectors wrong"


def tuples(*arrays):
    """Columns of integer arrays -> list of tuples of Python ints."""
    return list(zip(*(a.tolist() for a in arrays)))
