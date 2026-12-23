"""One-at-a-time sensitivity around the nominal statistical assumptions."""
from concurrent.futures import ProcessPoolExecutor

from common import *
from metrics import clopper_pearson

CHUNK = 20
SWEEPS = {
    "gain_sigma_pct": ("Gain mismatch sigma (%)", [0, 0.25, 0.5, 1, 2, 3, 5]),
    "offset_sigma_lsb": ("Offset mismatch sigma (LSB)", [0, 1, 2, 5, 10, 20]),
    "skew_sigma_ps": ("Static skew sigma (ps)", [0, 2.5, 5, 10, 15, 20, 30, 40]),
    "amplitude_lsb": ("Input amplitude (LSB)", [12, 25, 50, 100, 200, 400, 480, 511]),
    "noise_lsb": ("Additive noise sigma (LSB)", [0, 0.1, 0.25, 0.5, 1, 2, 4]),
    "cal_samples": ("Calibration samples per channel", [16, 64, 256, 1024, 4096, 16384]),
    "cal_freq_mhz": ("Timing calibration frequency (MHz)",
                     [9.765625, 31.25, 50, 81.25, 100, 131.25, 150, 156.25, 181.25, 193.75]),
    "common_delay_ps": ("Common delay (ps), kept", [0, 20, 50, 100, 200]),
    "common_delay_removed_ps": ("Common delay (ps), mean removed", [0, 20, 50, 100, 200]),
    "jitter_ps": ("Random aperture jitter (ps rms)", [0, 0.25, 0.5, 1, 2, 5]),
}


def run_point(cfg, archs, bins, trials, key, value):
    mis, cal, acq, common, amp = {}, {}, {}, 0.0, cfg["test"]["amplitude_lsb"]
    if key == "gain_sigma_pct": mis["gain"] = value / 100
    elif key == "offset_sigma_lsb": mis["offset_lsb"] = value
    elif key == "skew_sigma_ps": mis["skew_s"] = value * 1e-12
    elif key == "amplitude_lsb": amp = value
    elif key == "noise_lsb": cal["noise_lsb"] = acq["noise_lsb"] = value
    elif key == "cal_samples": cal["samples_per_channel"] = value
    elif key == "cal_freq_mhz": cal["timing_freq"] = value * 1e6
    elif key == "common_delay_ps": common = value * 1e-12
    elif key == "common_delay_removed_ps":
        common = value * 1e-12
        cal["remove_common"] = True
    elif key == "jitter_ps": cal["jitter_s"] = acq["jitter_s"] = value * 1e-12
    res, skew_err = {}, []
    for i in range(0, trials, CHUNK):
        t = list(range(i, min(i + CHUNK, trials)))
        g, o, s = draw_mismatch(cfg, t, **mis)
        mm = (g, o, s + common)
        est = calibrate(cfg, mm, t, **cal)
        raw = acquire(cfg, mm, t, bins, amplitude=amp, **acq)
        for a, m in evaluate_float(raw, est, bins, archs, amp).items():
            for k in ("sfdr", "il_sfdr", "sndr"):
                res.setdefault((a, k), []).append(m[k].min(-1))
        rel = lambda v: v - v.mean(-1, keepdims=True)
        skew_err.append(rel(est[2]) - rel(mm[2]))
    return {k: np.concatenate(v) for k, v in res.items()}, np.concatenate(skew_err)


def main(cfg, out):
    sc = cfg["sensitivity"]
    bins = snap_bins(sc["freqs_hz"], cfg["test"]["fft_length"])
    rec = cfg["recommended"]["candidate"]
    every = architectures(cfg)
    archs = {a: every[a] for a in dict.fromkeys(["minimax-5", "minimax-7", rec, "minimax-9"])}
    target, rows = cfg["spec"]["sfdr_dbc"], []
    jobs = [(k, v) for k, (_, values) in SWEEPS.items() for v in values]
    # Streams depend on (purpose, trial) only, so the result is order independent.
    with ProcessPoolExecutor(max_workers=6) as pool:
        futures = {j: pool.submit(run_point, cfg, archs, bins, sc["trials"], *j) for j in jobs}
        for key, v in jobs:
            res, err = futures[key, v].result()
            for a in ["gain_offset", "ideal_derivative", *archs]:
                x = res[a, "sfdr"]
                p = int((x >= target).sum())
                lo, hi = clopper_pearson(p, len(x))
                rows.append({"parameter": key, "value": v, "architecture": a,
                             "median_worst_sfdr": np.median(x), "p5_worst_sfdr": np.percentile(x, 5),
                             "p5_worst_il_sfdr": np.percentile(res[a, "il_sfdr"], 5),
                             "median_worst_sndr": np.median(res[a, "sndr"]),
                             "pass_rate": p / len(x), "ci95_low": lo, "ci95_high": hi,
                             "relative_skew_error_rms_fs": 1e15 * np.sqrt(np.mean(err ** 2))})
            r = {q["architecture"]: q for q in rows[-len(archs) - 2:]}
            print(f"{key:24s}{v:9.4g}  " + "  ".join(
                f"{a}: {r[a]['p5_worst_sfdr']:.1f}/{r[a]['p5_worst_il_sfdr']:.1f} ({r[a]['pass_rate']:.2f})"
                for a in archs) + f"  skew err {r[rec]['relative_skew_error_rms_fs']:.1f} fs", flush=True)
    write_csv(out / "sensitivity.csv", rows)

    colors = {"minimax-5": CATEGORICAL[0], "minimax-7": CATEGORICAL[1], "minimax-9": CATEGORICAL[2]}
    names = {f"minimax-{t}": f"Minimax, {t} taps" for t in (5, 7, 9)}
    colors.setdefault(rec, CATEGORICAL[6])
    names.setdefault(rec, f"Recommended ({rec})")
    fig, axes = plt.subplots(2, 5, figsize=(20, 8), sharey=True)
    for ax, (key, (label, values)) in zip(axes.flat, SWEEPS.items()):
        for a in archs:
            q = [r for r in rows if r["parameter"] == key and r["architecture"] == a]
            y = [r["p5_worst_sfdr"] if r["p5_worst_sfdr"] > 5 else np.nan for r in q]
            ax.plot([r["value"] for r in q], y, "o-", ms=5,
                    color=colors[a], label=names[a])
        spec_lines(ax, cfg, band=False)
        if key == "cal_samples":
            ax.set_xscale("log", base=4)
        ax.set(xlabel=label, ylim=(35, 85))
        if key == "cal_freq_mhz":
            ax.text(0.03, 0.04, "50, 100, 150 MHz: singular (multiples of Fs/8)", fontsize=8,
                    color=MUTED, transform=ax.transAxes)
    for ax in axes[:, 0]:
        ax.set_ylabel("5th-percentile worst-tone SFDR (dBc)")
    fig.legend(*axes[0, 0].get_legend_handles_labels(), loc="lower center", ncol=5,
               bbox_to_anchor=(0.5, -0.02))
    save_figure(fig, out, "sensitivity")


if __name__ == "__main__":
    run_script(main, __doc__)
