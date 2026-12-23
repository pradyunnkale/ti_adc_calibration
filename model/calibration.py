import numpy as np

from adc import NUM_CHANNELS, FS

def estimate_gain_offset(y_pos, y_neg, amplitude):
    y_pos_avg = np.mean(y_pos.reshape(-1, NUM_CHANNELS), axis=0)
    y_neg_avg = np.mean(y_neg.reshape(-1, NUM_CHANNELS), axis=0)

    gain_est = (y_pos_avg - y_neg_avg) / (2 * amplitude)
    offset_est = (y_pos_avg + y_neg_avg) / 2

    return gain_est, offset_est

def correct_gain_offset(samples, gain_est, offset_est):
    samples = samples.reshape(-1, NUM_CHANNELS)

    corrected = (samples - offset_est) / gain_est

    return corrected.flatten()

def estimate_skew(samples, freq, amplitude):
    n = np.arange(len(samples))
    t = n / FS

    x_ref = amplitude * np.sin(2 * np.pi * freq * t)

    dx_ref = 2 * np.pi * freq * amplitude * np.cos(2 * np.pi * freq * t)

    error = samples - x_ref

    error = error.reshape(-1, NUM_CHANNELS)
    dx_ref = dx_ref.reshape(-1, NUM_CHANNELS)

    numerator = np.sum(error * dx_ref, axis=0)
    denominator = np.sum((dx_ref) ** 2, axis=0)

    skew_est = numerator / denominator

    return skew_est

def correct_skew(samples, skew_est, a=8/12, b=-1/12):

    TS = 1/FS

    n = np.arange(len(samples))
    channel = n % NUM_CHANNELS

    diff1 = np.roll(samples, -1) - np.roll(samples, 1)  
    diff2 = np.roll(samples, -2) - np.roll(samples, 2)

    derivative = (a * diff1 + b * diff2) / TS
    corrected = samples - skew_est[channel] * derivative

    return corrected


# ---------------------------------------------------------------------------
# Batched generalisations. Same estimators and correction equations as above;
# channel arrays are (..., NUM_CHANNELS), sample arrays are (..., num_samples).
# ---------------------------------------------------------------------------

def _by_channel(samples):
    samples = np.asarray(samples)
    return samples.reshape(samples.shape[:-1] + (-1, NUM_CHANNELS))


def estimate_gain_offset_batch(y_pos, y_neg, amplitude):
    pos = _by_channel(y_pos).mean(axis=-2)
    neg = _by_channel(y_neg).mean(axis=-2)
    return (pos - neg) / (2 * amplitude), (pos + neg) / 2


def correct_gain_offset_batch(samples, gain_est, offset_est):
    """Channel arrays must broadcast against samples' leading axes."""
    y = (_by_channel(samples) - offset_est[..., None, :]) / gain_est[..., None, :]
    return y.reshape(np.shape(samples))


def estimate_skew_batch(samples, freq, amplitude, remove_common=False):
    n = np.arange(np.shape(samples)[-1])
    phase = 2 * np.pi * freq * n / FS
    error = _by_channel(samples - amplitude * np.sin(phase))
    dx = _by_channel(2 * np.pi * freq * amplitude * np.cos(phase))
    skew = np.sum(error * dx, axis=-2) / np.sum(dx ** 2, axis=-2)
    if remove_common:
        skew = skew - skew.mean(axis=-1, keepdims=True)
    return skew


def sample_differences(samples, reach):
    """Stack of x[n+k] - x[n-k], k = 1..reach, on a new leading axis.

    np.roll wraps the record. That is exact only for coherent periodic test
    tones; streaming hardware instead has a start-up transient of `reach`
    samples at each end.
    """
    return np.stack([np.roll(samples, -k, axis=-1) - np.roll(samples, k, axis=-1)
                     for k in range(1, reach + 1)])


def correct_skew_fir(samples, skew_est, coeffs):
    """y - tau * Fs * sum_k c_k (y[n+k] - y[n-k]) for any odd tap count."""
    coeffs = np.asarray(coeffs, dtype=float)
    n = np.shape(samples)[-1]
    slope = np.tensordot(coeffs, sample_differences(samples, len(coeffs)), axes=1)
    tau = np.asarray(skew_est)[..., np.arange(n) % NUM_CHANNELS]
    return samples - tau * FS * slope


def skew_estimator_std(noise_lsb, gain, freq, amplitude, samples_per_channel):
    """Predicted std of the LS skew estimate.

    var(tau) = var(noise) / sum(dx^2), with sum(dx^2) = N (2 pi f A)^2 / 2 and
    var(noise) = (sigma^2 + 1/12) / G^2 (quantisation treated as white).
    """
    variance = (noise_lsb ** 2 + 1 / 12) / np.asarray(gain) ** 2
    return np.sqrt(2 * variance / samples_per_channel) / (2 * np.pi * freq * amplitude)
