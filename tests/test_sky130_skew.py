"""Needs ngspice and the SKY130 PDK; skipped elsewhere."""
import shutil

import numpy as np
import pytest

import sky130_skew as sky

try:
    PDK = sky.find_pdk()
except SystemExit:
    PDK = None
pytestmark = pytest.mark.skipif(PDK is None or not shutil.which("ngspice"), reason="ngspice or SKY130 PDK missing")
RUN = dict(cells=["clkbuf_16"], corner="tt", vdd=1.8, temp=27, copies=4)


def test_mismatch_draws_are_seeded_and_vanish_when_disabled():
    nominal = sky.simulate(PDK, seed=1, mismatch=False, **RUN)[0]
    assert np.ptp(nominal) < 1e-15
    first, again, other = (sky.simulate(PDK, seed=s, **RUN)[0] for s in (1, 1, 2))
    assert np.array_equal(first, again)
    assert not np.isin(first, other).all() and np.ptp(first) > 1e-13
    assert abs(first.mean() - nominal.mean()) < 5e-12
