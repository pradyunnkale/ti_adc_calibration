import numpy as np

FS = 400e6
NUM_CHANNELS = 4
ADC_BITS = 10

ADC_MIN = -(2 ** (ADC_BITS - 1))
ADC_MAX = (2 ** (ADC_BITS - 1)) - 1

gain_error = np.array([0.01, -0.02, 0.005, -0.01])
offset = np.array([3, -2, 5, -4])
skew = np.array([10, -5, 15, -20]) * 1e-12

rng = np.random.default_rng(42)


def sample_adc(x):
    channel = np.arange(len(x)) % NUM_CHANNELS
    noise = rng.normal(0, 0.5, len(x))

    y = (1 + gain_error[channel]) * x + offset[channel] + noise

    return np.clip(np.round(y), ADC_MIN, ADC_MAX).astype(np.int16)


def sample_sine(freq, amplitude, num_samples):
    n = np.arange(num_samples)
    channel = n % NUM_CHANNELS

    t_actual = n / FS + skew[channel]
    x = amplitude * np.sin(2 * np.pi * freq * t_actual)

    return sample_adc(x)


def sample_dc(amplitude, num_samples):
    return sample_adc(np.full(num_samples, amplitude))
