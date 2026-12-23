import json
import os
from math import factorial
from pathlib import Path

import numpy as np

from scipy.optimize import linprog

def design_ls_fir(fs, bandwidth, num_points=4096):
    omega_c = 2 * np.pi * bandwidth / fs
    omega = np.linspace(0, omega_c, num_points)

    column1 = 2 * np.sin(omega)
    column2 = 2 * np.sin(2 * omega)

    A = np.column_stack((column1, column2))
    y = omega

    coefficients = np.linalg.lstsq(A, y, rcond=None)[0]

    return coefficients

def design_constrained_ls_fir(fs, bandwidth, num_points=4096):
    omega_c = 2 * np.pi * bandwidth / fs
    omega = np.linspace(0, omega_c, num_points)

    A = 2 * np.sin(2 * omega) - 4 * np.sin(omega)
    y = omega - np.sin(omega)

    b = np.sum(A * y) / np.sum(A ** 2)
    a = 0.5 - 2 * b

    return a, b 

def design_minimax_fir(fs, bandwidth, taps=5, num_points=4096):

    if taps < 3 or taps % 2 == 0:
        raise ValueError("use an odd tap count of at least 3")

    m = taps // 2

    w = np.linspace(0, 2 * np.pi * bandwidth / fs, num_points)
    k = np.arange(1, m + 1)

    A = 2 * np.sin(w[:, None] * k)

    minus_one = -np.ones_like(w)

    result = linprog(
        c=[0] * m + [1],

        A_ub = np.vstack([
            np.column_stack((A, minus_one)),
            np.column_stack((-A, minus_one)),
        ]),

        b_ub = np.r_[w, -w],

        bounds=[(None, None)] * m + [(0, None)],

        method="highs",
    )

    if not result.success:
        raise RuntimeError(result.message)

    return result.x[:-1]


# ---------------------------------------------------------------------------
# General antisymmetric differentiator designs, any odd tap count >= 3.
#
#   D[n] = Fs sum_k c_k (x[n+k] - x[n-k]),  H(w) = 2 sum_k c_k sin(k w) ~ w
#
# Every function returns c_1..c_M with M = (taps - 1) / 2.
# ---------------------------------------------------------------------------

METHODS = ("taylor", "ls", "cls", "minimax", "cminimax")
METHOD_LABELS = {
    "taylor": "Taylor", "ls": "Least squares", "cls": "Constrained LS",
    "minimax": "Minimax", "cminimax": "Constrained minimax",
}


def _reach(taps):
    if taps < 3 or taps % 2 == 0:
        raise ValueError("use an odd tap count of at least 3")
    return taps // 2


def fir_response(coeffs, w):
    """Normalised slope response H(w) = 2 sum c_k sin(k w)."""
    k = np.arange(1, len(coeffs) + 1)
    return 2 * np.sin(np.multiply.outer(w, k)) @ np.asarray(coeffs, dtype=float)


def dc_slope(coeffs):
    """H'(0) = 2 sum k c_k; equals 1 for an exact low-frequency derivative."""
    return 2 * float(np.dot(np.arange(1, len(coeffs) + 1), coeffs))


def design_taylor(taps):
    """Maximally flat at DC: c_k = (-1)^(k+1) (M!)^2 / (k (M-k)! (M+k)!)."""
    m = _reach(taps)
    return np.array([(-1) ** (k + 1) * factorial(m) ** 2
                     / (k * factorial(m - k) * factorial(m + k))
                     for k in range(1, m + 1)])


def design_general_ls(fs, bandwidth, taps, num_points=4096, constrained=False):
    """min ||H(w) - w||_2 on [0, wc], optionally subject to 2 sum k c_k = 1."""
    m = _reach(taps)
    w = np.linspace(0, 2 * np.pi * bandwidth / fs, num_points)
    k = np.arange(1, m + 1)
    A = 2 * np.sin(np.outer(w, k))
    if not constrained:
        return np.linalg.lstsq(A, w, rcond=None)[0]
    # c = c0 + Z u, with Z spanning the null space of the constraint row.
    row = 2.0 * k
    c0 = row / (row @ row)
    if m == 1:
        return c0
    Z = np.linalg.svd(row[None, :])[2][1:].T
    u = np.linalg.lstsq(A @ Z, w - A @ c0, rcond=None)[0]
    return c0 + Z @ u


