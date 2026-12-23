"""SFDR/SNDR/ENOB versus frequency for the original deterministic mismatch."""
from common import *
from fir_design import METHOD_LABELS, METHODS
from metrics import band_summary

SPURS = ["offset_fs4", "offset_fs2", "image_fs4_minus", "image_fs4_plus", "image_fs2_minus"]
KEEP = ["sfdr", "il_sfdr", "sndr", "enob", "enob_fs"] + SPURS


def sweep(cfg, bins):
    bank = filter_bank(cfg) | architectures(cfg)
    mm = baseline_mismatch()
    est = calibrate(cfg, mm, [0])               # once per ADC, then held constant
    zero = tuple(np.zeros((1, 4)) for _ in range(3))
    amp, n = cfg["test"]["amplitude_lsb"], cfg["test"]["fft_length"]
    noise = cfg["mismatch_sigma"]["noise_lsb"] * normals(
        cfg, "test_noise", [0], (len(bins), n))
    parts = {}
    for i in range(0, len(bins), 64):
        b = bins[i:i + 64]
        x = lambda s: sine_input(b, amp, n, s)
        eps = noise[:, i:i + 64]
        raw = convert(x(mm[2]), mm[0][:, None], mm[1][:, None], eps)
        res = evaluate_float(raw, est, b, bank, amp)
        ideal = convert(x(zero[2]), zero[0][:, None], zero[1][:, None], eps)
        res["matched"] = analyse_power(spectrum_power(np.fft.rfft(ideal), n), b, n)
        for name, m in res.items():
            for k in KEEP:
                parts.setdefault(name, {}).setdefault(k, []).append(m[k][0])
    return est, {a: {k: np.concatenate(v) for k, v in d.items()} for a, d in parts.items()}


def main(cfg, out):
    n = cfg["test"]["fft_length"]
    bins = np.arange(1, n // 2, cfg["frequency_sweep"]["bin_step"])
    freqs = bins * FS / n
    band, target = cfg["spec"]["band_hz"], cfg["spec"]["sfdr_dbc"]
    est, res = sweep(cfg, bins)
    print("skew estimate (ps):", est[2][0] * 1e12)

    write_csv(out / "frequency_sweep.csv", (
        {"architecture": a, "freq_mhz": f / 1e6, **{k: d[k][i] for k in KEEP},
         "sfdr_improvement": d["sfdr"][i] - res["raw"]["sfdr"][i]}
        for a, d in res.items() for i, f in enumerate(freqs)))
    inside = freqs <= band
    summary = []
    for a, d in res.items():
        summary.append({"architecture": a, **band_summary(freqs, d["sfdr"], band, target),
                        "min_il_sfdr": d["il_sfdr"][inside].min(),
                        "min_sndr": d["sndr"][inside].min(), "mean_enob": d["enob"][inside].mean(),
                        "mean_enob_fs": d["enob_fs"][inside].mean()})
    write_csv(out / "frequency_sweep_summary.csv", summary)
    for r in summary:
        print(f"{r['architecture']:17s} min {r['min_sfdr']:6.2f} @ {r['freq_of_min_mhz']:6.1f}  "
              f"p5 {r['p5_sfdr']:6.2f}  med {r['median_sfdr']:6.2f}  pass {r['fraction_meeting']:.3f}  "
              f"BW {r['bandwidth_from_lowest_tone_mhz']:6.1f} MHz  SNDR {r['min_sndr']:.2f}")

    mhz = freqs / 1e6
    for metric, ylabel, ylim, name in [
            ("sfdr", "SFDR (dBc)", (30, 90), "sfdr_vs_frequency"),
            ("sndr", "SNDR (dB)", (30, 56), "sndr_vs_frequency"),
            ("enob", "ENOB at -2.1 dBFS input (bits)", (4.5, 9), "enob_vs_frequency")]:
        fig, axes = plt.subplots(2, 2, figsize=(13, 8), sharex=True, sharey=True)
        for ax, t in zip(axes.flat, [5, 7, 9, 11]):
            ax.plot(mhz, res["raw"][metric], color="#aaaaaa", lw=1, label="Uncalibrated")
            ax.plot(mhz, res["gain_offset"][metric], color=MUTED, lw=1, label="Gain + offset")
            ax.plot(mhz, res["matched"][metric], color="#cccccc", lw=0.8, label="Matched ADC")
            for m in METHODS:
                ax.plot(mhz, res[f"{m}-{t}"][metric], color=METHOD_COLORS[m], lw=1.1,
                        label=METHOD_LABELS[m])
            if metric == "sfdr":
                spec_lines(ax, cfg)
            else:
                ax.axvline(band / 1e6, color=MUTED, ls=":", lw=1.1, label="150 MHz band edge")
            ax.set(title=f"{t} taps", xlim=(0, 200), ylim=ylim)
        for ax in axes[1]:
            ax.set_xlabel("Input frequency (MHz)")
        for ax in axes[:, 0]:
            ax.set_ylabel(ylabel)
        fig.legend(*axes[0, 0].get_legend_handles_labels(), loc="lower center", ncol=5,
                   bbox_to_anchor=(0.5, -0.03))
        save_figure(fig, out, name)

    fig, axes = plt.subplots(1, 3, figsize=(14, 4.2), sharey=True)
    names = {"offset_fs4": "Offset, Fs/4", "offset_fs2": "Offset, Fs/2",
             "image_fs4_minus": "Image, |Fs/4 - f|", "image_fs4_plus": "Image, Fs/4 + f",
             "image_fs2_minus": "Image, Fs/2 - f"}
    for ax, (a, title) in zip(axes, [("raw", "Uncalibrated"), ("gain_offset", "Gain + offset"),
                                     ("minimax-7", "Minimax, 7 taps")]):
        for (s, label), color in zip(names.items(), CATEGORICAL):
            ax.plot(mhz, res[a][s], color=color, lw=1, label=label)
        ax.axhline(-target, color=INK, ls="--", lw=1.1, label="-60 dBc")
        ax.axvline(band / 1e6, color=MUTED, ls=":", lw=1.1)
        ax.set(title=title, xlabel="Input frequency (MHz)", xlim=(0, 200), ylim=(-110, -30))
    axes[0].set_ylabel("Spur level (dBc)")
    fig.legend(*axes[0].get_legend_handles_labels(), loc="lower center", ncol=6,
               bbox_to_anchor=(0.5, -0.1))
    save_figure(fig, out, "interleaving_spurs")

    fig, ax = plt.subplots(figsize=(8.5, 5))
    lookup = {r["architecture"]: r for r in summary}
    taps = cfg["fir"]["taps"]
    for m in METHODS:
        ax.plot(taps, [lookup[f"{m}-{t}"]["min_sfdr"] for t in taps], "o-", ms=7,
                color=METHOD_COLORS[m], label=METHOD_LABELS[m])
    ax.axhline(lookup["matched"]["min_sfdr"], color=MUTED, lw=1.1, ls="-.",
               label="Matched ADC (noise limit)")
    spec_lines(ax, cfg, band=False)
    ax.set(xlabel="FIR taps", ylabel="Minimum SFDR, 0-150 MHz (dBc)", xticks=taps,
           title="Minimum in-band SFDR, deterministic mismatch, float output")
    ax.legend(loc="center left", bbox_to_anchor=(1.01, 0.5))
    save_figure(fig, out, "min_sfdr_vs_taps")


if __name__ == "__main__":
    run_script(main, __doc__)
