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



# ---------------------------------------------------------------------------
# Parameterised, batched model used by the characterization framework.
#
# The functions above keep the original deterministic mismatch and the single
# seeded generator, so the original results stay bit-exact. Everything below
# takes mismatch and noise explicitly and broadcasts over leading axes:
# channel arrays are (..., NUM_CHANNELS), sample arrays are (..., num_samples).
# ---------------------------------------------------------------------------

def coherent_bin(freq, num_samples, odd=True):
    """FFT bin nearest to freq, optionally forced odd and inside (0, Fs/2)."""
    cycles = freq * num_samples / FS
    if odd:
        k = 2 * int(np.floor(cycles / 2)) + 1
        return int(np.clip(k, 1, num_samples // 2 - 1))
    return int(np.clip(round(cycles), 1, num_samples // 2 - 1))


def expand_channels(values, num_samples):
    """(..., NUM_CHANNELS) -> (..., num_samples), channel = n mod NUM_CHANNELS."""
    return np.asarray(values)[..., np.arange(num_samples) % NUM_CHANNELS]


def convert(x, gain_err, offset_lsb, noise):
    """Apply channel gain/offset and noise, then a clipping 10-bit quantiser."""
    n = x.shape[-1]
    y = (1 + expand_channels(gain_err, n)) * x + expand_channels(offset_lsb, n) + noise
    return np.clip(np.round(y), ADC_MIN, ADC_MAX).astype(np.int16)


def sine_input(bins, amplitude, num_samples, skew_s, fft_length=None, jitter_s=None):
    """Sine sampled at the skewed instants.

    bins may have any shape B; skew_s is (..., NUM_CHANNELS). The result is
    (..., *B, num_samples). Phase is reduced modulo the record in integers.
    fft_length defines the bin spacing (default num_samples).
    """
    fft_length = fft_length or num_samples
    bins = np.asarray(bins, dtype=np.int64)
    n = np.arange(num_samples)
    phase = 2 * np.pi * ((bins[..., None] * n) % fft_length) / fft_length
    omega = 2 * np.pi * bins * FS / fft_length
    skew = np.asarray(skew_s)
    skew = skew.reshape(skew.shape[:-1] + (1,) * bins.ndim + (NUM_CHANNELS,))
    dt = expand_channels(skew, num_samples)
    if jitter_s is not None:
        dt = dt + jitter_s
    return amplitude * np.sin(phase + omega[..., None] * dt)
