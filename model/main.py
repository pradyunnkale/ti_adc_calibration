from adc import FS, sample_dc, sample_sine
from calibration import (
    correct_gain_offset,
    correct_skew,
    estimate_gain_offset,
    estimate_skew,
)
from fir_design import design_ls_fir, design_constrained_ls_fir
from metrics import compute_sfdr, plot_spectrum

# Simulation parameters
NUM_SAMPLES = 4096
F_IN = 181.25e6
AMPLITUDE = 400
CAL_AMPLITUDE = 400
CAL_FREQ = 156.25e6
LS_BANDWIDTH = 150e6


def evaluate(samples, label, filename):
    print(f"\n{label}")

    sfdr = compute_sfdr(samples, F_IN, verbose=True)

    title = f"{label} at {F_IN / 1e6:g} MHz (SFDR {sfdr:.2f} dBc)"

    plot_spectrum(samples, title, filename)

    return sfdr


def main():

    print(f"Test tone: {F_IN / 1e6:g} MHz")
    print(f"LS design band: 0 to {LS_BANDWIDTH / 1e6:g} MHz")

    if F_IN > LS_BANDWIDTH:
        print("The test tone is outside the LS design band.")

    # Generate uncalibrated ADC output
    y_adc = sample_sine(F_IN, AMPLITUDE, NUM_SAMPLES)

    # Generate DC calibration measurements
    y_pos = sample_dc(CAL_AMPLITUDE, NUM_SAMPLES)
    y_neg = sample_dc(-CAL_AMPLITUDE, NUM_SAMPLES)

    # Estimate gain and offset
    gain_est, offset_est = estimate_gain_offset(
        y_pos, y_neg, CAL_AMPLITUDE
    )

    # Apply gain and offset correction
    y_corrected = correct_gain_offset(y_adc, gain_est, offset_est)

    # Generate timing calibration measurements
    y_timing = sample_sine(CAL_FREQ, CAL_AMPLITUDE, NUM_SAMPLES)
    y_timing = correct_gain_offset(y_timing, gain_est, offset_est)

    # Estimate timing skew
    skew_est = estimate_skew(y_timing, CAL_FREQ, CAL_AMPLITUDE)

    print("Estimated gains:", gain_est)
    print("Estimated offsets (LSB):", offset_est)
    print("Estimated timing skew (ps):", skew_est * 1e12)

    # Design FIR differentiators
    a_taylor, b_taylor = 8/12, -1/12
    a_ls, b_ls = design_ls_fir(FS, LS_BANDWIDTH)
    a_cls, b_cls = design_constrained_ls_fir(FS, LS_BANDWIDTH)

    print("\nFIR Coefficients")
    print(f"Taylor: a = {a_taylor:.8f}, b = {b_taylor:.8f}")
    print(f"LS:     a = {a_ls:.8f}, b = {b_ls:.8f}")
    print(f"CLS:    a = {a_cls:.8f}, b = {b_cls:.8f}")

    # Apply timing correction using all three differentiators
    y_taylor = correct_skew(y_corrected, skew_est, a_taylor, b_taylor)
    y_ls = correct_skew(y_corrected, skew_est, a_ls, b_ls)
    y_cls = correct_skew(y_corrected, skew_est, a_cls, b_cls)

    # Evaluate uncalibrated performance
    raw = evaluate(
        y_adc,
        "Uncalibrated ADC",
        "uncalibrated_fft.png"
    )

    # Evaluate gain and offset correction
    go = evaluate(
        y_corrected,
        "Gain and Offset Corrected ADC",
        "gain_offset_fft.png"
    )

    # Evaluate Taylor FIR
    taylor = evaluate(
        y_taylor,
        "Taylor FIR",
        "taylor_fft.png"
    )

    # Evaluate least-squares FIR
    ls = evaluate(
        y_ls,
        "Least Squares FIR",
        "ls_fft.png"
    )

    # Evaluate constrained least-squares FIR
    cls = evaluate(
        y_cls,
        "Constrained Least Squares FIR",
        "cls_fft.png"
    )

    # Compare SFDR improvements
    print("\nSFDR improvement over uncalibrated ADC")
    print(f"Gain and offset only: {go - raw:+.2f} dB")
    print(f"With Taylor FIR:      {taylor - raw:+.2f} dB")
    print(f"With LS FIR:          {ls - raw:+.2f} dB")
    print(f"With CLS FIR:         {cls - raw:+.2f} dB")

    # Compare differentiator performance
    print("\nDifferentiator comparison")
    print(f"LS vs Taylor:  {ls - taylor:+.2f} dB")
    print(f"CLS vs Taylor: {cls - taylor:+.2f} dB")
    print(f"CLS vs LS:     {cls - ls:+.2f} dB")


if __name__ == "__main__":
    main()