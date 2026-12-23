"""Closed-form spur prediction, independent of the time-domain simulator.

For a sine of normalised frequency w = 2 pi f / Fs, channel i of the gain-
corrected ADC has the complex response R_i = g_i exp(j w r_i), with g_i the
residual gain and r_i = tau_i Fs the skew in samples. After FIR correction

    S_i = R_i - K_i sum_k c_k (R_{i+k} e^{jwk} - R_{i-k} e^{-jwk}),  K_i = tau_est_i Fs

The output is a 4-periodic modulation of the tone, so its lines sit at
w + 2 pi m / 4 with amplitudes B_m = (1/4) sum_i S_i exp(-j 2 pi i m / 4).
No small-angle approximation is made. Noise and quantisation are excluded.
"""
import numpy as np

from adc import FS, NUM_CHANNELS


def channel_response(w, gain, skew_s, skew_est_s, coeffs=None):
    """S_i with shape (..., len(w), NUM_CHANNELS).

    coeffs None means no timing correction; "ideal" uses the exact derivative of
    the ideal input (only the second-order Taylor remainder is left).
    """
    w = np.atleast_1d(w)[:, None]
    gain, r, k_est = (np.asarray(v)[..., None, :] for v in (gain, skew_s, skew_est_s))
    response = gain * np.exp(1j * w * r * FS)
    if coeffs is None:
        return response
    if isinstance(coeffs, str):
        return response - k_est * FS * 1j * w
    slope = 0
    for k, c in enumerate(coeffs, start=1):
        slope = slope + c * (np.roll(response, -k, -1) * np.exp(1j * w * k)
                             - np.roll(response, k, -1) * np.exp(-1j * w * k))
    return response - k_est * FS * slope


def image_sfdr(w, gain, skew_s, skew_est_s, coeffs=None):
    """Carrier over the largest gain/timing image, dBc, shape (..., len(w))."""
    lines = np.fft.fft(channel_response(w, gain, skew_s, skew_est_s, coeffs), axis=-1)
    power = np.abs(lines) ** 2
    return 10 * np.log10(power[..., 0] / np.maximum(power[..., 1:].max(-1), 1e-30))


def max_allowed_abs_error(skew_s, sfdr_dbc):
    """First-order limit on |H(w) - w| for a given skew vector and SFDR.

    A slope error E leaves the image amplitude |T_m| Fs E relative to the
    carrier, T_m being the 4-point DFT (1/4 normalisation) of the skews.
    The spur therefore follows the ABSOLUTE slope error, which is precisely
    what the minimax design minimises.
    """
    t = np.abs(np.fft.fft(skew_s, axis=-1))[..., 1:].max(-1) / NUM_CHANNELS
    return 10 ** (-sfdr_dbc / 20) / (t * FS)
