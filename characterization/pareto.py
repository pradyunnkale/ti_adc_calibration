"""Combine performance and complexity ESTIMATES; mark the Pareto frontier.

Reads the CSV files of the earlier stages. Float designs are costed after
rounding to 10 fractional bits, both as CSD shift-add and with multipliers.
"""
from common import *
from fixed_point import quantise
from hardware_cost import estimate


def main(cfg, out):
    sweep = {r["architecture"]: r for r in read_csv(out / "frequency_sweep_summary.csv")}
    mc = {r["architecture"]: r for r in read_csv(out / "mc_summary.csv") if r["metric"] == "worst_sfdr"}
    an = {r["architecture"]: r for r in read_csv(out / "mc_analytic.csv")}
    target = cfg["spec"]["sfdr_dbc"]
    margin = cfg["spec"]["preferred_margin_db"]
    rows = []
    for name, c in architectures(cfg).items():
        cand = cfg["candidates"].get(name)
        ints, frac = (cand["ints"], cand["frac"]) if cand else ([int(v) for v in quantise(c, 10)], 10)
        _, fmt = recommended_format(cfg, fir_frac=frac)
        mult = estimate(ints, fmt, shift_add=False)
        rows.append({"architecture": name, "ints": " ".join(map(str, ints)), "fir_frac_bits": frac,
                     "deterministic_min_sfdr": sweep[name]["min_sfdr"],
                     "mc_p1_sfdr": mc[name]["p1"], "mc_p5_sfdr": mc[name]["p5"],
                     "mc_pass_rate": mc[name]["pass_rate"], "mc_ci95_low": mc[name]["ci95_low"],
                     "analytic_failure_rate": an[name]["failure_rate"],
                     "analytic_failure_ci95_high": an[name]["ci95_high"],
                     **estimate(ints, fmt),
                     "multiplier_fir_adder_bits_proxy": mult["fir_adder_bits_proxy"]})
    for r in rows:
        r["pareto"] = not any(
            q["adder_bits_proxy"] <= r["adder_bits_proxy"] and q["mc_p1_sfdr"] >= r["mc_p1_sfdr"]
            and (q["adder_bits_proxy"], q["mc_p1_sfdr"]) != (r["adder_bits_proxy"], r["mc_p1_sfdr"])
            for q in rows)
    rows.sort(key=lambda r: r["adder_bits_proxy"])
    write_csv(out / "pareto.csv", rows)
    for r in rows:
        print(f"{r['architecture']:11s} [{r['ints']:22s}]/2^{r['fir_frac_bits']:<2} digits {r['nonzero_digits']:2d} "
              f"adders {r['adders_subtractors']:3d} delay {r['delay_register_bits']:3d}b FIR {r['fir_adder_bits_proxy']:5d} "
              f"(mult {r['multiplier_fir_adder_bits_proxy']:5d}) total {r['adder_bits_proxy']:5d}  det {r['deterministic_min_sfdr']:.2f} "
              f"p1 {r['mc_p1_sfdr']:.2f} pass {r['mc_pass_rate']:.3f} an-fail {r['analytic_failure_rate']:.1e} "
              f"{'*' if r['pareto'] else ''}")
    # The specification is applied to the deterministic case AND to 99 % of the
    # simulated population.
    good = [r for r in rows if r["deterministic_min_sfdr"] >= target and r["mc_p1_sfdr"] >= target]
    comfy = [r for r in good if min(r["deterministic_min_sfdr"], r["mc_p1_sfdr"]) >= target + margin]
    picks = []
    for role, pool, key in [("minimum complexity meeting 60 dBc", good, lambda r: r["adder_bits_proxy"]),
                            ("minimum complexity with 3 dB margin", comfy, lambda r: r["adder_bits_proxy"]),
                            ("highest 1st-percentile SFDR", good, lambda r: -r["mc_p1_sfdr"])]:
        if pool:
            b = min(pool, key=key)
            picks.append({"role": role, "architecture": b["architecture"], "ints": b["ints"],
                          "frac": b["fir_frac_bits"], "deterministic_min_sfdr": b["deterministic_min_sfdr"],
                          "mc_p1_sfdr": b["mc_p1_sfdr"], "adder_bits_proxy": b["adder_bits_proxy"]})
        else:
            picks.append({"role": role, "architecture": "NONE"})
        print(picks[-1])
    write_csv(out / "selection.csv", picks)

    fig, ax = plt.subplots(figsize=(10, 6))
    rec = cfg["recommended"]["candidate"]
    for r in rows:
        is_csd = r["architecture"].startswith("csd")
        x, y = r["adder_bits_proxy"], r["mc_p1_sfdr"]
        ax.scatter(x, y, s=80, color=CATEGORICAL[0] if is_csd else CATEGORICAL[1],
                   marker="o" if is_csd else "s", zorder=3, edgecolor="white")
        name = r["architecture"] + (" (recommended)" if r["architecture"] == rec else "")
        ax.annotate(name, (x, y), textcoords="offset points", xytext=(7, -11 if r["architecture"] in ("cls-7", "csd9a") else 5),
                    fontsize=8.5, color=INK)
    front = [r for r in rows if r["pareto"]]
    ax.plot([r["adder_bits_proxy"] for r in front], [r["mc_p1_sfdr"] for r in front], color=MUTED,
            lw=1, zorder=2, label="Pareto frontier")
    ax.scatter([], [], color=CATEGORICAL[0], marker="o", label="Digit-optimised CSD")
    ax.scatter([], [], color=CATEGORICAL[1], marker="s", label="Float design rounded to 10 bits, CSD")
    spec_lines(ax, cfg, band=False)
    ax.set(xlabel="Four-lane datapath complexity, estimated adder bits (not silicon area)",
           ylabel="1st-percentile worst-tone SFDR (dBc)", title="Complexity versus Monte Carlo performance")
    ax.legend(loc="lower right")
    save_figure(fig, out, "pareto")


if __name__ == "__main__":
    run_script(main, __doc__)
