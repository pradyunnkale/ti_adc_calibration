"""Where to round in the recommended 9-tap datapath: Pareto of cost and SFDR.

The filter and the C, D, K registers are fixed. Only the rounding points change:

    yc     data_frac fraction bits; 14 keeps C*y + D exact (no rounding there)
    slope  exact, or rounded to an integer
    output always rounded, to 12 or 10 bits

"End only" is exact yc and exact slope. The trials are those of monte_carlo.py,
so differences between formats are paired. Cost is the adder-bit proxy of
hardware_cost.py plus one incrementer per intermediate rounder. It is not area.
"""
from concurrent.futures import ProcessPoolExecutor

from common import *
from fixed_point import correct, datapath_widths, quantise_parameters
from hardware_cost import estimate
from metrics import analyse_samples
from monte_carlo import CHUNK

WORKERS = 8
DATA_FRACS = (0, 1, 2, 3, 4, 5, 6, 8, 10, 12)


def formats(cfg):
    """(output bits, yc fraction bits, slope rounded) -> format."""
    exact = recommended_format(cfg)[1].gain_frac      # C*y + D is exact at gain_frac
    fir = recommended_format(cfg)[1].fir_frac
    return {(10 + out, d, rounded): recommended_format(
                cfg, out_frac=out, data_frac=d, slope_frac=0 if rounded else d + fir)[1]
            for out in (2, 0) for d in (*DATA_FRACS, exact) for rounded in (False, True)}


def strategy(fmt):
    yc, slope = fmt.data_frac < fmt.gain_frac, fmt.slope_frac < fmt.data_frac + fmt.fir_frac
    return {(0, 0): "end only", (1, 0): "after G+O", (0, 1): "after slope",
            (1, 1): "after G+O and slope"}[yc, slope]


def cost(ints, fmt):
    e = estimate(ints, fmt)
    w = {r["node"]: r["total_bits"] for r in datapath_widths(ints, fmt)}
    s = strategy(fmt)
    rounders = 4 * (("G+O" in s) * w["yc corrected sample"] + ("slope" in s) * w["slope"])
    return {"yc_bits": w["yc corrected sample"], "slope_bits": w["slope"],
            "skew_multiplier": e["skew_multiplier"], "final_subtract_bits": w["yc - correction"],
            "rounder_bits": rounders, "adder_bits": e["adder_bits_proxy"] + rounders,
            "delay_register_bits": e["delay_register_bits"]}


def run_chunk(job):
    cfg, t, bins = job
    mm = draw_mismatch(cfg, t)
    est = calibrate(cfg, mm, t)
    raw = acquire(cfg, mm, t, bins)
    ints, _ = recommended_format(cfg)
    res = {}
    for key, fmt in formats(cfg).items():
        regs = quantise_parameters(*est, None, fmt, fir_ints=ints)
        m = analyse_samples(correct(raw, regs, fmt) / 2.0 ** fmt.out_frac, bins)
        res[key] = np.stack([m["sfdr"].min(-1), m["sndr"].min(-1)])
    return res


