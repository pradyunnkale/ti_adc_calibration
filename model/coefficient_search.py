"""Hardware-aware FIR coefficients: CSD recoding and integer minimax (MILP)."""
import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp

from fir_design import fir_response


def csd_digits(value):
    """Canonical signed digits of an integer: [(shift, +1/-1), ...].

    No two adjacent digits are nonzero, which gives the minimum digit count.
    """
    value, digits, shift = int(value), [], 0
    while value:
        if value & 1:
            d = 2 - (value & 3)            # +1 if ...01, -1 if ...11
            digits.append((shift, d))
            value -= d
        value >>= 1
        shift += 1
    return digits


def nonzero_digits(ints):
    return sum(len(csd_digits(v)) for v in ints)


def csd_string(value, frac):
    terms = [f"{'+' if s > 0 else '-'}2^{sh - frac}" for sh, s in reversed(csd_digits(value))]
    return " ".join(terms) if terms else "0"


def integer_minimax(taps, frac, wc, max_digits=None, digits_per_coeff=None,
                    max_l1=None, unity_slope=False, grid=240, time_limit=60.0):
    """min max_w |H(w) - w| over c_k = integer / 2^frac.

    Digit limits are modelled exactly with binary variables p, n per digit:
    c_k = sum_b (p_kb - n_kb) 2^(b - frac), p_kb + n_kb + p_k,b+1 + n_k,b+1 <= 1
    (the CSD non-adjacency rule).
    Returns integers, grid error and whether optimality was proven.
    """
    m = taps // 2
    w = np.linspace(0, wc, grid + 1)[1:]
    basis = 2 * np.sin(np.outer(w, np.arange(1, m + 1)))
    b = frac + 1                             # digits 2^-frac .. 2^0, so |c| < 2
    weights = 2.0 ** (np.arange(b) - frac)
    nb = m * b
    # variables: p (nb), n (nb), t (m, for |c_k| when L1 limited), E
    size = 2 * nb + m + 1
    expand = np.zeros((m, size))
    for k in range(m):
        expand[k, k * b:(k + 1) * b] = weights
        expand[k, nb + k * b:nb + (k + 1) * b] = -weights
    A = basis @ expand
    err = np.zeros(size)
    err[-1] = 1
    cons = [LinearConstraint(A - err, -np.inf, w), LinearConstraint(A + err, w, np.inf)]
    rows = []
    for k in range(m):
        for j in range(b - 1):
            r = np.zeros(size)
            for q in (j, j + 1):
                r[k * b + q] = r[nb + k * b + q] = 1
            rows.append(r)
    cons.append(LinearConstraint(np.array(rows), 0, 1))
    if max_digits is not None:
        r = np.zeros(size)
        r[:2 * nb] = 1
        cons.append(LinearConstraint(r, 0, max_digits))
    if digits_per_coeff is not None:
        r = np.zeros((m, size))
        for k in range(m):
            r[k, k * b:(k + 1) * b] = r[k, nb + k * b:nb + (k + 1) * b] = 1
        cons.append(LinearConstraint(r, 0, digits_per_coeff))
    if max_l1 is not None:
        t = np.zeros((m, size))
        t[:, 2 * nb:2 * nb + m] = np.eye(m)
        cons += [LinearConstraint(t - expand, 0, np.inf), LinearConstraint(t + expand, 0, np.inf),
                 LinearConstraint(t.sum(0), 0, max_l1)]
    if unity_slope:
        cons.append(LinearConstraint(2 * np.arange(1, m + 1) @ expand, 1, 1))
    upper = np.r_[np.ones(2 * nb), np.full(m, 4.0), np.inf]
    res = milp(err, constraints=cons, bounds=Bounds(np.zeros(size), upper),
               integrality=np.r_[np.ones(2 * nb), np.zeros(m + 1)],
               options={"time_limit": time_limit})
    if res.x is None:
        return None
    ints = np.rint(expand @ res.x * 2 ** frac).astype(int)
    return {"ints": [int(v) for v in ints], "frac": frac, "error": float(res.fun),
            "proven_optimal": res.status == 0}


def max_error(coeffs, wc, points=20011):
    w = np.r_[(np.arange(points) + 0.5) * wc / points, wc]
    return float(np.abs(fir_response(coeffs, w) - w).max())
