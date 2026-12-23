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


# ---------------------------------------------------------------------------
# Power-based, batched metrics used by the characterization framework.
#
# compute_sfdr above compares bin AMPLITUDES and is kept for regression. The
# functions below compare POWERS. The two agree except for a spur at Nyquist:
# a Nyquist line of amplitude A carries A^2, a sine carries A^2/2, so the power
# definition is up to 3.01 dB stricter there.
# ---------------------------------------------------------------------------

def power_spectrum(samples):
    """One-sided power per bin; sum(power) equals mean(samples**2) (Parseval)."""
    n = np.shape(samples)[-1]
    return spectrum_power(np.fft.rfft(samples), n)


def spectrum_power(spectrum, n):
    power = (spectrum.real ** 2 + spectrum.imag ** 2) / n ** 2
    last = -1 if n % 2 == 0 else None     # even n: Nyquist bin is not doubled
    power[..., 1:last] *= 2
    return power


def fold_bin(k, n):
    k = np.mod(k, n)
    return np.minimum(k, n - k)


def interleaving_spur_bins(fund_bin, n):
    """Offset spurs at Fs/4, Fs/2; gain/skew images at Fs/4 -+ f and Fs/2 - f."""
    f = np.asarray(fund_bin)
    quarter = n // 4
    return {
        "offset_fs4": np.full_like(f, quarter),
        "offset_fs2": np.full_like(f, n // 2),
        "image_fs4_minus": fold_bin(f - quarter, n),
        "image_fs4_plus": fold_bin(f + quarter, n),
        "image_fs2_minus": fold_bin(f + 2 * quarter, n),
    }


def analyse_power(power, fund_bin, n):
    """Metrics for power (..., n//2+1); fund_bin broadcasts to the leading axes.

    DC is excluded from distortion and noise. SNDR is total linear power.
    enob: (SNDR - 1.76) / 6.02 at the applied amplitude.
    enob_fs: the same with SNDR referred to a full-scale sine, i.e. adding
             20 log10(512 / A). It assumes the error power does not grow with A.
    il_sfdr: carrier to largest interleaving spur only.
    """
    fund_bin = np.broadcast_to(fund_bin, power.shape[:-1])
    carrier = np.take_along_axis(power, fund_bin[..., None], -1)[..., 0]
    rest = power.copy()
    np.put_along_axis(rest, fund_bin[..., None], 0.0, -1)
    rest[..., 0] = 0.0
    tiny = 1e-30
    db = lambda p: 10 * np.log10(np.maximum(p, tiny))

    sndr = db(carrier) - db(rest.sum(-1))
    amplitude = np.sqrt(2 * carrier)
    out = {
        "sfdr": db(carrier) - db(rest.max(-1)),
        "spur_bin": rest.argmax(-1),
        "sndr": sndr,
        "enob": (sndr - 1.76) / 6.02,
        "enob_fs": (sndr - 1.76 + 20 * np.log10(2 ** (ADC_BITS - 1) / amplitude)) / 6.02,
    }
    worst = np.full(power.shape[:-1], tiny)
    for name, bins in interleaving_spur_bins(fund_bin, n).items():
        p = np.take_along_axis(rest, bins[..., None], -1)[..., 0]
        out[name] = db(p) - db(carrier)
        worst = np.maximum(worst, p)
    out["il_sfdr"] = db(carrier) - db(worst)
    return out


def analyse_samples(samples, fund_bin):
    return analyse_power(power_spectrum(samples), fund_bin, np.shape(samples)[-1])


def band_summary(freqs, sfdr, band, target):
    """In-band statistics for one curve on an ascending frequency grid."""
    inside = freqs <= band
    s = sfdr[inside]
    f = freqs[inside]
    ok = s >= target
    fails = np.flatnonzero(~ok)
    from_dc = f[fails[0] - 1] if len(fails) and fails[0] > 0 else (0.0 if len(fails) else f[-1])
    # longest run of passing tones anywhere in the band
    best = (0, 0, 0)
    start = None
    for i, good in enumerate(np.append(ok, False)):
        if good and start is None:
            start = i
        elif not good and start is not None:
            best = max(best, (i - start, start, i - 1))
            start = None
    return {
        "min_sfdr": s.min(), "freq_of_min_mhz": f[s.argmin()] / 1e6,
        "mean_sfdr": s.mean(), "median_sfdr": np.median(s), "p5_sfdr": np.percentile(s, 5),
        "fraction_meeting": ok.mean(),
        "bandwidth_from_lowest_tone_mhz": from_dc / 1e6,
        "longest_run_start_mhz": f[best[1]] / 1e6 if best[0] else 0.0,
        "longest_run_stop_mhz": f[best[2]] / 1e6 if best[0] else 0.0,
        "grid_step_mhz": (freqs[1] - freqs[0]) / 1e6,
    }


def clopper_pearson(passes, trials, confidence=0.95):
    from scipy.stats import beta
    a = (1 - confidence) / 2
    low = 0.0 if passes == 0 else beta.ppf(a, passes, trials - passes + 1)
    high = 1.0 if passes == trials else beta.ppf(1 - a, passes + 1, trials - passes)
    return low, high
