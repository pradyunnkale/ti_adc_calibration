"""Hardware-aware coefficients: rounding, power-of-two, CSD, integer minimax."""
from concurrent.futures import ProcessPoolExecutor

from common import *
from coefficient_search import csd_string, integer_minimax, max_error, nonzero_digits
from fir_design import characterise_fir
from fixed_point import quantise
from hardware_cost import estimate
from theory import image_sfdr


def explore(cfg, taps):
    """All coefficient sets for one tap count."""
    band = cfg["spec"]["band_hz"]
    wc = 2 * np.pi * band / FS
    bank = filter_bank(cfg)
    g, _, s = baseline_mismatch()
    w = np.linspace(0.01, wc, 400)
    rows = []

    def add(kind, taps, coeffs, ints=None, frac=None, proven="", limit=""):
        # noise-free prediction: exact calibration, original deterministic skew
        sf = image_sfdr(w, np.ones((1, 4)), s, s, coeffs).min()
        r = {"kind": kind, "taps": taps, "frac_bits": frac if frac is not None else "",
             "digit_limit": limit, "ints": " ".join(map(str, ints)) if ints is not None else "",
             "max_abs_error": max_error(coeffs, wc),
             "dc_slope": characterise_fir(coeffs, FS, band, 501)["dc_slope"],
             "l1_norm": np.abs(coeffs).sum(),
             "noise_free_sfdr": sf, "proven_optimal": proven}
        if ints is not None and any(ints):
            _, fmt = recommended_format(cfg, fir_frac=frac)
            r["nonzero_digits"] = nonzero_digits(ints)
            c = estimate(ints, fmt)
            r["fir_adder_bits_proxy"] = c["fir_adder_bits_proxy"]
            r["adder_bits_proxy"] = c["adder_bits_proxy"]
            r["csd"] = " | ".join(csd_string(v, frac) for v in ints)
        rows.append(r)

    quick = cfg["quick_mode"]
    m = taps // 2
    ref = bank[f"minimax-{taps}"]
    add("float", taps, ref)
    for frac in range(3, 13):
        q = quantise(ref, frac)
        add("rounded", taps, q / 2 ** frac, [int(v) for v in q], frac)

    def search(kind, frac, limit="", **kw):
        r = integer_minimax(taps, frac, wc, time_limit=30, **kw)
        if r:
            add(kind, taps, np.array(r["ints"]) / 2 ** frac, r["ints"], frac,
                r["proven_optimal"], limit)

    search("power_of_two", 8, 1, digits_per_coeff=1)
    for frac in ([5, 6] if quick else range(3, 10)):
        search("integer_minimax", frac)
    if taps > 3:
        search("integer_minimax_unity_slope", 7, unity_slope=True)
        search("integer_minimax_l1_1.25", 7, max_l1=1.25)
    for digits in range(m, min(3 * m, 11) + 1):
        search("csd_minimax", 7, digits, max_digits=digits)
    return rows


def main(cfg, out):
    taps_list = [5, 7] if cfg["quick_mode"] else [3, 5, 7, 9, 11]
    with ProcessPoolExecutor(max_workers=5) as pool:
        rows = [r for part in pool.map(explore, [cfg] * len(taps_list), taps_list) for r in part]
    write_csv(out / "coefficient_optimization.csv", rows)
    for r in rows:
        print(f"{r['taps']:2d} {r['kind']:28s} F={r['frac_bits']!s:3s} [{r['ints']:26s}] "
              f"digits {r.get('nonzero_digits', '-')!s:3s} max|e| {r['max_abs_error']:.4f}  "
              f"noise-free SFDR {r['noise_free_sfdr']:.2f}")

    fig, axes = plt.subplots(1, 2, figsize=(14, 5), sharey=True)
    colors = {t: CATEGORICAL[i] for i, t in enumerate(cfg["fir"]["taps"])}
    for t in sorted({r["taps"] for r in rows}):
        sel = [r for r in rows if r["taps"] == t]
        q = [r for r in sel if r["kind"] == "rounded"]
        axes[0].semilogy([r["frac_bits"] for r in q], [r["max_abs_error"] for r in q], "o--",
                         ms=5, lw=1, color=colors[t], alpha=0.75)
        q = [r for r in sel if r["kind"] == "integer_minimax"]
        axes[0].semilogy([r["frac_bits"] for r in q], [r["max_abs_error"] for r in q], "s-",
                         ms=6, color=colors[t], label=f"{t} taps")
        q = [r for r in sel if r["kind"] == "csd_minimax"]
        axes[1].semilogy([r["nonzero_digits"] for r in q], [r["max_abs_error"] for r in q],
                         "s-", ms=6, color=colors[t], label=f"{t} taps")
    axes[0].set(xlabel="Coefficient fractional bits", ylabel="Max |H - w|, 0-150 MHz (rad/sample)",
                title="Integer minimax (solid) vs rounded float (dashed)")
    axes[1].set(xlabel="Total nonzero signed digits",
                title="Digit-limited CSD minimax, 7 fractional bits")
    for ax in axes:
        ax.legend()
    save_figure(fig, out, "coefficient_optimization")


if __name__ == "__main__":
    run_script(main, __doc__)
