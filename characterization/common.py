"""Shared plumbing: paths, CSV output, plot style, batched ADC/calibration runs."""
import argparse
import csv
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "model"))

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from adc import (FS, coherent_bin, convert, gain_error, offset, sine_input, skew)
from calibration import (correct_gain_offset_batch, estimate_gain_offset_batch,
                         estimate_skew_batch, sample_differences)
from config import load_config, rng_stream
from fir_design import load_or_design
from metrics import analyse_power, spectrum_power

# Fixed entity -> colour mapping (validated categorical palette, fixed order).
METHOD_COLORS = {"taylor": "#257de0", "ls": "#f47230", "cls": "#00b894",
                 "minimax": "#f2a600", "cminimax": "#ee7fac"}
CATEGORICAL = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17",
               "#6a4ce2", "#ec4647"]
INK, MUTED, GRID = "#191919", "#666666", "#dddddd"
plt.rcParams.update({
    "figure.dpi": 100, "savefig.dpi": 220, "font.size": 10, "axes.titlesize": 11,
    "axes.edgecolor": MUTED, "axes.labelcolor": INK, "xtick.color": MUTED,
    "ytick.color": MUTED, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6,
    "axes.axisbelow": True, "axes.spines.top": False, "axes.spines.right": False,
    "lines.linewidth": 1.6, "legend.frameon": False, "legend.fontsize": 9,
    "svg.fonttype": "none",
})


def parse_args(doc):
    p = argparse.ArgumentParser(description=doc)
    p.add_argument("--quick", action="store_true", help="reduced smoke-test settings")
    return p.parse_args()


def output_dir(cfg):
    d = ROOT / "results" / ("characterization_quick" if cfg["quick_mode"] else "characterization")
    (d / "figures").mkdir(parents=True, exist_ok=True)
    return d


def run_script(main, doc):
    args = parse_args(doc)
    cfg = load_config(args.quick)
    start = time.perf_counter()
    main(cfg, output_dir(cfg))
    print(f"[{Path(sys.argv[0]).stem}] {time.perf_counter() - start:.1f} s")


def write_csv(path, rows):
    rows = list(rows)
    fields = list(dict.fromkeys(k for r in rows for k in r))
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fields)
        w.writeheader()
        for r in rows:
            w.writerow({k: f"{v:.8g}" if isinstance(v, (float, np.floating)) else v
                        for k, v in r.items()})


def read_csv(path):
    def conv(v):
        try:
            return float(v)
        except ValueError:
            return v
    with open(path, newline="") as fh:
        return [{k: conv(v) for k, v in r.items()} for r in csv.DictReader(fh)]


def save_figure(fig, out, name):
    fig.savefig(out / "figures" / f"{name}.png", bbox_inches="tight")
    fig.savefig(out / "figures" / f"{name}.svg", bbox_inches="tight")
    plt.close(fig)


def spec_lines(ax, cfg, band=True, axis="y"):
    line = ax.axhline if axis == "y" else ax.axvline
    line(cfg["spec"]["sfdr_dbc"], color=INK, ls="--", lw=1.1, label="60 dBc specification")
    if band:
        ax.axvline(cfg["spec"]["band_hz"] / 1e6, color=MUTED, ls=":", lw=1.1,
                   label="150 MHz band edge")


def filter_bank(cfg):
    f = cfg["fir"]
    return load_or_design(f["taps"], FS, cfg["spec"]["band_hz"], f["design_points"],
                          output_dir(cfg) / "fir_coefficients.json")


def architectures(cfg):
    """Shortlisted float filters plus integer candidates, name -> coefficients."""
    bank = filter_bank(cfg)
    archs = {n: bank[n] for n in cfg["shortlist"]["float"]}
    for name, c in cfg["candidates"].items():
        archs[name] = np.array(c["ints"]) / 2 ** c["frac"]
    return archs


def recommended_format(cfg, **changes):
    from fixed_point import FixedPointFormat
    r = cfg["recommended"]
    cand = cfg["candidates"][r["candidate"]]
    keys = ("gain_frac", "offset_frac", "skew_frac", "data_frac", "slope_frac", "out_frac")
    values = {k: r[k] for k in keys} | {"fir_frac": cand["frac"]} | changes
    return cand["ints"], FixedPointFormat(**values)


def snap_bins(freqs, n):
    return np.unique([coherent_bin(f, n) for f in freqs])


def baseline_mismatch():
    """The original deterministic configuration as a batch of one."""
    return gain_error[None], offset.astype(float)[None], skew[None]


