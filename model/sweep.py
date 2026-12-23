from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

from adc import FS, sample_dc, sample_sine
from calibration import (
    correct_gain_offset,
    correct_skew,
    estimate_gain_offset,
    estimate_skew,
)
from fir_design import design_ls_fir, design_constrained_ls_fir
from main import NUM_SAMPLES, AMPLITUDE, CAL_AMPLITUDE, CAL_FREQ, LS_BANDWIDTH
from metrics import compute_sfdr


def main():

    # Estimate gain and offset
    pos = sample_dc(CAL_AMPLITUDE, NUM_SAMPLES)
    neg = sample_dc(-CAL_AMPLITUDE, NUM_SAMPLES)

    gain, offset = estimate_gain_offset(pos, neg, CAL_AMPLITUDE)

    # Estimate timing skew
    timing = sample_sine(CAL_FREQ, CAL_AMPLITUDE, NUM_SAMPLES)
    timing = correct_gain_offset(timing, gain, offset)

    skew = estimate_skew(timing, CAL_FREQ, CAL_AMPLITUDE)

    # Design FIR differentiators
    filters = {
        "Taylor": (8/12, -1/12),
        "LS": design_ls_fir(FS, LS_BANDWIDTH),
        "CLS": design_constrained_ls_fir(FS, LS_BANDWIDTH),
    }

    # Generate coherent input frequencies
    bins = np.arange(1, NUM_SAMPLES // 2, 2)
    freqs = bins * FS / NUM_SAMPLES

    # Allocate SFDR matrix
    labels = ["Raw", "Gain + offset", *filters]
    sfdr = np.zeros((len(freqs), len(labels)))

    # Frequency sweep
    for i, freq in enumerate(freqs):

        # Generate ADC measurements
        raw = sample_sine(freq, AMPLITUDE, NUM_SAMPLES)

        # Apply gain and offset correction
        corrected = correct_gain_offset(raw, gain, offset)

        # Evaluate baseline performance
        sfdr[i, 0] = compute_sfdr(raw, freq)
        sfdr[i, 1] = compute_sfdr(corrected, freq)

        # Evaluate each FIR differentiator
        for j, (a, b) in enumerate(filters.values(), start=2):

            output = correct_skew(corrected, skew, a, b)

            sfdr[i, j] = compute_sfdr(output, freq)

    # Create results directory
    results = Path(__file__).resolve().parent.parent / "results"
    results.mkdir(exist_ok=True)

    # Export numerical results
    np.savetxt(
        results / "sfdr_sweep.csv",
        np.column_stack((freqs, sfdr)),
        delimiter=",",
        comments="",
        header="freq_hz,raw_dbc,gain_offset_dbc,taylor_dbc,ls_dbc,cls_dbc",
    )

    # Plot SFDR vs input frequency
    plt.figure(figsize=(12, 6))

    for j, label in enumerate(labels):
        plt.plot(
            freqs / 1e6,
            sfdr[:, j],
            label=label,
            linewidth=1.5
        )

    # Mark FIR optimization bandwidth
    plt.axvline(
        LS_BANDWIDTH / 1e6,
        linestyle="--",
        color="black",
        label="Design Bandwidth"
    )

    plt.xlabel("Input Frequency (MHz)")
    plt.ylabel("SFDR (dBc)")
    plt.title("TI-ADC Calibration Performance vs Input Frequency")
    plt.xlim(0, FS / 2e6)
    plt.legend()
    plt.grid(True, alpha=0.3)
    plt.tight_layout()

    plt.savefig(results / "sfdr_sweep.png", dpi=300)
    plt.close()

    # Calculate minimum in-band SFDR
    in_band = freqs <= LS_BANDWIDTH

    print("\nMinimum SFDR across tested in-band tones")

    for j, label in enumerate(labels):
        minimum = np.min(sfdr[in_band, j])
        print(f"{label:15s} {minimum:.2f} dBc")


if __name__ == "__main__":
    main()