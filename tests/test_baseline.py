"""The original model must keep producing the original numbers, bit for bit."""
import hashlib
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent

# A fresh interpreter: the original model draws from one module-level generator.
SCRIPT = """
import sys
sys.path.insert(0, {model!r})
import numpy as np
from adc import sample_dc, sample_sine
from calibration import *
from metrics import compute_sfdr
f, n = 31.25e6, 4096
y = sample_sine(f, 400, n)
pos, neg = sample_dc(400, n), sample_dc(-400, n)
g, o = estimate_gain_offset(pos, neg, 400)
c = correct_gain_offset(y, g, o)
t = correct_gain_offset(sample_sine(156.25e6, 400, n), g, o)
s = estimate_skew(t, 156.25e6, 400)
print(*(repr(float(compute_sfdr(v, f))) for v in (y, c, correct_skew(c, s))))
print(*map(repr, map(float, [*g, *o, *s])))
"""


def run(model):
    r = subprocess.run([sys.executable, "-c", SCRIPT.format(model=str(model))],
                       capture_output=True, text=True, check=True, env={"MPLBACKEND": "Agg"})
    return [[float(v) for v in line.split()] for line in r.stdout.splitlines()]


def test_reference_sfdr_values():
    sfdr, _ = run(ROOT / "model")
    assert sfdr == pytest.approx([38.77, 52.19, 78.39], abs=0.005)


def test_refactored_model_equals_snapshot_exactly():
    assert run(ROOT / "model") == run(ROOT / "baseline" / "model")


def test_baseline_snapshot_is_unmodified():
    for line in (ROOT / "baseline" / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split(maxsplit=1)
        assert hashlib.sha256((ROOT / "baseline" / name).read_bytes()).hexdigest() == digest, name


def test_batched_functions_match_original_functions():
    import calibration as cal
    rng = np.random.default_rng(3)
    y = rng.integers(-400, 400, 4096)
    g, o, s = np.array([1.01, .98, 1.005, .99]), np.array([3., -2, 5, -4]), np.array([10, -5, 15, -20]) * 1e-12
    old = cal.correct_gain_offset(y, g, o)
    np.testing.assert_allclose(cal.correct_gain_offset_batch(y, g, o), old, rtol=1e-14)
    np.testing.assert_allclose(cal.correct_skew_fir(old, s, [8 / 12, -1 / 12]), cal.correct_skew(old, s), atol=1e-10)
    np.testing.assert_allclose(cal.estimate_skew_batch(old, 156.25e6, 400.), cal.estimate_skew(old, 156.25e6, 400), rtol=1e-10)
