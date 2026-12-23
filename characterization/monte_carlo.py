"""Monte Carlo over assumed mismatch: time-domain trials plus a larger noise-free
analytic study that resolves small failure probabilities."""
from common import *
from calibration import skew_estimator_std
from fixed_point import correct, quantise_parameters
from metrics import analyse_samples, clopper_pearson
from theory import image_sfdr

CHUNK = 20
PCT = [1, 5, 50, 95, 99]


def describe(x):
    x = np.asarray(x, float).ravel()
    return {"mean": x.mean(), "std": x.std(ddof=1),
            **{f"p{p}": v for p, v in zip(PCT, np.percentile(x, PCT))}}


def fixed_variants(cfg):
    """Bit-accurate runs of the recommended design at two output widths."""
    ints, f0 = recommended_format(cfg, out_frac=0)
    _, f2 = recommended_format(cfg, out_frac=2)
    return {"fixed_10b_out": (ints, f0), "fixed_12b_out": (ints, f2)}


def simulate(cfg, archs, trials, bins):
    n, amp = cfg["test"]["fft_length"], cfg["test"]["amplitude_lsb"]
    fixed = fixed_variants(cfg)
    store, cal = {}, {k: [] for k in ("gain", "offset", "skew", "res_gain", "res_offset", "res_skew")}
    for i in range(0, trials, CHUNK):
        t = list(range(i, min(i + CHUNK, trials)))
        mm = draw_mismatch(cfg, t)
        est = calibrate(cfg, mm, t)
        raw = acquire(cfg, mm, t, bins)
        res = evaluate_float(raw, est, bins, archs, amp)
        for name, (ints, fmt) in fixed.items():
            regs = quantise_parameters(*est, None, fmt, fir_ints=ints)
            res[name] = analyse_samples(correct(raw, regs, fmt) / 2.0 ** fmt.out_frac, bins)
        for a, m in res.items():
            for k in ("sfdr", "sndr", "il_sfdr"):
                store.setdefault(a, {}).setdefault(k, []).append(m[k])
        cal["gain"].append(est[0] - 1 - mm[0])
        cal["offset"].append(est[1] - mm[1])
        cal["skew"].append(est[2] - mm[2])
        rel = lambda v: v - v.mean(-1, keepdims=True)
        cal["res_gain"].append(rel((1 + mm[0]) / est[0]))
        cal["res_offset"].append(rel((mm[1] - est[1]) / est[0]))
        cal["res_skew"].append(rel(mm[2] - est[2]))
    return ({a: {k: np.concatenate(v) for k, v in d.items()} for a, d in store.items()},
            {k: np.concatenate(v) for k, v in cal.items()})


def analytic(cfg, archs, trials, freqs):
    """Worst in-band image per trial with calibration residuals, no noise floor."""
    rng = rng_stream(cfg["seeds"]["master"], "analytic")
    s, c = cfg["mismatch_sigma"], cfg["calibration"]
    ns = c["samples_per_channel"]
    sg = np.sqrt((s["noise_lsb"] ** 2 + 1 / 12) / (2 * ns)) / c["dc_amplitude_lsb"]
    st = skew_estimator_std(s["noise_lsb"], 1, c["timing_freq_hz"], c["timing_amplitude_lsb"], ns)
    wt = 2 * np.pi * c["timing_freq_hz"]
    w = np.linspace(2 * np.pi * 1e6, 2 * np.pi * cfg["spec"]["band_hz"], freqs) / FS
    worst = {a: [] for a in ["ideal_derivative", *archs]}
    for i in range(0, trials, 1000):
        m = min(1000, trials - i)
        sk = rng.normal(0, s["skew_s"], (m, 4))
        g = 1 + rng.normal(0, sg, (m, 4))
        est = np.sin(wt * sk) / wt + rng.normal(0, st, (m, 4))
        for a, c_ in {"ideal_derivative": "ideal", **archs}.items():
            worst[a].append(image_sfdr(w, g, sk, est, c_).min(-1))
    return {a: np.concatenate(v) for a, v in worst.items()}


