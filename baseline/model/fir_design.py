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