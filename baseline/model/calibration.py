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