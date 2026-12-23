"""Word-length exploration with the bit-accurate integer datapath.

Bench: the original deterministic ADC plus random instances, the same int16
records for every format. The float reference uses the same estimates and an
UNQUANTISED double-precision output. Each fixed-point row states its output width.
"""
from common import *
from fixed_point import (FINE, ROUNDING_MODES, correct, datapath_widths, quantise,
                         quantise_parameters, replace, signed_limits)
from metrics import analyse_samples


def build_bench(cfg):
    p = cfg["precision"]
    n = cfg["test"]["fft_length"]
    last = int(cfg["spec"]["band_hz"] * n / FS)
    bins = np.unique(np.r_[np.arange(1, last, p["bin_step"]), last - 1])
    trials = list(range(10_000, 10_000 + p["random_instances"]))   # not used by Monte Carlo
    mm = tuple(np.concatenate([a, b]) for a, b in zip(baseline_mismatch(), draw_mismatch(cfg, trials)))
    ids = [0] + trials
    return {"bins": bins, "est": calibrate(cfg, mm, ids), "raw": acquire(cfg, mm, ids, bins)}


def main(cfg, out):
    bench = build_bench(cfg)
    bins, raw, est = bench["bins"], bench["raw"], bench["est"]
    amp = cfg["test"]["amplitude_lsb"]
    ints, rec = recommended_format(cfg)
    coeffs = np.array(ints) / 2 ** rec.fir_frac
    limit = cfg["precision"]["max_degradation_db"]

    def floating(c):
        return evaluate_float(raw, est, bins, {"x": c}, amp, references=False)["x"]

    ref = floating(coeffs)
    from calibration import correct_skew_fir
    yc = correct_gain_offset_batch(raw, est[0][:, None], est[1][:, None])
    ref_y = np.stack([correct_skew_fir(a, k, coeffs) for a, k in zip(yc, est[2])])

    def score(fmt, study, setting, reference=ref, fir=None, target_y=ref_y):
        fir = ints if fir is None else fir
        if fir is ints and fmt.fir_frac != rec.fir_frac:     # exact rescale of the CSD integers
            fir = [int(v) << (fmt.fir_frac - rec.fir_frac) for v in ints]
        regs = quantise_parameters(*est, coeffs, fmt, fir_ints=fir)
        y = correct(raw, regs, fmt) / 2.0 ** fmt.out_frac
        m = analyse_samples(y, bins)
        worst, base = m["sfdr"].min(-1), reference["sfdr"].min(-1)
        e = y - target_y
        # power average over tones, then dB: loss of SNDR caused by arithmetic
        loss = lambda q: -10 * np.log10(np.mean(10 ** (-q / 10), axis=-1))
        return {"study": study, "setting": setting, "rounding": fmt.rounding,
                "output_bits": 10 + fmt.out_frac,
                "min_sfdr": worst.min(), "float_min_sfdr": base.min(),
                "max_sfdr_degradation": (base - worst).max(),
                "deterministic_min_sfdr": worst[0], "float_deterministic_min_sfdr": base[0],
                "min_il_sfdr": m["il_sfdr"].min(),
                "sndr_degradation": (loss(reference["sndr"]) - loss(m["sndr"])).max(),
                "error_rms_lsb": e.std(), "error_mean_lsb": e.mean()}

    rows = []
    # 1. one source at a time, everything else fine, 22-bit output
    chosen = {}
    single = {"gain_frac": range(4, 19), "offset_frac": range(0, 13), "skew_frac": range(6, 21),
              "data_frac": range(0, 9), "slope_frac": range(0, 9)}
    for field, values in single.items():
        for v in values:
            for mode in ROUNDING_MODES if field in ("data_frac", "slope_frac") else ("nearest",):
                r = score(replace(FINE, **{field: v}, rounding=mode), field, v)
                rows.append(r)
                ok = r["max_sfdr_degradation"] <= limit and r["sndr_degradation"] <= 0.1
                if ok and mode == "nearest":
                    chosen.setdefault(field, v)
                elif not ok and mode == "nearest":
                    chosen.pop(field, None)     # must hold for every wider width too
    print("smallest independent widths (<= %.1f dB SFDR, <= 0.1 dB SNDR):" % limit, chosen)

    # 2. FIR coefficient word length alone, all tap counts, unquantised data
    bank, heat = filter_bank(cfg), []
    for taps in cfg["fir"]["taps"]:
        c = bank[f"minimax-{taps}"]
        full = floating(c)["sfdr"].min()
        for f in range(2, 17):
            m = floating(quantise(c, f) / 2.0 ** f)
            heat.append({"taps": taps, "fir_frac_bits": f, "min_sfdr": m["sfdr"].min(),
                         "float_coefficient_min_sfdr": full,
                         "degradation": full - m["sfdr"].min(),
                         "deterministic_min_sfdr": m["sfdr"][0].min()})
    write_csv(out / "precision_fir_coefficients.csv", heat)

    # 3. combined formats
    joint = replace(FINE, **chosen, fir_frac=rec.fir_frac, out_frac=0)
    rows += [score(joint, "joint_independent_minima", "10-bit out"),
             score(replace(joint, out_frac=4), "joint_independent_minima", "14-bit out")]
    for f in range(0, 7):
        rows.append(score(replace(rec, out_frac=f), "output_width", f))
    for mode in ROUNDING_MODES:
        for f in (0, 4):
            rows.append(score(replace(rec, rounding=mode, out_frac=f), "rounding_policy", f"{mode}, {10+f}-bit out"))
    for name, d, s in [("retained", rec.data_frac, rec.slope_frac), ("slope keeps 4 bits", rec.data_frac, 4),
                       ("early (integer data and slope)", 0, 0)]:
        for f in (0, 4):
            rows.append(score(replace(rec, data_frac=d, slope_frac=s, out_frac=f),
                              "internal_precision", f"{name}, {10+f}-bit out"))
    for f in range(8, 21, 2):
        rows.append(score(replace(rec, folded=True, skew_frac=f, out_frac=4), "folded_tau_times_c", f))
        rows.append(score(replace(rec, skew_frac=f, out_frac=4), "shared_fir_then_K", f))
    # one step below the recommendation in each field: is any bit redundant?
    for field in single:
        v = getattr(rec, field)
        if v == 0:
            continue
        for f in (0, 4):
            rows.append(score(replace(rec, **{field: v - 1}, out_frac=f), "recommended_minus_1",
                              f"{field} {v}->{v-1}, {10+f}-bit out"))
    # float data path followed only by an ideal 10-bit rounder
    y10 = np.clip(np.floor(ref_y + 0.5), -512, 511)
    m10 = analyse_samples(y10, bins)
    rows.append({"study": "float_then_10b_round", "setting": "10-bit out", "output_bits": 10,
                 "min_sfdr": m10["sfdr"].min(), "float_min_sfdr": ref["sfdr"].min(),
                 "max_sfdr_degradation": (ref["sfdr"].min(-1) - m10["sfdr"].min(-1)).max(),
                 "deterministic_min_sfdr": m10["sfdr"][0].min()})
    write_csv(out / "precision_sweep.csv", rows)
    for r in rows:
        if r["study"] not in single or r["rounding"] == "nearest":
            print(f"{r['study']:26s}{r['setting']!s:42s} {r['output_bits']:2d}b  min SFDR {r['min_sfdr']:.2f} "
                  f"(float {r['float_min_sfdr']:.2f})  max deg {r['max_sfdr_degradation']:+.2f}  "
                  f"SNDR deg {r.get('sndr_degradation', 0):+.3f}  err rms {r.get('error_rms_lsb', 0):.4f} "
                  f"mean {r.get('error_mean_lsb', 0):+.4f}")

    # 4. saturation against wrap-around, 3.5 % input overdrive
    zero_noise = acquire(cfg, tuple(m[None, 0] for m in baseline_mismatch()), [0], bins, amplitude=530)
    e0 = tuple(v[:1] for v in est)
    sat = []
    for flag in (True, False):
        f = replace(rec, saturate_output=flag)
        y, node = correct(zero_noise, quantise_parameters(*e0, coeffs, f, fir_ints=ints), f, True)
        m = analyse_samples(y, bins)
        sat.append({"amplitude_lsb": 530, "policy": "saturate" if flag else "wrap",
                    "min_sfdr": m["sfdr"].min(), "min_sndr": m["sndr"].min(),
                    "fraction_out_of_range": np.mean(node["out"] != np.clip(node["out"], *signed_limits(10 + f.out_frac)))})
        print(sat[-1])
    write_csv(out / "saturation_policy.csv", sat)
    write_csv(out / "datapath_widths.csv", datapath_widths(ints, rec))
    for r in datapath_widths(ints, rec):
        print(f"{r['node']:28s} s{r['total_bits']:<3d} int {r['integer_bits']:3d} frac {r['fraction_bits']:3d}  "
              f"[{r['min_value']:.4f}, {r['max_value']:.4f}]")

    # figures
    taps = cfg["fir"]["taps"]
    grid = np.array([[next(h["min_sfdr"] for h in heat if h["taps"] == t and h["fir_frac_bits"] == f)
                      for f in range(2, 17)] for t in taps])
    fig, ax = plt.subplots(figsize=(11, 4.6))
    im = ax.imshow(grid, aspect="auto", cmap="Blues", vmin=30, vmax=80)
    for i in range(grid.shape[0]):
        for j in range(grid.shape[1]):
            v = grid[i, j]
            ax.text(j, i, f"{v:.0f}", ha="center", va="center", fontsize=9,
                    color="white" if v > 58 else INK, fontweight="bold" if v >= 60 else "normal")
    ax.grid(False)
    ax.set_xticks(range(15), range(2, 17))
    ax.set_yticks(range(len(taps)), taps)
    ax.set(xlabel="FIR coefficient fractional bits (rounded minimax)", ylabel="FIR taps",
           title="Minimum in-band SFDR (dBc) over the precision bench; bold = meets 60 dBc")
    fig.colorbar(im, label="dBc")
    save_figure(fig, out, "taps_vs_precision_heatmap")

    fig, ax = plt.subplots(figsize=(8.5, 5))
    for i, t in enumerate([5, 7, 9, 11]):
        ax.plot(range(2, 17), grid[taps.index(t)], "o-", ms=5, color=CATEGORICAL[i], label=f"{t} taps")
    spec_lines(ax, cfg, band=False)
    ax.set(xlabel="FIR coefficient fractional bits", ylabel="Minimum in-band SFDR (dBc)",
           title="Coefficient rounding alone, unquantised data path")
    ax.legend(loc="center left", bbox_to_anchor=(1.01, 0.5))
    save_figure(fig, out, "min_sfdr_vs_coefficient_bits")

    titles = {"gain_frac": "Gain coefficient C", "offset_frac": "Offset coefficient D",
              "skew_frac": "Skew coefficient K", "data_frac": "Corrected sample",
              "slope_frac": "Slope"}
    fig, axes = plt.subplots(1, 5, figsize=(19, 4), sharey=True)
    for ax, (field, title) in zip(axes, titles.items()):
        for mode, color in zip(ROUNDING_MODES, CATEGORICAL):
            q = [r for r in rows if r["study"] == field and r["rounding"] == mode]
            if q:
                ax.plot([r["setting"] for r in q], [r["min_sfdr"] for r in q], "o-", ms=5, color=color,
                        label=mode.replace("_", " "))
        ax.axhline(ref["sfdr"].min(), color=MUTED, ls="-.", lw=1.1, label="Float reference")
        ax.axvline(getattr(rec, field), color=MUTED, ls=":", lw=1.1, label="Recommended width")
        spec_lines(ax, cfg, band=False)
        ax.set(title=title, xlabel="Fractional bits")
    axes[0].set_ylabel("Minimum in-band SFDR (dBc), 22-bit output")
    fig.legend(*axes[3].get_legend_handles_labels(), loc="lower center", ncol=6, bbox_to_anchor=(0.5, -0.12))
    save_figure(fig, out, "precision_single_source")

    f_mhz = bins * FS / cfg["test"]["fft_length"] / 1e6
    curves = {"Float, unquantised output": ref["sfdr"][0]}
    for f in (2, 0):
        fm = replace(rec, out_frac=f)
        y = correct(raw[:1], quantise_parameters(*e0, coeffs, fm, fir_ints=ints), fm) / 2.0 ** f
        curves[f"Bit-accurate, {10+f}-bit output"] = analyse_samples(y, bins)["sfdr"][0]
    write_csv(out / "fixed_vs_float.csv", ({"freq_mhz": x, **{k: v[i] for k, v in curves.items()}}
                                           for i, x in enumerate(f_mhz)))
    fig, ax = plt.subplots(figsize=(9, 5))
    for (k, v), color in zip(curves.items(), CATEGORICAL):
        ax.plot(f_mhz, v, "o-", ms=4, lw=1.3, color=color, label=k)
    spec_lines(ax, cfg, band=False)
    ax.set(xlabel="Input frequency (MHz)", ylabel="SFDR (dBc)",
           title="Recommended design, deterministic mismatch")
    ax.legend(loc="center left", bbox_to_anchor=(1.01, 0.5))
    save_figure(fig, out, "fixed_vs_float")


if __name__ == "__main__":
    run_script(main, __doc__)
