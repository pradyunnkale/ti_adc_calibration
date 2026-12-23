from pathlib import Path

import numpy as np
import matplotlib.pyplot as plt

from adc import ADC_BITS, FS


RESULTS = Path(__file__).resolve().parent.parent / "results"
RESULTS.mkdir(exist_ok=True)


def compute_fft(samples):
    n = len(samples)

    spectrum = np.fft.rfft(samples)
    freqs = np.fft.rfftfreq(n, d=1 / FS)

    magnitude = np.abs(spectrum) / n
    magnitude[1:(n + 1) // 2] *= 2

    full_scale = 2 ** (ADC_BITS - 1)

    magnitude_dbfs = 20 * np.log10(
        np.maximum(magnitude, 1e-12) / full_scale
    )

    return freqs, magnitude_dbfs


def compute_sfdr(samples, freq, verbose=False):
    freqs, magnitude_dbfs = compute_fft(samples)

    cycles = freq * len(samples) / FS
    fund_bin = round(cycles)

    if not 0 < freq < FS / 2:
        raise ValueError("Invalid input frequency")

    if not np.isclose(cycles, fund_bin, rtol=0, atol=1e-8):
        raise ValueError("Input frequency is not coherent")

    fund_dbfs = magnitude_dbfs[fund_bin]

    # Exclude DC and fundamental
    spur_spectrum = magnitude_dbfs.copy()
    spur_spectrum[0] = -np.inf
    spur_spectrum[fund_bin] = -np.inf

    spur_bin = np.argmax(spur_spectrum)
    spur_freq = freqs[spur_bin]

    sfdr = fund_dbfs - spur_spectrum[spur_bin]

    if verbose:
        print(f"Fundamental: {fund_dbfs:.2f} dBFS")
        print(f"Largest spur: {spur_spectrum[spur_bin]:.2f} dBFS")
        print(f"Spur frequency: {spur_freq / 1e6:.2f} MHz")
        print(f"SFDR: {sfdr:.2f} dBc")

    return sfdr


def plot_spectrum(samples, title, filename):
    freqs, magnitude_dbfs = compute_fft(samples)

    plt.figure(figsize=(12, 5))

    plt.plot(freqs / 1e6, magnitude_dbfs, linewidth=0.8)

    plt.xlabel("Frequency (MHz)")
    plt.ylabel("Magnitude (dBFS)")
    plt.title(title)
    plt.xlim(-2, FS / 2e6 + 2)
    plt.ylim(-120, 5)
    plt.grid(True, alpha=0.3)
    plt.tight_layout()

    plt.savefig(RESULTS / filename, dpi=300)
    plt.close()