def main(cfg, out):
    mc, target = cfg["monte_carlo"], cfg["spec"]["sfdr_dbc"]
    n = cfg["test"]["fft_length"]
    bins = snap_bins(mc["freqs_hz"], n)
    archs = architectures(cfg)
    res, cal = simulate(cfg, archs, mc["trials"], bins)

    units = {"gain": (1e6, "ppm"), "offset": (1, "LSB"), "skew": (1e15, "fs"),
             "res_gain": (1e6, "ppm"), "res_offset": (1, "LSB"), "res_skew": (1e15, "fs")}
    rows = []
    for k, (scale, unit) in units.items():
        rows.append({"quantity": k, "unit": unit, **describe(cal[k] * scale),
                     "rms": np.sqrt(np.mean((cal[k] * scale) ** 2))})
    rows.append({"quantity": "skew_std_theory", "unit": "fs", "rms": 1e15 * skew_estimator_std(
        cfg["mismatch_sigma"]["noise_lsb"], 1, cfg["calibration"]["timing_freq_hz"],
        cfg["calibration"]["timing_amplitude_lsb"], cfg["calibration"]["samples_per_channel"])})
    write_csv(out / "mc_calibration_errors.csv", rows)
    write_csv(out / "mc_calibration_errors_raw.csv", (
        {"trial": t, "channel": c, "gain_error_ppm": cal["gain"][t, c] * 1e6,
         "offset_error_lsb": cal["offset"][t, c], "skew_error_fs": cal["skew"][t, c] * 1e15}
        for t in range(mc["trials"]) for c in range(4)))

    summary = []
    for a, d in res.items():
        for metric, values in [("worst_sfdr", d["sfdr"].min(-1)), ("sfdr_all_tones", d["sfdr"]),
                               ("worst_il_sfdr", d["il_sfdr"].min(-1)),
                               ("worst_sndr", d["sndr"].min(-1))]:
            r = {"architecture": a, "metric": metric, **describe(values)}
            if metric == "worst_sfdr":
                p = int((values >= target).sum())
                lo, hi = clopper_pearson(p, len(values))
                r |= {"trials": len(values), "passes": p, "pass_rate": p / len(values),
                      "ci95_low": lo, "ci95_high": hi,
                      "pass_rate_63dbc": np.mean(values >= target + cfg["spec"]["preferred_margin_db"])}
                print(f"{a:17s} worst-tone SFDR p1 {r['p1']:.2f} p5 {r['p5']:.2f} med {r['p50']:.2f}"
                      f"  pass {p}/{len(values)} CI [{lo:.4f}, {hi:.4f}]  >=63 {r['pass_rate_63dbc']:.3f}")
            summary.append(r)
    write_csv(out / "mc_summary.csv", summary)
    write_csv(out / "mc_worst_sfdr_per_trial.csv", (
        {"trial": t, **{a: d["sfdr"][t].min() for a, d in res.items()}} for t in range(mc["trials"])))
    write_csv(out / "mc_by_frequency.csv", (
        {"architecture": a, "freq_mhz": b * FS / n / 1e6, **describe(d["sfdr"][:, i])}
        for a, d in res.items() for i, b in enumerate(bins)))

    an = analytic(cfg, archs, mc["analytic_trials"], mc["analytic_freqs"])
    rows = []
    for a, v in an.items():
        fails = int((v < target).sum())
        lo, hi = clopper_pearson(fails, len(v))
        rows.append({"architecture": a, "trials": len(v), "failures": fails,
                     "failure_rate": fails / len(v), "ci95_low": lo, "ci95_high": hi,
                     "failure_rate_63dbc": np.mean(v < target + 3), "min": v.min(), **describe(v)})
        print(f"analytic {a:17s} fail {fails}/{len(v)}  [{lo:.2e}, {hi:.2e}]  "
              f"<63: {rows[-1]['failure_rate_63dbc']:.4f}  p1 {rows[-1]['p1']:.2f}")
    write_csv(out / "mc_analytic.csv", rows)

    rec = cfg["recommended"]["candidate"]
    shown = ["raw", "gain_offset", "taylor-5", "minimax-5", "minimax-7", rec, "minimax-9",
             "fixed_12b_out", "fixed_10b_out"]
    labels = REFERENCE_LABELS | {"taylor-5": "Taylor, 5 taps", "minimax-5": "Minimax, 5 taps",
                                 "minimax-7": "Minimax, 7 taps", "minimax-9": "Minimax, 9 taps",
                                 rec: f"Recommended ({rec}), float data",
                                 "fixed_12b_out": "Recommended, bit-accurate, 12-bit out",
                                 "fixed_10b_out": "Recommended, bit-accurate, 10-bit out"}
    fig, ax = plt.subplots(figsize=(10, 5.5))
    data = [res[a]["sfdr"].min(-1) for a in shown]
    ax.boxplot(data, orientation="horizontal", whis=(1, 99), widths=0.55, patch_artist=True,
               showfliers=True, boxprops=dict(facecolor="#9cc4f0", edgecolor=INK, lw=0.9),
               medianprops=dict(color=INK, lw=1.6),
               flierprops=dict(marker=".", ms=4, markerfacecolor=MUTED, markeredgecolor="none"))
    ax.set_yticks(range(1, len(shown) + 1), [labels[a] for a in shown])
    ax.invert_yaxis()
    spec_lines(ax, cfg, band=False, axis="x")
    ax.set(xlabel="Worst SFDR over the in-band test tones (dBc)",
           title=f"Monte Carlo, {mc['trials']} trials (box: quartiles, whiskers: 1st-99th percentile)")
    ax.legend(loc="lower left")
    save_figure(fig, out, "mc_sfdr_distribution")

    fig, axes = plt.subplots(1, 3, figsize=(14, 4))
    for ax, (k, title, unit) in zip(axes, [("gain", "Gain estimate", "ppm"),
                                           ("offset", "Offset estimate", "LSB"),
                                           ("skew", "Timing-skew estimate", "fs")]):
        v = cal[k].ravel() * units[k][0]
        ax.hist(v, 60, color=CATEGORICAL[0], edgecolor="white", linewidth=0.4)
        ax.set(title=f"{title}: std {v.std():.3g} {unit}", xlabel=f"Estimation error ({unit})")
    axes[0].set_ylabel("Channel estimates")
    save_figure(fig, out, "mc_calibration_errors")


if __name__ == "__main__":
    run_script(main, __doc__)