def design_constrained_minimax(fs, bandwidth, taps, num_points=4096):
    """min E  s.t.  -E <= H(w) - w <= E  and  2 sum k c_k = 1 (linear program)."""
    m = _reach(taps)
    w = np.linspace(0, 2 * np.pi * bandwidth / fs, num_points)
    k = np.arange(1, m + 1)
    A = 2 * np.sin(np.outer(w, k))
    ones = np.ones((num_points, 1))
    result = linprog(
        c=np.r_[np.zeros(m), 1.0],
        A_ub=np.block([[A, -ones], [-A, -ones]]), b_ub=np.r_[w, -w],
        A_eq=np.r_[2.0 * k, 0.0][None, :], b_eq=[1.0],
        bounds=[(None, None)] * m + [(0, None)], method="highs",
    )
    if not result.success:
        raise RuntimeError(result.message)
    return result.x[:-1]


def design_fir(method, taps, fs, bandwidth, num_points=4096):
    if method == "taylor":
        return design_taylor(taps)
    if method in ("ls", "cls"):
        return design_general_ls(fs, bandwidth, taps, num_points, method == "cls")
    if method == "minimax":
        return np.asarray(design_minimax_fir(fs, bandwidth, taps, num_points))
    if method == "cminimax":
        return design_constrained_minimax(fs, bandwidth, taps, num_points)
    raise ValueError(f"unknown method {method!r}")


def characterise_fir(coeffs, fs, bandwidth, num_points=50021, input_peak=512):
    """Errors on a dense mid-point grid that is independent of the design grid."""
    wc = 2 * np.pi * bandwidth / fs
    w = np.r_[(np.arange(num_points) + 0.5) * wc / num_points, wc]
    err = fir_response(coeffs, w) - w
    slope = dc_slope(coeffs)
    rel = np.r_[slope - 1, err / w]         # DC value is the analytic limit
    worst = int(np.argmax(np.abs(err)))
    l1 = float(np.abs(coeffs).sum())
    return {
        "max_abs_error": abs(err[worst]),
        "freq_max_error_mhz": w[worst] * fs / (2 * np.pi) / 1e6,
        "rms_error": float(np.sqrt(np.mean(err ** 2))),
        "max_rel_error": float(np.abs(rel).max()),
        "dc_slope": slope,
        "l1_norm": l1,
        # |D| / Fs <= 2 L1 max|x|, attained by a sign-matched input
        "worst_case_slope_lsb": 2 * l1 * input_peak,
    }


def load_or_design(taps_list, fs, bandwidth, num_points, cache_path):
    """Design every (method, taps) once and cache to JSON."""
    key = {"fs": fs, "bandwidth": bandwidth, "num_points": num_points}
    cache_path = Path(cache_path)
    stored = {}
    if cache_path.exists():
        data = json.loads(cache_path.read_text())
        if data["key"] == key:
            stored = data["coefficients"]
    bank, designed = {}, False
    for method in METHODS:
        for taps in taps_list:
            name = f"{method}-{taps}"
            if name not in stored:
                designed = True
                stored[name] = [float(v) for v in
                                design_fir(method, taps, fs, bandwidth, num_points)]
            bank[name] = np.array(stored[name])
    if designed:
        # Atomic: experiments running in parallel never see a partial file.
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = cache_path.with_name(f"{cache_path.name}.{os.getpid()}.tmp")
        temporary.write_text(json.dumps({"key": key, "coefficients": stored}, indent=1))
        os.replace(temporary, cache_path)
    return bank