def main(cfg, out):
    trials = cfg["monte_carlo"]["trials"]
    bins = snap_bins(cfg["monte_carlo"]["freqs_hz"], cfg["test"]["fft_length"])
    jobs = [(cfg, list(range(i, min(i + CHUNK, trials))), bins) for i in range(0, trials, CHUNK)]
    with ProcessPoolExecutor(WORKERS) as pool:
        parts = list(pool.map(run_chunk, jobs))
    fmts = formats(cfg)
    ints, rec = recommended_format(cfg)
    res = {k: np.concatenate([p[k] for p in parts], axis=1) for k in fmts}

    boot = np.random.default_rng(0).integers(0, trials, (2000, trials))
    rows = []
    for key, fmt in fmts.items():
        sfdr, sndr = res[key]
        ref = res[key[0], fmt.gain_frac, False][0]
        dp1 = np.percentile(sfdr[boot], 1, axis=1) - np.percentile(ref[boot], 1, axis=1)
        rows.append({"output_bits": key[0], "strategy": strategy(fmt), "yc_frac": fmt.data_frac,
                     "slope_frac": fmt.slope_frac, **cost(ints, fmt),
                     "p1_sfdr": np.percentile(sfdr, 1), "median_sfdr": np.median(sfdr),
                     "min_sfdr": sfdr.min(), "passes": int((sfdr >= cfg["spec"]["sfdr_dbc"]).sum()),
                     "trials": trials, "p1_vs_end_only": np.percentile(sfdr, 1) - np.percentile(ref, 1),
                     "p1_diff_ci95_low": np.percentile(dp1, 2.5), "p1_diff_ci95_high": np.percentile(dp1, 97.5),
                     "largest_trial_loss": (ref - sfdr).max(), "median_worst_sndr": np.median(sndr)})
    for r in rows:
        # registers count too: both costs and SFDR must be no worse
        r["pareto"] = not any(
            q["output_bits"] == r["output_bits"] and q["adder_bits"] <= r["adder_bits"]
            and q["delay_register_bits"] <= r["delay_register_bits"] and q["p1_sfdr"] >= r["p1_sfdr"]
            and (q["adder_bits"], q["p1_sfdr"]) != (r["adder_bits"], r["p1_sfdr"]) for q in rows)
    rows.sort(key=lambda r: (-r["output_bits"], r["adder_bits"]))
    write_csv(out / "rounding_pareto.csv", rows)
    for r in rows:
        print(f"{r['output_bits']}b {r['strategy']:20s} yc.{r['yc_frac']:<2d} slope.{r['slope_frac']:<2d} "
              f"cost {r['adder_bits']:4d} regs {r['delay_register_bits']:3d}  p1 {r['p1_sfdr']:.2f} "
              f"({r['p1_vs_end_only']:+.2f} [{r['p1_diff_ci95_low']:+.2f},{r['p1_diff_ci95_high']:+.2f}]) "
              f"med {r['median_sfdr']:.2f} min {r['min_sfdr']:.2f} loss {r['largest_trial_loss']:.2f} "
              f"sndr {r['median_worst_sndr']:.3f} pass {r['passes']}/{trials} {'*' if r['pareto'] else ''}")

    # the current design must reproduce the earlier Monte Carlo exactly
    summary = out / "mc_summary.csv"
    if summary.exists():
        old = {r["architecture"]: r for r in read_csv(summary) if r["metric"] == "worst_sfdr"}
        for bits in (12, 10):
            new = np.percentile(res[bits, rec.data_frac, True][0], 1)
            print(f"check {bits}b: p1 {new:.5f}, monte_carlo.py {old[f'fixed_{bits}b_out']['p1']:.5f}")

    plot(cfg, out)


def plot(cfg, out):
    rows = read_csv(out / "rounding_pareto.csv")
    _, rec = recommended_format(cfg)
    fig, axes = plt.subplots(1, 2, figsize=(13, 5.2), sharey=True)
    for ax, bits in zip(axes, (12, 10)):
        for rounded, color, marker, label in [(False, CATEGORICAL[1], "s", "Slope kept exact"),
                                               (True, CATEGORICAL[0], "o", "Slope rounded to an integer")]:
            q = sorted((r for r in rows if r["output_bits"] == bits and ("slope" in r["strategy"]) == rounded),
                       key=lambda r: r["yc_frac"])
            ax.plot([r["adder_bits"] for r in q], [r["p1_sfdr"] for r in q], marker=marker, ms=7, lw=1.2,
                    color=color, markeredgecolor="white", label=label)
            for r in q:                       # selected points only; the CSV has all of them
                if r["yc_frac"] not in (0, 1, rec.data_frac, rec.gain_frac):
                    continue
                current = rounded and r["yc_frac"] == rec.data_frac
                name = {"end only": "round at end only", "after slope": "round slope only"}.get(
                    r["strategy"], f"{r['yc_frac']:.0f}" + (" (current)" if current else ""))
                ax.annotate(name, (r["adder_bits"], r["p1_sfdr"]), textcoords="offset points",
                            xytext=(0, 12) if rounded else (0, -18), fontsize=8.5, color=INK,
                            ha="right" if r["strategy"] == "end only" else "left" if current else "center")
        spec_lines(ax, cfg, band=False)
        ax.set(title=f"{bits}-bit output", ylim=(59.5, 67.5),
               xlabel="Four-lane complexity, estimated adder bits (not silicon area)")
    axes[0].set_ylabel("1st-percentile worst-tone SFDR (dBc)")
    axes[1].legend(loc="center right", bbox_to_anchor=(1, 0.3))
    fig.suptitle("Rounding points in the 9-tap datapath; numbers are fraction bits kept after gain and offset")
    save_figure(fig, out, "rounding_pareto")


if __name__ == "__main__":
    run_script(main, __doc__)