def draw_mismatch(cfg, trials, **override):
    """Independent zero-mean Gaussian channel mismatch per trial.

    The same trial index always uses the same unit normals, so sensitivity
    curves compare scaled versions of the same ADC population.
    """
    s = cfg["mismatch_sigma"] | override
    z = np.stack([rng_stream(cfg["seeds"]["master"], "mismatch", t).standard_normal((3, 4))
                  for t in trials])
    return z[:, 0] * s["gain"], z[:, 1] * s["offset_lsb"], z[:, 2] * s["skew_s"]


def normals(cfg, purpose, trials, shape):
    return np.stack([rng_stream(cfg["seeds"]["master"], purpose, t).standard_normal(shape)
                     for t in trials])


def calibrate(cfg, mismatch, trials, noise_lsb=None, samples_per_channel=None,
              timing_freq=None, remove_common=None, jitter_s=0.0):
    """Foreground calibration of each trial from its own noisy measurements."""
    g, o, s = mismatch
    c = cfg["calibration"]
    noise_lsb = cfg["mismatch_sigma"]["noise_lsb"] if noise_lsb is None else noise_lsb
    n = 4 * (samples_per_channel or c["samples_per_channel"])
    freq = timing_freq or c["timing_freq_hz"]
    remove_common = c["remove_common_skew"] if remove_common is None else remove_common
    noise = noise_lsb * normals(cfg, "calibration_noise", trials, (3, n))
    a = c["dc_amplitude_lsb"]
    gain, off = estimate_gain_offset_batch(
        convert(np.full((len(trials), n), a), g, o, noise[:, 0]),
        convert(np.full((len(trials), n), -a), g, o, noise[:, 1]), a)
    t = np.arange(n) / FS + s[:, np.arange(n) % 4]
    if jitter_s:
        t = t + jitter_s * normals(cfg, "calibration_jitter", trials, (n,))
    y = convert(c["timing_amplitude_lsb"] * np.sin(2 * np.pi * freq * t), g, o, noise[:, 2])
    y = correct_gain_offset_batch(y, gain, off)
    return gain, off, estimate_skew_batch(y, freq, c["timing_amplitude_lsb"], remove_common)


def acquire(cfg, mismatch, trials, bins, amplitude=None, noise_lsb=None, jitter_s=0.0):
    """Independent test records, int16 (trials, bins, N)."""
    g, o, s = mismatch
    n = cfg["test"]["fft_length"]
    amplitude = amplitude or cfg["test"]["amplitude_lsb"]
    noise_lsb = cfg["mismatch_sigma"]["noise_lsb"] if noise_lsb is None else noise_lsb
    noise = noise_lsb * normals(cfg, "test_noise", trials, (len(bins), n))
    jitter = jitter_s * normals(cfg, "aperture_jitter", trials, (len(bins), n)) if jitter_s else None
    x = sine_input(bins, amplitude, n, s, jitter_s=jitter)
    return convert(x, g[:, None], o[:, None], noise)


def evaluate_float(raw, estimates, bins, archs, amplitude, references=True):
    """Metrics for every architecture on the SAME records.

    The FIR correction is linear, so the spectra of tau * (y[n+k] - y[n-k])
    are computed once and combined per coefficient set.
    """
    gain, off, sk = estimates
    n = raw.shape[-1]
    reach = max((len(c) for c in archs.values()), default=0)
    yc = correct_gain_offset_batch(raw, gain[:, None], off[:, None])
    tau = sk[:, None, np.arange(n) % 4] * FS
    base = np.fft.rfft(yc)
    out = {}
    if references:
        out["raw"] = analyse_power(spectrum_power(np.fft.rfft(raw), n), bins, n)
        # offset only: subtract the estimated offset, leave the gain error
        os_ = raw - off[:, None, np.arange(n) % 4]
        out["offset"] = analyse_power(spectrum_power(np.fft.rfft(os_), n), bins, n)
        out["gain_offset"] = analyse_power(spectrum_power(base, n), bins, n)
        w = 2 * np.pi * np.asarray(bins) / n
        phase = 2 * np.pi * ((np.asarray(bins)[:, None] * np.arange(n)) % n) / n
        exact = amplitude * w[:, None] * np.cos(phase)
        out["ideal_derivative"] = analyse_power(
            spectrum_power(base - np.fft.rfft(tau * exact), n), bins, n)
    if reach:
        terms = np.fft.rfft(tau * sample_differences(yc, reach))
        for name, c in archs.items():
            spec = base - np.tensordot(np.asarray(c, float), terms[:len(c)], axes=1)
            out[name] = analyse_power(spectrum_power(spec, n), bins, n)
    return out


REFERENCE_LABELS = {
    "raw": "Uncalibrated", "offset": "Offset only", "gain_offset": "Gain + offset",
    "ideal_derivative": "Ideal derivative", "matched": "Matched ADC (noise + quantisation)",
}
