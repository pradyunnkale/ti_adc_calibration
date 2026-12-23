"""Calibration performance at skew levels taken from SKY130 simulation and published ADCs.

Run sky130_skew.py first. The published values are entered here with their sources.
"""
from concurrent.futures import ProcessPoolExecutor

from common import *
from metrics import clopper_pearson
from sensitivity import run_point

# label, sigma in ps, source
PUBLISHED = [
    ("0.13 um ADC, low-skew clock", 0.6, "Louwsma, CICC 2007: measured 0.6 ps rms, no timing calibration"),
    ("65 nm ADC, 24 channels", 0.69, "UC Berkeley EECS-2012-225, section 6.3: measured, four chips"),
    ("Same authors, earlier chip", 6.0, "Louwsma, CICC 2007: 6 ps rms with a conventional clock circuit on a previous chip; node not stated"),
    ("8-channel ADC datasheet", 20 / 3, "TI ADS5272: +-20 ps (3 sigma) between ADCs on one chip"),
]
SIGMAS = [1, 3, 5, 7, 10, 12, 15, 20]
ARCHS = {"csd5": "5 taps, [15,-6]/16", "csd7b": "7 taps, [30,-11,5]/32", "csd9b": "9 taps, [15,-6,3,-1]/16"}


def main(cfg, out):
    trials = 40 if cfg["quick_mode"] else 1000
    archs = {a: c for a, c in architectures(cfg).items() if a in ARCHS}
    bins = snap_bins(cfg["sensitivity"]["freqs_hz"], cfg["test"]["fft_length"])
    with ProcessPoolExecutor(max_workers=8) as pool:
        futures = {s: pool.submit(run_point, cfg, archs, bins, trials, "skew_sigma_ps", s) for s in SIGMAS}
        results = {s: f.result()[0] for s, f in futures.items()}
    rows = []
    for s, res in results.items():
        for a in archs:
            x = res[a, "sfdr"]
            p = int((x >= cfg["spec"]["sfdr_dbc"]).sum())
            lo, hi = clopper_pearson(p, len(x))
            rows.append({"skew_sigma_ps": s, "architecture": a, "trials": len(x), "passes": p,
                         "pass_rate": p / len(x), "ci95_low": lo, "ci95_high": hi,
                         "p1_sfdr": np.percentile(x, 1), "median_sfdr": np.median(x)})
        print(f"{s:4g} ps  " + "   ".join(f"{r['architecture']} pass {r['pass_rate']:.3f} p1 {r['p1_sfdr']:.1f}"
                                          for r in rows[-len(archs):]))
    write_csv(out / "skew_scenarios.csv", rows)

    spice = read_csv(out / "sky130_skew.csv")
    fig, (top, ax) = plt.subplots(2, 1, figsize=(10, 8.5), sharex=True, gridspec_kw={"height_ratios": [1.1, 1]})
    y, labels = 0, []
    for path in dict.fromkeys(r["path"] for r in spice):
        q = {r["corner"][:2]: r["sigma_ps"] for r in spice if r["path"] == path}
        top.plot([min(q.values()), max(q.values())], [y, y], color=CATEGORICAL[0], lw=2)
        top.plot(q["tt"], y, "o", ms=9, color=CATEGORICAL[0], label="SKY130 simulation, tt (line: ff to ss)" if y == 0 else None)
        labels.append("SKY130: " + path)
        y += 1
    for i, (name, s, _) in enumerate(PUBLISHED):
        top.plot(s, y, "s", ms=9, color=CATEGORICAL[1], label="Published, on one chip" if i == 0 else None)
        labels.append(name)
        y += 1
    top.set_yticks(range(y), labels)
    top.invert_yaxis()
    top.set_title("Channel skew, one sigma")
    top.legend(loc="lower right")
    for a, color in zip(ARCHS, CATEGORICAL):
        q = [r for r in rows if r["architecture"] == a]
        ax.plot([r["skew_sigma_ps"] for r in q], [100 * r["pass_rate"] for r in q], "o-", ms=6, color=color, label=ARCHS[a])
    ax.set(xlabel="Static skew sigma (ps)", ylabel="Trials meeting 60 dBc (%)", xlim=(0, 22), ylim=(0, 104),
           title=f"Calibrated ADC, {trials} trials per point")
    for a in (top, ax):
        a.axvline(cfg["mismatch_sigma"]["skew_s"] * 1e12, color=INK, ls="--", lw=1.1, label="Assumed 10 ps")
    ax.legend(loc="lower left")
    save_figure(fig, out, "skew_scenarios")


if __name__ == "__main__":
    run_script(main, __doc__)
